"""Liaison USB (docs/protocole.md, §6) : pi-sim est l'hôte, la calculatrice
le périphérique NUM Link (VID 0x0483, PID 0xC4A7).

Deux transports, choisis à l'ouverture (`mode`) :

- **bulk** (v2, bcdDevice 0x0300, §6.5) : les trames bout à bout dans deux
  endpoints bulk de 64 octets, 0x01 (vers la calculatrice) et 0x81. Un fil
  lit 0x81 en continu, un autre écrit des lots de trames sur 0x01 ; le
  contrôle de flux est celui de l'USB (la calculatrice répond NAK quand son
  tampon est plein). Rien n'est perdu ni coupé : le flux se découpe en
  trames comme en TCP.
- **ep0** (v1, bcdDevice 0x0200, ou forcé) : requêtes de contrôle
  « vendeur » sur l'endpoint 0 :
    0x70 ÉCRIRE (OUT) : une ou plusieurs trames entières, au plus 2048 octets ;
    0x71 LIRE   (IN)  : zéro, une ou plusieurs trames entières ;
    0x72 ÉTAT   (IN)  : 8 octets (version, drapeaux, place libre, en attente,
                        lots refusés).
  Regroupement (§6.3) : chaque ÉCRIRE emporte toutes les trames en attente
  qui tiennent, chaque LIRE rend tout ce que la calculatrice a préparé ; ÉTAT
  n'est demandé que si la place libre estimée ne suffit pas.

`auto` (par défaut) prend le bulk si la calculatrice l'offre, sinon
l'endpoint 0. Tout est non bloquant du point de vue de la boucle
principale : poll() fait au plus un échange.
"""

from collections import deque
import sys
import threading
import time

from . import priority

VENDOR_ID = 0x0483
PRODUCT_ID = 0xC4A7
BCD_LINK_V1 = 0x0200       # endpoint 0 seul (0x0100 = ancien Chat texte)
BCD_LINK_V2 = 0x0300       # + endpoints bulk
SUPPORTED_BCD = (BCD_LINK_V1, BCD_LINK_V2)
MODES = ("auto", "ep0", "bulk")

REQUEST_WRITE = 0x70
REQUEST_READ = 0x71
REQUEST_STATUS = 0x72
MAX_TRANSFER = 2048

BULK_OUT = 0x01
BULK_IN = 0x81
# Octets de trames par écriture bulk. Un gros transfert garde le bus occupé
# sans trou : libusb le découpe en plusieurs URB en vol à la fois (Linux :
# 16 Ko chacun), et la calculatrice freine par NAK quand son tampon de 24 Ko
# est plein. Entre deux écritures, le fil d'écriture doit reprendre la main
# (GIL) : avec des lots de 16 Ko sur le Pi Zero, ces trous coûtaient cher.
BULK_BATCH = 65536
BULK_DEPTH = 2             # lots confiés au fil d'écriture : le suivant part dès la fin du précédent
SWITCH_INTERVAL = 0.001    # s : les fils USB reprennent le GIL vite (Python : 5 ms par défaut)
# Trafic sensible à la latence (petites trames du canal 3 : Pong, écho du
# banc) vu depuis moins d'URGENT_FOR s : lots de BULK_BATCH_URGENT octets, pour
# qu'une trame urgente n'attende pas derrière 128 Ko de fichier ou de vidéo
BULK_BATCH_URGENT = 4096
URGENT_PAYLOAD = 256
URGENT_FOR = 1.0
BULK_READ_SIZE = 16384     # une lecture rend un transfert de la calculatrice (8191 au plus)
BULK_READ_TIMEOUT_MS = 100
BULK_WRITE_TIMEOUT_MS = 3000
BULK_KEEPALIVE = 0.25      # s sans écriture : paquet vide (la calculatrice sait qu'on est là)

REQUEST_TIMEOUT_MS = 500
ACTIVE_PERIOD = 0.001      # lien actif : on interroge toutes les millisecondes
IDLE_PERIOD = 0.050        # lien calme : toutes les 50 ms
ACTIVE_FOR = 1.0           # actif = données échangées depuis moins d'1 s
                           # (PING et PONG ne comptent pas)
RETRY_PERIOD = 1.0         # recherche de la calculatrice
FAST_WAITING = 4           # trames du canal 3 au plus dans la file USB
READS_PER_EXCHANGE = 4     # LIRE de suite tant que la réponse est pleine


def count_frames(data: bytes) -> int:
    """Nombre de trames entières dans un lot."""
    count, offset = 0, 0
    while offset + 10 <= len(data):
        offset += 12 + int.from_bytes(data[offset + 8:offset + 10], "little")
        if offset <= len(data):
            count += 1
    return count


class UsbStats:
    """Compteurs cumulés des requêtes, pour le banc de mesure. En bulk,
    « write » et « read » sont les écritures sur 0x01 et les lectures non
    vides de 0x81."""

    NAMES = ("write", "read", "status")

    def __init__(self, transport="ep0"):
        self.transport = transport
        self.exchanges = 0                       # appels qui ont fait au moins une requête
        self.requests = {name: 0 for name in self.NAMES}
        self.seconds = {name: 0.0 for name in self.NAMES}
        self.longest = {name: 0.0 for name in self.NAMES}
        self.frames_written = 0
        self.frames_read = 0
        self.empty_reads = 0
        self.bytes_written = 0
        self.bytes_read = 0
        # Bulk : temps entre deux écritures alors que le lot suivant attendait
        # déjà (le fil d'écriture n'a pas eu la main tout de suite), et temps
        # sans rien à écrire (pi-sim ne fournit pas assez vite)
        self.gap_seconds = 0.0
        self.gaps = 0
        self.starved_seconds = 0.0
        self._lock = threading.Lock()

    def note(self, name: str, seconds: float) -> None:
        with self._lock:
            self.requests[name] += 1
            self.seconds[name] += seconds
            self.longest[name] = max(self.longest[name], seconds)

    def copy(self) -> "UsbStats":
        other = UsbStats(self.transport)
        with self._lock:
            other.exchanges = self.exchanges
            other.requests = dict(self.requests)
            other.seconds = dict(self.seconds)
            other.longest = dict(self.longest)
            other.frames_written = self.frames_written
            other.frames_read = self.frames_read
            other.empty_reads = self.empty_reads
            other.bytes_written = self.bytes_written
            other.bytes_read = self.bytes_read
            other.gap_seconds = self.gap_seconds
            other.gaps = self.gaps
            other.starved_seconds = self.starved_seconds
        return other

    def mark(self) -> "UsbStats":
        """Début d'une mesure : remet les maxima à zéro et rend un relevé à
        passer ensuite à since()."""
        with self._lock:
            self.longest = {name: 0.0 for name in self.NAMES}
        return self.copy()

    def since(self, before: "UsbStats") -> "UsbStats":
        """Différence avec un relevé de mark() (maxima depuis ce relevé)."""
        now = self.copy()
        delta = UsbStats(self.transport)
        delta.exchanges = now.exchanges - before.exchanges
        for name in self.NAMES:
            delta.requests[name] = now.requests[name] - before.requests[name]
            delta.seconds[name] = now.seconds[name] - before.seconds[name]
            delta.longest[name] = now.longest[name]
        delta.frames_written = now.frames_written - before.frames_written
        delta.frames_read = now.frames_read - before.frames_read
        delta.empty_reads = now.empty_reads - before.empty_reads
        delta.bytes_written = now.bytes_written - before.bytes_written
        delta.bytes_read = now.bytes_read - before.bytes_read
        delta.gap_seconds = now.gap_seconds - before.gap_seconds
        delta.gaps = now.gaps - before.gaps
        delta.starved_seconds = now.starved_seconds - before.starved_seconds
        return delta

    def note_gap(self, seconds: float, starved: bool) -> None:
        with self._lock:
            if starved:
                self.starved_seconds += seconds
            else:
                self.gap_seconds += seconds
                self.gaps += 1


def _fine_timer() -> None:
    """Windows : sans cela, time.sleep(0.001) peut dormir 15,6 ms (avant
    Python 3.11), ce qui ralentit chaque échange."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass


def carries_data(data: bytes) -> bool:
    """Le lot contient-il une trame hors canal 0 (contrôle) ?"""
    offset = 0
    while offset + 10 <= len(data):
        if data[offset + 3] != 0:
            return True
        offset += 12 + int.from_bytes(data[offset + 8:offset + 10], "little")
    return False


class FrameQueue:
    """Trames en attente d'écriture, servies selon les priorités du §5.0 :
    contrôle (et tous les ACK) > normal (2) > rapide (3) > fiable (1), mais le
    canal 1 a au moins une trame sur quatre quand il attend. Ainsi un
    transfert de fichier ne retarde pas le chat, et un jeu ne bloque pas un
    transfert."""

    ORDER = (0, 2, 3, 1)

    def __init__(self):
        self._queues = {channel: deque() for channel in self.ORDER}
        self._since_reliable = 0

    def append(self, frame: bytes) -> None:
        channel = frame[3] if len(frame) > 4 else 0
        if len(frame) > 4 and frame[4] == 0x02:     # ACK : priorité contrôle
            channel = 0
        self._queues.get(channel, self._queues[0]).append(frame)

    def __len__(self) -> int:
        return sum(len(queue) for queue in self._queues.values())

    def count(self, channel: int) -> int:
        return len(self._queues[channel])

    def clear(self) -> None:
        for queue in self._queues.values():
            queue.clear()

    def _next_channel(self):
        if self._queues[1] and self._since_reliable >= 3:
            return 1
        for channel in self.ORDER:
            if self._queues[channel]:
                return channel
        return None

    def take(self, budget: int):
        """Autant de trames entières que budget le permet, dans l'ordre des
        priorités (on s'arrête à la première qui ne tient pas). Renvoie
        [(canal, trame)], à rendre par restore() si l'écriture échoue."""
        taken, size = [], 0
        while True:
            channel = self._next_channel()
            if channel is None or size + len(self._queues[channel][0]) > budget:
                return taken
            frame = self._queues[channel].popleft()
            taken.append((channel, frame))
            size += len(frame)
            if channel == 1:
                self._since_reliable = 0
            elif self._queues[1]:
                self._since_reliable += 1

    def restore(self, taken) -> None:
        for channel, frame in reversed(taken):
            self._queues[channel].appendleft(frame)


class UsbTimeout(Exception):
    """La calculatrice n'a pas répondu à temps (occupée) : on réessaiera."""


class UsbGone(Exception):
    """La calculatrice a disparu (débranchée, sortie de l'app...)."""


class Status:
    def __init__(self, raw: bytes):
        raw = bytes(raw) + bytes(8)
        self.version = raw[0]
        self.has_data = bool(raw[1] & 1)
        self.free = int.from_bytes(raw[2:4], "little")
        self.pending = int.from_bytes(raw[4:6], "little")
        self.rejected = int.from_bytes(raw[6:8], "little")


class PyUsbDevice:
    """Adaptateur minimal autour de pyusb (importé seulement ici, pour que
    les tests et le mode TCP n'en aient pas besoin)."""

    def __init__(self, device):
        import usb.util
        self._usb_util = usb.util
        self._device = device
        try:
            device.set_configuration()
        except Exception:
            pass                # déjà configurée (cas normal sous Windows)
        self._claimed = False
        try:
            usb.util.claim_interface(device, 0)
            self._claimed = True
        except Exception:
            pass                # pas indispensable pour l'endpoint 0

    @property
    def bcd_device(self) -> int:
        return self._device.bcdDevice

    @property
    def has_bulk(self) -> bool:
        """L'interface 0 a-t-elle les endpoints 0x81 et 0x01 (v2) ?"""
        try:
            interface = self._device.get_active_configuration()[(0, 0)]
            addresses = {endpoint.bEndpointAddress for endpoint in interface}
        except Exception:
            return False
        return BULK_IN in addresses and BULK_OUT in addresses and self._claimed

    def _call(self, *args):
        import usb.core
        try:
            return self._device.ctrl_transfer(*args, timeout=REQUEST_TIMEOUT_MS)
        except usb.core.USBTimeoutError as error:
            raise UsbTimeout() from error
        except usb.core.USBError as error:
            raise UsbGone(str(error)) from error

    def ctrl_in(self, request: int, length: int) -> bytes:
        return bytes(self._call(0xC0, request, 0, 0, length))

    def ctrl_out(self, request: int, data: bytes) -> None:
        self._call(0x40, request, 0, 0, data)

    def bulk_read(self, size: int, timeout_ms: int) -> bytes:
        import usb.core
        try:
            return bytes(self._device.read(BULK_IN, size, timeout=timeout_ms))
        except usb.core.USBTimeoutError as error:
            raise UsbTimeout() from error
        except usb.core.USBError as error:
            raise UsbGone(str(error)) from error

    def bulk_write(self, data: bytes, timeout_ms: int) -> int:
        import usb.core
        try:
            return self._device.write(BULK_OUT, data, timeout=timeout_ms)
        except usb.core.USBTimeoutError as error:
            raise UsbTimeout() from error
        except usb.core.USBError as error:
            raise UsbGone(str(error)) from error

    def close(self) -> None:
        try:
            self._usb_util.dispose_resources(self._device)
        except Exception:
            pass


class BulkChannel:
    """Les deux endpoints bulk, chacun servi par son fil : le fil de lecture
    garde une lecture de 0x81 toujours en cours (la calculatrice envoie dès
    qu'elle a quelque chose), le fil d'écriture envoie les lots confiés par
    submit(), jusqu'à BULK_DEPTH à la suite : pendant qu'un lot part, le
    suivant attend déjà, sans repasser par la boucle principale (pas de trou
    entre deux écritures). La boucle principale ne bloque jamais."""

    def __init__(self, device, stats: UsbStats, clock=time.perf_counter):
        self._device = device
        self._stats = stats
        self._clock = clock
        self._received = deque()
        self._lock = threading.Lock()
        self._pending = deque()    # (données, trames) : en cours d'écriture, puis en attente
        self._wake = threading.Event()
        self.progress = threading.Event()   # un lot vient de partir (UsbHostLink.wait_space)
        self.arrived = threading.Event()    # des octets viennent d'arriver (UsbHostLink.wait_input)
        self._stop = False
        self._zlp_ok = True
        self.error = None          # message, si la calculatrice a disparu
        self.write_timeouts = 0
        self._threads = [threading.Thread(target=self._read_loop, daemon=True),
                         threading.Thread(target=self._write_loop, daemon=True)]
        for thread in self._threads:
            thread.start()

    @property
    def busy(self) -> bool:
        """Plus de place : BULK_DEPTH lots confiés, pas encore écrits."""
        with self._lock:
            return len(self._pending) >= BULK_DEPTH

    @property
    def writing(self) -> bool:
        with self._lock:
            return bool(self._pending)

    @property
    def frames_in_flight(self) -> int:
        """Trames des lots confiés, pas encore écrits."""
        with self._lock:
            return sum(frames for _, frames in self._pending)

    def submit(self, data: bytes, frames: int = 0) -> None:
        with self._lock:
            assert len(self._pending) < BULK_DEPTH
            self._pending.append((data, frames))
        self._wake.set()

    def take_received(self) -> list:
        with self._lock:
            chunks = list(self._received)
            self._received.clear()
        return chunks

    def stop(self) -> None:
        self._stop = True
        self._wake.set()
        for thread in self._threads:
            thread.join(timeout=0.5)

    def _read_loop(self) -> None:
        priority.set_thread("maximale")     # avant la conversion
        while not self._stop:
            start = self._clock()
            try:
                data = self._device.bulk_read(BULK_READ_SIZE, BULK_READ_TIMEOUT_MS)
            except UsbTimeout:
                continue           # rien à lire : on relance la lecture
            except UsbGone as error:
                if not self._stop:
                    self.error = str(error)
                return
            except Exception as error:   # fil : rien ne doit s'échapper
                if not self._stop:
                    self.error = str(error)
                return
            if data:
                self._stats.note("read", self._clock() - start)
                self._stats.bytes_read += len(data)
                with self._lock:
                    self._received.append(data)
                self.arrived.set()

    def _write_loop(self) -> None:
        priority.set_thread("maximale")
        last_end = None             # fin de la dernière écriture de données
        starved = False             # rien à écrire depuis
        while not self._stop:
            with self._lock:
                item = self._pending[0] if self._pending else None
            if item is None:
                starved = True
                self._wake.wait(0.1)
                self._wake.clear()
                continue
            data = item[0]
            start = self._clock()
            if data and last_end is not None:
                self._stats.note_gap(start - last_end, starved)
            starved = False
            try:
                if data:
                    self._device.bulk_write(data, BULK_WRITE_TIMEOUT_MS)
                    self._stats.note("write", self._clock() - start)
                    self._stats.bytes_written += len(data)
                else:
                    self._keepalive()
            except UsbTimeout:
                # Calculatrice bloquée 3 s : le lot est perdu (le canal 1
                # renverra le sien, le décodeur se resynchronise)
                self.write_timeouts += 1
            except Exception as error:
                if not self._stop:
                    self.error = str(error)
                with self._lock:
                    self._pending.clear()
                return
            with self._lock:
                self._pending.popleft()
            if data:
                last_end = self._clock()
            self.progress.set()

    def _keepalive(self) -> None:
        """Paquet vide ; si le pilote le refuse, un octet nul, que le
        décodeur de la calculatrice saute."""
        if self._zlp_ok:
            try:
                self._device.bulk_write(b"", BULK_WRITE_TIMEOUT_MS)
                return
            except UsbTimeout:
                raise
            except UsbGone:
                self._zlp_ok = False
        self._device.bulk_write(b"\x00", BULK_WRITE_TIMEOUT_MS)


def _backend():
    """Sous Windows (et sur Mac sans Homebrew), la DLL libusb-1.0 vient du
    paquet pip libusb-package. Sinon, pyusb cherche libusb tout seul."""
    try:
        import libusb_package
    except ImportError:
        return None
    return libusb_package.get_libusb1_backend()


def find_calculator(log):
    """Renvoie un PyUsbDevice, ou None si aucune calculatrice NUM Link."""
    try:
        import usb.core
    except ImportError:
        raise SystemExit("pyusb manque : python -m pip install -r requirements.txt "
                         "(sous Windows : py -m pip install --user -r requirements.txt)")
    try:
        device = usb.core.find(idVendor=VENDOR_ID, idProduct=PRODUCT_ID,
                               backend=_backend())
    except usb.core.NoBackendError:
        raise SystemExit("libusb introuvable : python -m pip install -r requirements.txt "
                         "(sous Windows : py -m pip install --user -r requirements.txt)")
    if device is None:
        return None
    return PyUsbDevice(device)


class UsbHostLink:
    def __init__(self, session, log=None, clock=time.monotonic, finder=None, mode="auto"):
        if mode not in MODES:
            raise ValueError(mode)
        self.session = session
        self.mode = mode
        self.transport = None      # "bulk" ou "ep0" une fois ouverte
        self._bulk = None
        self._in_flight = 0        # trames du lot bulk en cours d'écriture
        self._last_write = 0.0
        self._log = log or (lambda message: None)
        self._clock = clock
        self._finder = finder or (lambda: find_calculator(self._log))
        self._device = None
        self._frames = FrameQueue()  # trames entières à écrire
        self._retry_at = 0.0
        self._next_poll = 0.0
        self._last_traffic = 0.0
        self._rejected = 0
        self._warned_old = False
        self._warned_missing = False
        # Banc de mesure : interroger au rythme rapide même sans données
        self.always_active = False
        # Canal 3 : quelques trames au plus dans la file USB (elles partent
        # toutes au prochain ÉCRIRE) ; au-delà, la file courte de la session
        # remplace la plus ancienne (§5.4)
        session.fast_ready = lambda: self._frames.count(3) < FAST_WAITING
        self._free = 0             # place libre estimée dans la calculatrice
        self.timeouts = 0          # requêtes expirées (calculatrice occupée)
        self.stats = UsbStats()
        self.batch_bytes = BULK_BATCH   # banc : --lots
        self._urgent_until = 0.0
        _fine_timer()
        if sys.getswitchinterval() > SWITCH_INTERVAL:
            # Les fils de lecture et d'écriture rendent vite la main au bus
            # même quand la boucle principale calcule (conversion, tuiles)
            sys.setswitchinterval(SWITCH_INTERVAL)

    # Branchés sur la session

    def send(self, data: bytes) -> None:
        # La session appelle send une fois par trame : on garde les frontières
        if self._device is not None:
            if len(data) > 10 and data[3] == 3 and int.from_bytes(data[8:10], "little") <= URGENT_PAYLOAD:
                self._urgent_until = self._clock() + URGENT_FOR
            self._frames.append(bytes(data))

    def close_client(self) -> None:
        """Session perdue ou fermée : on lâche la calculatrice et on la
        rouvrira dans 1 s, ce qui renverra un HELLO neuf."""
        self._release()
        self._frames.clear()
        self._retry_at = self._clock() + RETRY_PERIOD

    def _release(self) -> None:
        if self._bulk is not None:
            self._bulk.stop()
            self._bulk = None
        if self._device is not None:
            self._device.close()
            self._device = None
        self._in_flight = 0

    def close(self) -> None:
        self.close_client()

    @property
    def is_open(self) -> bool:
        return self._device is not None

    @property
    def queued_frames(self) -> int:
        """Trames en attente d'écriture vers la calculatrice (en bulk, y
        compris le lot en cours d'écriture)."""
        if self._bulk is not None:
            return len(self._frames) + self._bulk.frames_in_flight
        return len(self._frames)

    def drop_queued(self) -> None:
        self._frames.clear()

    def wait_space(self, timeout: float = 0.002) -> None:
        """La file est pleine : attendre qu'un lot parte (au plus timeout)
        sans tourner à vide, ce qui garderait le GIL loin des fils USB."""
        bulk = self._bulk
        if bulk is not None and bulk.writing:
            bulk.progress.wait(timeout)
            bulk.progress.clear()
        else:
            time.sleep(min(timeout, 0.0005))

    def wait_input(self, timeout: float) -> None:
        """Attendre des octets de la calculatrice (au plus timeout) sans
        tourner à vide : en bulk, le fil de lecture réveille l'attente ; en
        ep0 (v1), il faut interroger, donc une courte pause."""
        bulk = self._bulk
        if bulk is not None:
            bulk.arrived.wait(max(0.0, timeout))
            bulk.arrived.clear()
        else:
            time.sleep(max(0.0, min(timeout, 0.002)))

    # Boucle principale

    def poll(self) -> None:
        now = self._clock()
        if self._device is None:
            if now >= self._retry_at:
                self._retry_at = now + RETRY_PERIOD
                self._open()
            return
        if self._bulk is not None:
            self._bulk_poll(now)
            return
        if now < self._next_poll and not self._frames and not self.always_active:
            return
        try:
            self._exchange()
        except UsbTimeout:
            self.timeouts += 1     # calculatrice occupée : on réessaiera
        except UsbGone as error:
            self._drop(f"calculatrice déconnectée ({error})")
            return
        active = self.always_active or self._clock() - self._last_traffic < ACTIVE_FOR
        self._next_poll = self._clock() + (ACTIVE_PERIOD if active else IDLE_PERIOD)

    def _open(self) -> None:
        device = self._finder()
        if device is None:
            if not self._warned_missing:
                self._log("en attente de la calculatrice (ouvrir l'app Discussion)")
                self._warned_missing = True
            return
        self._warned_missing = False
        bcd = device.bcd_device
        if bcd not in SUPPORTED_BCD:
            if not self._warned_old:
                self._log(f"calculatrice trouvée, mais protocole 0x{bcd:04x} : "
                          "mettre à jour l'OS NUM (slot A)")
                self._warned_old = True
            device.close()
            return
        bulk = bcd >= BCD_LINK_V2 and device.has_bulk
        if self.mode == "bulk" and not bulk:
            if not self._warned_old:
                self._log("la calculatrice n'offre pas les endpoints bulk "
                          f"(protocole 0x{bcd:04x}) : mettre à jour l'OS NUM (slot A) "
                          "ou lancer avec --link ep0")
                self._warned_old = True
            device.close()
            return
        self._device = device
        self.transport = "bulk" if bulk and self.mode != "ep0" else "ep0"
        self.stats.transport = self.transport
        self._frames.clear()
        self._rejected = 0
        self._free = 0
        self._in_flight = 0
        self._last_traffic = self._clock()   # poignée de main au rythme rapide
        self._last_write = self._clock()
        if self.transport == "bulk":
            self._bulk = BulkChannel(device, self.stats)
            # Premier paquet : la calculatrice passe en mode bulk
            self._bulk.submit(b"")
        self._log(f"liaison USB ouverte avec la calculatrice ({self.describe()})")
        self.session.link_opened()

    def describe(self) -> str:
        if self.transport == "bulk":
            return "endpoints bulk"
        if self.transport == "ep0":
            return "endpoint 0"
        return "pas encore ouverte"

    def _drop(self, reason: str) -> None:
        self._log(reason)
        self._release()
        self._frames.clear()
        self._retry_at = self._clock() + RETRY_PERIOD
        self.session.link_closed()

    def _bulk_poll(self, now: float) -> None:
        bulk = self._bulk
        if bulk.error is not None:
            self._drop(f"calculatrice déconnectée ({bulk.error})")
            return
        chunks = bulk.take_received()
        if chunks:
            self.stats.exchanges += 1
            self._last_traffic = now
            for chunk in chunks:
                self.session.feed(chunk)
                if self._bulk is None:
                    return         # session perdue pendant feed
        if bulk.write_timeouts:
            self.timeouts += bulk.write_timeouts
            bulk.write_timeouts = 0
        while not bulk.busy and self._frames:
            budget = BULK_BATCH_URGENT if now < self._urgent_until else self.batch_bytes
            taken = self._frames.take(min(budget, self.batch_bytes))
            if not taken:
                break
            batch = b"".join(frame for _, frame in taken)
            self.stats.frames_written += len(taken)
            bulk.submit(batch, len(taken))
            self._last_write = now
            if carries_data(batch):
                self._last_traffic = now
        if not bulk.writing and now - self._last_write >= BULK_KEEPALIVE:
            bulk.submit(b"")
            self._last_write = now

    def _request(self, name: str, call, *args):
        start = time.perf_counter()
        try:
            return call(*args)
        finally:
            self.stats.note(name, time.perf_counter() - start)

    def _exchange(self) -> None:
        self.stats.exchanges += 1
        # 1. Écrire : toutes les trames en attente qui tiennent dans la place
        #    libre. La place estimée ne fait que baisser entre deux ÉTAT (la
        #    calculatrice vide son tampon de son côté) : on ne déborde jamais.
        if self._frames:
            taken = self._frames.take(min(MAX_TRANSFER, self._free))
            if not taken:
                status = Status(self._request("status", self._device.ctrl_in, REQUEST_STATUS, 8))
                self._note_rejected(status)
                self._free = status.free
                taken = self._frames.take(min(MAX_TRANSFER, self._free))
            if taken:
                batch = b"".join(frame for _, frame in taken)
                try:
                    self._request("write", self._device.ctrl_out, REQUEST_WRITE, batch)
                except UsbTimeout:
                    self._frames.restore(taken)   # on réessaiera
                    self._free = 0                # et on redemandera la place
                    raise
                self._free -= len(batch)
                self.stats.frames_written += len(taken)
                if carries_data(batch):
                    self._last_traffic = self._clock()
        # 2. Lire tout ce que la calculatrice a préparé (réponse vide = rien)
        for _ in range(READS_PER_EXCHANGE):
            data = self._request("read", self._device.ctrl_in, REQUEST_READ, MAX_TRANSFER)
            if not data:
                self.stats.empty_reads += 1
                return
            self.stats.frames_read += count_frames(data)
            if carries_data(data):
                self._last_traffic = self._clock()
            self.session.feed(data)
            if len(data) < MAX_TRANSFER - 600:
                return             # pas plein : il n'y a plus rien

    def _note_rejected(self, status: Status) -> None:
        if status.rejected != self._rejected:
            self._log(f"la calculatrice a refusé {status.rejected - self._rejected} "
                      "lot(s) faute de place")
            self._rejected = status.rejected

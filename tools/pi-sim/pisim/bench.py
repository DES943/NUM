"""Banc de mesure de la liaison (docs/protocole.md, §8.5).

1. Latence aller-retour : PING, attente du PONG, N fois (100 par défaut).
2. Débit Pi -> calculatrice : trames du canal 3 de taille MTU pendant D s
   (10 par défaut) ; la calculatrice compte ce qu'elle reçoit et le rapporte.
3. Débit calculatrice -> Pi : on demande à la calculatrice d'envoyer des
   trames de taille MTU pendant D s ; on compte ce qui arrive.
4. Transfert de fichier (canal 1, §8.2) : envoi puis lecture d'un script
   numbench.py (32 Ko par défaut, moins s'il n'y a pas la place), comparé
   octet par octet, puis supprimé.
5. Canal 3 en charge : 100 petites trames par seconde (port 4, file courte du
   §5.4), que la calculatrice renvoie en écho ; d'abord seules, puis pendant
   un transfert de fichier sur le canal 1. On mesure les trames/s revenues,
   les pertes et l'aller-retour.

Pour les mesures 2, 3 et 5, en USB : échanges par seconde, requêtes ÉCRIRE,
LIRE et ÉTAT (nombre, durée moyenne et maximale, vues de pi-sim), trames par
requête (en bulk : écritures et lectures, octets chacune), et côté
calculatrice requêtes ou paquets reçus, temps passé à servir l'USB, images
dessinées et temps d'attente de l'écran (rapport 0x82/0x83 de 37 octets ;
les anciennes versions envoient 29 octets, sans les images). Comparer les
deux transports : `bench --link ep0` puis `bench --link bulk`.

Les commandes passent par le canal 2, port 4 (confirmées) ; les données par le
canal 3 (sans ACK). La calculatrice répond quelle que soit l'application qui a
ouvert la liaison (Discussion, pour l'instant).
"""

import statistics
import time

from .files import REFUSE_NO_SPACE, FileClient, FileError
from .meter import MB, ProcessMeter, show_mb
from .session import PORT_BENCH

BENCH_RESET = 0x01
BENCH_REPORT = 0x02
BENCH_SEND = 0x03
BENCH_REPORT_REPLY = 0x82
BENCH_SEND_DONE = 0x83
BENCH_ECHO = 0x04
BENCH_ACK = 0x05            # trames reçues (et perdues) u32 : envoi de la calculatrice à fenêtre
ECHO_MARK = 0xEC
ECHO_PERIOD = 0.01         # 100 trames/s

PING_TIMEOUT = 1.0
UPLOAD_QUEUE = 64         # trames gardées en attente côté pi-sim (deux lots bulk de 16 Ko en vol)


class BenchError(Exception):
    pass


def _u32(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset:offset + 4], "little")


class Bench:
    def __init__(self, link, session, log=print, clock=time.perf_counter, sleep=time.sleep):
        self.link = link
        self.session = session
        self._log = log
        self._clock = clock
        self._sleep = sleep
        self._fast_bytes = 0
        self._fast_frames = 0
        self._fast_first = None
        self._fast_last = None
        self._fast_seq = None
        self._fast_accounted = 0        # trames reçues + trous de numérotation
        self._pump_hook = None

    # --- Outils ---

    def pump(self) -> None:
        self.link.poll()
        self.session.tick()
        if self._pump_hook is not None:
            self._pump_hook()

    def download_window(self) -> int:
        """Point 26 : en Bluetooth, la calculatrice n'envoie pas plus de
        trames que la fenêtre du canal 3 du Pi (sinon il jetait 97 % d'entre
        elles : 433 reçues sur 19 816) ; 0 ailleurs (aussi vite que l'USB)."""
        if getattr(self.link, "transport", None) != "ble":
            return 0
        from .wireless import BLE_FAST_WINDOW, FLOW_UNIT, HEADER_SIZE, CRC_SIZE, flow_weight
        return max(1, BLE_FAST_WINDOW // flow_weight(HEADER_SIZE + self.session.mtu + CRC_SIZE, FLOW_UNIT))

    def _wait(self, condition, timeout: float, what: str):
        end = self._clock() + timeout
        while self._clock() < end:
            self.pump()
            result = condition()
            if result:
                return result
            self._sleep(0.0002)
        raise BenchError(f"pas de réponse : {what}")

    def _command(self, payload: bytes) -> None:
        if not self.session.send_normal(PORT_BENCH, payload):
            raise BenchError("impossible d'envoyer la commande (file pleine ?)")
        # Confirmée (ACK) : la calculatrice l'a reçue
        self._wait(lambda: self.session.normal.pending == 0, 5.0, "ACK de la commande")

    def _reply(self, code: int, timeout: float) -> bytes:
        found = []

        def check():
            while True:
                message = self.session.receive_normal()
                if message is None:
                    return bool(found)
                port, data = message
                if port == PORT_BENCH and data[:1] == bytes([code]):
                    found.append(data)
        self._wait(check, timeout, f"réponse 0x{code:02x}")
        return found[0]

    def _on_fast(self, frame) -> None:
        if frame.port != PORT_BENCH:
            return
        now = self._clock()
        if self._fast_first is None:
            self._fast_first = now
        self._fast_last = now
        self._fast_bytes += len(frame.payload)
        self._fast_frames += 1
        # Trous de numérotation (8 bits) comptés comme accusés : une trame
        # perdue ne bloque pas l'envoi à fenêtre
        gap = 0 if self._fast_seq is None else (frame.seq - self._fast_seq - 1) % 256
        self._fast_seq = frame.seq
        self._fast_accounted += 1 + gap

    def _usb_mark(self):
        stats = getattr(self.link, "stats", None)
        return stats.mark() if stats is not None else None

    def _usb_result(self, mark, seconds: float, reply: bytes) -> dict:
        """Compteurs USB de la mesure : vus de pi-sim (mark) et de la
        calculatrice (fin du rapport)."""
        result = {"usb": None, "calc_usb": None, "usb_seconds": seconds}
        if mark is not None:
            result["usb"] = self.link.stats.since(mark)
        if len(reply) >= 29:
            result["calc_usb"] = (_u32(reply, 17), _u32(reply, 21), _u32(reply, 25))
        if len(reply) >= 37:
            result["calc_display"] = (_u32(reply, 29), _u32(reply, 33))
        return result

    # --- Mesures ---

    def connect(self, timeout: float) -> None:
        self._log("connexion…")
        self._wait(lambda: self.session.connected, timeout,
                   "calculatrice (ouvrir l'app Discussion)")
        self.link.always_active = True
        self.session.on_fast = self._on_fast
        remote = self.session.remote_hello
        describe = getattr(self.link, "describe", None)
        via = ""
        if describe is not None:
            text = describe()
            via = f", {text}" if text.startswith(("Wi-Fi", "Bluetooth")) else f", USB par {text}"
        self._log(f"connecté à « {remote.name} », MTU {self.session.mtu} octets{via}")

    def latency(self, count: int) -> dict:
        samples, lost = [], 0
        # On laisse passer ce qui reste de la connexion
        end = self._clock() + 0.2
        while self._clock() < end:
            self.pump()
        for _ in range(count):
            before = self.session.pongs
            start = self._clock()
            self.session.ping()
            try:
                self._wait(lambda: self.session.pongs > before, PING_TIMEOUT, "PONG")
            except BenchError:
                lost += 1
                continue
            samples.append((self._clock() - start) * 1000)
        if not samples:
            raise BenchError("aucun PONG reçu")
        return {
            "count": count, "lost": lost,
            "mean": statistics.mean(samples), "max": max(samples),
            "min": min(samples), "median": statistics.median(samples),
        }

    def upload(self, duration: float) -> dict:
        """Pi -> calculatrice."""
        mtu = self.session.mtu
        payload = bytes(mtu)
        self._command(bytes([BENCH_RESET]))
        mark = self._usb_mark()
        sent_frames = 0
        start = self._clock()
        # Sans fil : jamais plus de trames en route que la fenêtre de crédits
        # du Pi (au-delà, il jette les plus anciennes)
        ready = getattr(self.link, "fast_ready", None) or (lambda: True)
        wait = getattr(self.link, "wait_space", None)
        while self._clock() - start < duration:
            sent_now = 0
            while self.link.queued_frames < UPLOAD_QUEUE and ready():
                if not self.session.send_fast(PORT_BENCH, payload):
                    raise BenchError("session perdue pendant l'envoi")
                sent_frames += 1
                sent_now += 1
                if self.link.queued_frames == 0:
                    break         # TCP : envoi direct, pas de file
            self.pump()
            if not sent_now:
                # File pleine : attendre qu'elle se vide sans tourner à vide
                if wait is not None:
                    wait(0.002)
                else:
                    self._sleep(0.0002)
        elapsed = self._clock() - start
        unsent = self.link.queued_frames
        self.link.drop_queued()   # ce qui n'est pas parti ne compte pas
        self._command(bytes([BENCH_REPORT]))
        reply = self._reply(BENCH_REPORT_REPLY, 5.0)
        received, frames, lost = _u32(reply, 1), _u32(reply, 5), _u32(reply, 9)
        result = {
            "seconds": elapsed, "bytes": received, "frames": frames,
            "sent_frames": sent_frames - unsent, "lost": lost, "mtu": mtu,
        }
        result.update(self._usb_result(mark, self._clock() - start, reply))
        return result

    def download(self, duration: float) -> dict:
        """Calculatrice -> Pi."""
        self._fast_bytes = self._fast_frames = 0
        self._fast_first = self._fast_last = None
        self._fast_seq, self._fast_accounted = None, 0
        milliseconds = int(duration * 1000)
        window = self.download_window()
        self._command(bytes([BENCH_RESET]))
        mark = self._usb_mark()
        start = self._clock()
        acked = {"count": 0, "at": 0.0}

        def acknowledge():
            # Accusé dès un tiers de la fenêtre reçu, ou 20 ms après une trame
            count = self._fast_accounted
            if count == acked["count"]:
                return
            now = self._clock()
            if count - acked["count"] >= max(1, window // 3) or now - acked["at"] >= 0.02:
                if self.session.send_normal(PORT_BENCH, bytes([BENCH_ACK]) + count.to_bytes(4, "little")):
                    acked["count"], acked["at"] = count, now
        command = bytes([BENCH_SEND]) + milliseconds.to_bytes(2, "little")
        if window:
            command += window.to_bytes(2, "little")
        self._pump_hook = acknowledge if window else None
        try:
            self._command(command)
            reply = self._reply(BENCH_SEND_DONE, duration + 10.0)
            # Les dernières trames peuvent arriver juste après la réponse
            end = self._clock() + 0.3
            while self._clock() < end:
                self.pump()
        finally:
            self._pump_hook = None
        sent, sent_frames = _u32(reply, 1), _u32(reply, 5)
        result = {
            "seconds": duration, "bytes": self._fast_bytes, "frames": self._fast_frames,
            "sent_bytes": sent, "sent_frames": sent_frames, "mtu": self.session.mtu, "window": window,
        }
        result.update(self._usb_result(mark, self._clock() - start, reply))
        return result


    def _on_echo(self, frame) -> None:
        payload = frame.payload
        if frame.port != PORT_BENCH or len(payload) < 13 or payload[0] != ECHO_MARK:
            return
        sent_at = int.from_bytes(payload[5:13], "little") / 1e9
        self._echo_rtts.append((self._clock() - sent_at) * 1000)

    def fast_echo(self, duration: float = 0.0, file_size: int = 0) -> dict:
        """Canal 3 en écho pendant duration s : seul, ou pendant des envois et
        lectures enchaînés d'un fichier de file_size octets."""
        self._command(bytes([BENCH_ECHO, 1]))
        self._command(bytes([BENCH_RESET]))
        self._echo_rtts = []
        self.session.on_fast = self._on_echo
        counter = {"sent": 0}
        replaced_before = self.session.fast.stats.replaced
        mark = self._usb_mark()
        start = self._clock()
        next_at = [start]

        def stream():
            now = self._clock()
            while now >= next_at[0]:
                payload = (bytes([ECHO_MARK]) + counter["sent"].to_bytes(4, "little")
                           + int(now * 1e9).to_bytes(8, "little"))
                if self.session.queue_fast(PORT_BENCH, payload):
                    counter["sent"] += 1
                next_at[0] += ECHO_PERIOD

        def pump():
            self.pump()
            stream()
        result = {}
        try:
            if file_size:
                # Envois et lectures enchaînés pendant au moins duration s
                client = FileClient(self.session, pump, clock=self._clock, sleep=self._sleep)
                data = bytes(10 if i % 64 == 63 else 97 + i * 7 % 26 for i in range(file_size))
                result.update(up=0.0, down=0.0, transfers=0, size=file_size)
                while True:
                    begin = self._clock()
                    client.send("numbench.py", data)
                    result["up"] += self._clock() - begin
                    begin = self._clock()
                    back = client.get("numbench.py")
                    result["down"] += self._clock() - begin
                    if back != data:
                        raise BenchError("le fichier relu ne correspond pas")
                    result["transfers"] += 1
                    if self._clock() - start >= duration:
                        break
                client.delete("numbench.py")
            else:
                while self._clock() - start < duration:
                    pump()
                    self._sleep(0.0005)
            seconds = self._clock() - start
            # Les derniers échos
            end = self._clock() + 0.3
            while self._clock() < end:
                self.pump()
        except FileError as error:
            raise BenchError(f"transfert pendant la mesure : {error}")
        finally:
            self.session.on_fast = self._on_fast
        usb_seconds = self._clock() - start
        self._command(bytes([BENCH_ECHO, 0]))
        self._command(bytes([BENCH_REPORT]))
        reply = self._reply(BENCH_REPORT_REPLY, 5.0)
        result.update(self._usb_result(mark, usb_seconds, reply))
        rtts = self._echo_rtts
        result.update({
            "seconds": seconds, "sent": counter["sent"], "echoed": len(rtts),
            "replaced_calc": _u32(reply, 13) if len(reply) >= 17 else None,
            "replaced_pi": self.session.fast.stats.replaced - replaced_before,
            "mean": statistics.mean(rtts) if rtts else None,
            "max": max(rtts) if rtts else None,
            "p50": _percentile(rtts, 50), "p95": _percentile(rtts, 95), "p99": _percentile(rtts, 99),
            "peaks": sum(1 for rtt in rtts if rtt > PEAK_MS),
        })
        return result

    def files(self, size: int) -> dict:
        """Envoi puis lecture d'un script de size octets (canal 1)."""
        client = FileClient(self.session, self.pump, clock=self._clock, sleep=self._sleep)
        name = "numbench.py"
        while True:
            data = bytes(10 if i % 64 == 63 else 97 + i * 7 % 26 for i in range(size))
            start = self._clock()
            try:
                client.send(name, data)
                break
            except FileError as error:
                if error.code != REFUSE_NO_SPACE or size <= 1024:
                    raise BenchError(f"envoi du fichier : {error}")
                size //= 2         # pas la place : plus petit
        up = self._clock() - start
        start = self._clock()
        try:
            back = client.get(name)
        except FileError as error:
            raise BenchError(f"lecture du fichier : {error}")
        down = self._clock() - start
        try:
            client.delete(name)
        except FileError:
            pass
        if back != data:
            raise BenchError("le fichier relu ne correspond pas")
        return {"size": size, "up": up, "down": down}


def _rate(result: dict) -> str:
    seconds = result["seconds"]
    useful = result["bytes"] / seconds / 1024
    raw = (result["bytes"] + 12 * result["frames"]) / seconds / 1024
    return (f"{useful:.1f} Ko/s utiles ({raw:.1f} Ko/s avec les en-têtes), "
            f"{result['frames'] / seconds:.0f} trames/s")


def usb_report(result: dict, log) -> None:
    """Lignes « USB » d'une mesure : vérifie que chaque échange porte
    plusieurs trames et ce que coûte chaque requête."""
    seconds = max(result.get("usb_seconds") or 0.0, 1e-6)
    usb = result.get("usb")
    if usb is not None and usb.exchanges:
        requests = usb.requests
        writes, reads, status = requests["write"], requests["read"], requests["status"]
        full_reads = reads - usb.empty_reads

        def timing(name):
            if not requests[name]:
                return "—"
            mean = usb.seconds[name] / requests[name] * 1000
            return f"{mean:.2f} ms (max {usb.longest[name] * 1000:.1f})"
        if getattr(usb, "transport", "ep0") == "bulk":
            log(f"  USB bulk : écritures {writes / seconds:.0f}/s "
                f"({usb.bytes_written / max(writes, 1) / 1024:.1f} Ko et "
                f"{usb.frames_written / max(writes, 1):.1f} trames chacune, durée {timing('write')}), "
                f"lectures {reads / seconds:.0f}/s ({usb.bytes_read / max(reads, 1):.0f} octets chacune)")
            log(f"        {usb.bytes_written / seconds / 1024:.1f} Ko/s écrits, "
                f"{usb.bytes_read / seconds / 1024:.1f} Ko/s lus (en-têtes compris)")
            if writes:
                log(f"        écriture : libusb occupé {100 * usb.seconds['write'] / seconds:.0f} % du temps, "
                    f"trous entre deux lots {100 * usb.gap_seconds / seconds:.0f} % "
                    f"({1000 * usb.gap_seconds / max(usb.gaps, 1):.2f} ms chacun), "
                    f"rien à écrire {100 * usb.starved_seconds / seconds:.0f} %")
        else:
            log(f"  USB : {usb.exchanges / seconds:.0f} échanges/s ; ÉCRIRE {writes / seconds:.0f}/s, "
                f"LIRE {reads / seconds:.0f}/s ({full_reads / seconds:.0f}/s non vides), "
                f"ÉTAT {status / seconds:.0f}/s")
            log(f"        trames par ÉCRIRE {usb.frames_written / max(writes, 1):.1f}, "
                f"par LIRE non vide {usb.frames_read / max(full_reads, 1):.1f} ; "
                f"durée ÉCRIRE {timing('write')}, LIRE {timing('read')}, ÉTAT {timing('status')}")
    calc = result.get("calc_usb")
    if calc is not None and calc[0]:
        requests, busy, busy_ms = calc
        each = busy_ms / max(busy, 1)
        each_text = f"{each:.1f} ms" if each >= 1 else f"{each * 1000:.0f} µs"
        log(f"        calculatrice : {requests / seconds:.0f} requêtes ou paquets/s reçus, "
            f"service USB {100 * busy_ms / (seconds * 1000):.0f} % du temps "
            f"({busy / seconds:.0f} passages/s, {each_text} chacun)")
        display = result.get("calc_display")
        if display is not None:
            waits, wait_ms = display
            log(f"        calculatrice : {waits / seconds:.0f} images/s dessinées, "
                f"attente de l'écran {100 * wait_ms / (seconds * 1000):.0f} % du temps")


BATCH_SIZES = (4096, 16384, 65536)
PEAK_MS = 50.0          # canal 3 : aller-retour compté comme un pic


def _percentile(values, percent):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(percent / 100 * (len(ordered) - 1))))
    return ordered[index]


def batch_sweep(bench, link, log, duration: float) -> list:
    """USB bulk : débit Pi -> calculatrice selon la taille des écritures
    (une écriture = plusieurs trames ; libusb la découpe en URB en vol)."""
    rows = []
    if not hasattr(link, "batch_bytes"):
        log("  (--lots : USB seulement)")
        return rows
    kept = link.batch_bytes
    try:
        for size in BATCH_SIZES:
            link.batch_bytes = size
            result = bench.upload(duration)
            rate = result["bytes"] / result["seconds"] / 1024
            rows.append((size, rate))
            usb = result.get("usb")
            gaps = f", trous {100 * usb.gap_seconds / max(result['seconds'], 1e-6):.0f} %" if usb else ""
            log(f"  lots de {size // 1024:>2} Ko : {rate:7.1f} Ko/s utiles{gaps}")
    finally:
        link.batch_bytes = kept
    return rows


def wifi_line(before, after) -> str:
    """Borne Wi-Fi du Pi pendant le banc (point 20) : fixée ou non
    (num wifi fixer-borne) et bascules entre le début et la fin."""
    if before is None or after is None:
        return "Wi-Fi du Pi : inconnu (pi-sim du Pi trop ancien, ou pas de réponse)"
    if not after.get("reseau"):
        return "Wi-Fi du Pi : pas connecté à une box (point d'accès ou Bluetooth seul)"
    pinned = after.get("fixee")
    where = f"borne {after.get('borne') or '?'}"
    state = (f"fixée ({pinned})" if pinned == after.get("borne") else f"fixée sur {pinned}, autre borne utilisée") \
        if pinned else "non fixée"
    roams = max(0, int(after.get("bascules", 0)) - int(before.get("bascules", 0)))
    return (f"Wi-Fi du Pi : « {after['reseau']} », {where}, {state} ; "
            f"{roams} bascule{'s' if roams > 1 else ''} de borne pendant la mesure")


def run(link, session, log, pings: int = 100, duration: float = 10.0,
        connect_timeout: float = 15.0, file_size: int = 32768, batches: bool = False) -> int:
    bench = Bench(link, session, log=log)
    process = ProcessMeter()

    def timeouts(before):
        n = link.timeouts - before
        if n:
            log(f"  ! {n} requête(s) USB expirée(s) (500 ms chacune)")
        cpu, memory = process.sample()      # charge de pi-sim pendant cette partie
        log(f"  pi-sim : CPU {cpu:.0f} %, mémoire {show_mb(memory / MB if memory else None)}")

    ask_wifi = getattr(link, "ask_wifi", None)     # Wi-Fi ou Bluetooth : borne du Pi (point 20)
    try:
        bench.connect(connect_timeout)
        wifi_before = ask_wifi() if ask_wifi else None

        log(f"latence aller-retour (PING/PONG, {pings} essais)…")
        before = link.timeouts
        lat = bench.latency(pings)
        log(f"  moyenne {lat['mean']:.1f} ms, max {lat['max']:.1f} ms "
            f"(min {lat['min']:.1f}, médiane {lat['median']:.1f}), "
            f"perdus {lat['lost']}/{lat['count']}")
        timeouts(before)

        log(f"débit Pi -> calculatrice ({duration:g} s, trames de {session.mtu} octets)…")
        before = link.timeouts
        up = bench.upload(duration)
        log(f"  {_rate(up)}")
        log(f"  {up['frames']} trames reçues sur {up['sent_frames']} envoyées, "
            f"{up['lost']} perdues (trous de numérotation)")
        usb_report(up, log)
        timeouts(before)

        if batches:
            log(f"débit Pi -> calculatrice selon la taille des écritures USB ({duration:g} s chacune)…")
            before = link.timeouts
            batch_sweep(bench, link, log, duration)
            timeouts(before)

        log(f"débit calculatrice -> Pi ({duration:g} s, trames de {session.mtu} octets)…")
        before = link.timeouts
        down = bench.download(duration)
        log(f"  {_rate(down)}")
        log(f"  {down['frames']} trames reçues sur {down['sent_frames']} envoyées"
            + (f" (fenêtre de {down['window']} trames : la calculatrice attend les accusés du Mac)"
               if down.get("window") else ""))
        usb_report(down, log)
        timeouts(before)

        if file_size > 0:
            log(f"fichier (canal 1) : envoi puis lecture de numbench.py ({file_size} octets)…")
            before = link.timeouts
            result = bench.files(file_size)
            size = result["size"]
            log(f"  envoi   : {size / result['up'] / 1024:.1f} Ko/s "
                f"({size} octets en {result['up']:.2f} s)")
            log(f"  lecture : {size / result['down'] / 1024:.1f} Ko/s "
                f"({size} octets en {result['down']:.2f} s), contenu identique")
            timeouts(before)

        def echo_report(result):
            sent, echoed = result["sent"], result["echoed"]
            lost = sent - echoed
            log(f"  {echoed / result['seconds']:.0f} trames/s revenues, "
                f"pertes {lost}/{sent} ({100 * lost / max(sent, 1):.1f} %)")
            if result["mean"] is not None:
                log(f"  aller-retour moyen {result['mean']:.1f} ms, max {result['max']:.1f} ms ; "
                    f"médiane {result['p50']:.1f}, 95 % sous {result['p95']:.1f}, 99 % sous {result['p99']:.1f} ; "
                    f"{result['peaks']} pic(s) au-delà de {PEAK_MS:.0f} ms")
            if result["replaced_calc"] is not None:
                log(f"  trames écrasées dans les files : calculatrice {result['replaced_calc']}, "
                    f"pi-sim {result['replaced_pi']}")
            usb_report(result, log)

        log(f"canal 3 seul ({duration:g} s, 100 trames/s de 13 octets, en écho)…")
        before = link.timeouts
        echo_report(bench.fast_echo(duration=duration))
        timeouts(before)
        if file_size > 0:
            size = result["size"]          # celui qui a tenu dans la calculatrice
            log(f"canal 3 pendant des transferts de fichier ({duration:g} s, "
                f"envois et lectures de {size} octets enchaînés)…")
            before = link.timeouts
            loaded = bench.fast_echo(duration=duration, file_size=size)
            echo_report(loaded)
            count = loaded["transfers"]
            log(f"  fichier en même temps ({count} aller-retour) : "
                f"envoi {count * size / loaded['up'] / 1024:.1f} Ko/s, "
                f"lecture {count * size / loaded['down'] / 1024:.1f} Ko/s")
            timeouts(before)
        log(f"pi-sim sur tout le banc : {process.describe()}")
        if ask_wifi:
            log(wifi_line(wifi_before, ask_wifi()))
    except BenchError as error:
        log(f"échec : {error}")
        return 1
    finally:
        link.always_active = False
        session.on_fast = None
    return 0

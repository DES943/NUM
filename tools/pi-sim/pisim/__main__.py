"""pi-sim : python -m pisim {tcp,usb,bench,ls,send,get,rm,pong,video,stream} ...

tcp : avec le simulateur (pi-sim écoute, le simulateur se connecte).
usb : avec la vraie calculatrice branchée en USB (app Discussion ouverte).
bench : mesure la latence et le débit de la liaison (USB par défaut).
ls [extension], send FICHIER [--name NOM], get NOM [DESTINATION] [--crlf],
rm NOM : fichiers de la calculatrice (USB par défaut, --link tcp pour le
  simulateur). La calculatrice stocke les scripts en LF ; get --crlf les
  récupère avec des fins de ligne Windows.
pong [--auto] : jouer contre la calculatrice (app Pong), canal 3.
library [DOSSIER…] : bibliothèque de vidéos pour l'app Vidéo (par défaut
  samples/ et videos/) ; la calculatrice choisit dans la liste et envoie
  ses réglages, pi-sim convertit à la demande, en mémoire (--cache-mo,
  --limiter-cpu N pour simuler un processeur plus lent). --bench : chaque
  vidéo 10 s (et sa version YUV, ou --bench-formats), puis un tableau.
video FICHIER [--loop] : envoyer une vidéo, un GIF, un PNG animé, un .numv
  ou un dossier d'images à l'app Vidéo ; video --check FICHIER : lisible
  ici ? (sans calculatrice), --capture IMAGE.png [--at S] : avant/après ; stream [--bench] : mire générée (et banc de
  chaque format). Options : --format, --delta/--no-delta (tuiles changées
  seulement ; par défaut pour video et library),
  --fps, --dither none|bayer|fs (formats palette).
prepare VIDÉO -o FICHIER.numv [--format] [--fps] : convertir une fois en
  tuiles (.numv), lisible ensuite sans décodeur.
profile VIDÉO [--formats …] [--fps 15] [--seconds 10] [--workers N] : temps
  de conversion par étape, avant/après, et images/s atteintes ici.

Console de chat : chaque ligne tapée part sur le canal 2 (port chat). Les
messages reçus s'affichent. Commandes : /ls [ext], /send FICHIER [NOM],
/get NOM [DESTINATION] [--crlf], /rm NOM, /quit.
"""

import time as _time
_IMPORTED = _time.monotonic()       # avant les imports de pi-sim (démarrage mesuré)

import argparse
import os
import queue
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

from .link_tcp import DEFAULT_HOST, DEFAULT_PORT, TcpServerLink
from .link_usb import UsbHostLink
from . import bench, convert, fastconv, library, meter, numv, pong, video
from .frame import DEFAULT_MTU, LARGE_MTU
from .files import FileClient, FileError, script_name_ok, to_crlf
from .session import CAP_CHAT, CAP_FILES, CAP_RELAY, PORT_CHAT, BLE_WINDOW, WIRELESS_WINDOW, Hello, Session


def _log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def process_age(now=None) -> float:
    """Secondes depuis le lancement du processus (Linux : /proc, démarrage
    de Python compris), sinon depuis l'import de ce module."""
    now = time.monotonic() if now is None else now
    try:
        with open("/proc/self/stat", encoding="ascii") as f:
            start_ticks = int(f.read().rsplit(")", 1)[1].split()[19])
        with open("/proc/uptime", encoding="ascii") as f:
            uptime = float(f.read().split()[0])
        return max(0.0, uptime - start_ticks / os.sysconf("SC_CLK_TCK"))
    except (OSError, ValueError, IndexError, AttributeError):
        return now - _IMPORTED


def notify_ready() -> bool:
    """systemd (Type=notify) : pi-sim est prêt. Sans systemd : rien."""
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return False
    import socket
    if address.startswith("@"):
        address = "\0" + address[1:]       # socket abstraite
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.connect(address)
            sock.sendall(b"READY=1\nSTATUS=USB ouvert")
        return True
    except OSError:
        return False


def _stage(label: str) -> None:
    """Étape du démarrage, avec le temps depuis le lancement du processus
    (num demarrage les lit dans le journal)."""
    _log(f"démarrage : {label} ({process_age():.1f} s après le lancement de pi-sim)")


def _read_stdin(lines: "queue.Queue") -> None:
    for line in sys.stdin:
        lines.put(line.rstrip("\n"))
    lines.put(None)


def _direct_mtu() -> int:
    """MTU annoncé sur une liaison directe (USB, TCP) : LARGE_MTU, ou
    PISIM_MTU (ex. 512 : comparer avec l'ancien fonctionnement)."""
    text = os.environ.get("PISIM_MTU", "")
    return max(64, min(LARGE_MTU, int(text))) if text.isdigit() else LARGE_MTU


def _is_local_pi() -> bool:
    if sys.platform != "linux":
        return False
    try:
        with open("/proc/device-tree/model", "rb") as model:
            return model.read(128).startswith(b"Raspberry Pi")
    except OSError:
        return False


BLUETOOTH_START_TRIES = 6
BLUETOOTH_RETRY_S = 5.0


def _open(kind: str, host=DEFAULT_HOST, port=DEFAULT_PORT, args=None):
    """(liaison, session) prêtes à être servies par link.poll() et session.tick().

    kind : tcp (simulateur), usb/ep0/bulk (calculatrice), wifi (à travers un
    Pi, args.pi ou mDNS). args.sans_fil (Pi) : la liaison est partagée avec
    un pair sans fil (wireless.RelayLink)."""
    link = None
    hello = None
    relay_enabled = args is not None and getattr(args, "sans_fil", False)
    if kind in ("wifi", "ble", "sans-fil"):
        from . import wireless
        # Wi-Fi : trames de 2036 octets de bout en bout (Mac -> Pi -> USB), comme
        # en USB direct ; Bluetooth : 512 (le débit radio ne gagne rien à plus)
        hello = Hello(name=f"{wireless.client_name()} (Wi-Fi)"[:32],
                      window=WIRELESS_WINDOW if kind == "wifi" else BLE_WINDOW,
                      mtu=_direct_mtu() if kind == "wifi" else DEFAULT_MTU)
    elif relay_enabled or _is_local_pi():
        hello = Hello(capabilities=CAP_CHAT | CAP_FILES | CAP_RELAY, mtu=_direct_mtu())
    else:
        hello = Hello(mtu=_direct_mtu())
    session = Session(send_bytes=lambda data: link.send(data),
                      close_link=lambda: link.close_client(), log=_log, hello=hello)
    if kind in ("wifi", "ble", "sans-fil"):
        # sans-fil : Wi-Fi si le Pi y est joignable, sinon Bluetooth (point 10)
        link = _open_wifi(session, args, transport="auto" if kind == "sans-fil" else kind)
        return link, session
    relay = None
    owner = session
    # MODULE (nom + état des connexions) à chaque session : nom NUM-xxxx sur
    # un Pi ou un Pi virtuel (--nom-module), vide ailleurs (Mac). Plus d'heure.
    module_name = [getattr(args, "nom_module", None) or ""]
    if not module_name[0] and (relay_enabled or _is_local_pi()):
        from . import wireless
        module_name[0] = wireless.pi_name()
    from . import pi_status
    session.module_info = lambda: pi_status.module_payload(module_name[0])
    if relay_enabled:
        from . import wireless
        from . import ble
        from .wifi_service import WirelessService, default_wifi
        store = wireless.open_store(wireless.PI_APP, getattr(args, "nom_module", None) or wireless.pi_name())
        module_name[0] = store.name
        server = wireless.PeerServer(store, port=args.port_sans_fil, log=_log)
        relay = wireless.RelayLink(session, server, log=_log)
        owner = relay
        # Bluetooth activable plus tard (Labo > Sans-fil) ; --bluetooth : dès le départ
        bluetooth = ble.BluetoothSwitch(lambda: ble.BlePeripheral(store.name, server.accept_pipe, log=_log), log=_log)
        relay.extra.append(bluetooth)
        if getattr(args, "bluetooth", False):
            def start_bluetooth():
                # Dans un fil : bless et BlueZ (D-Bus) prennent plusieurs
                # secondes au boot, l'USB n'attend pas
                for attempt in range(BLUETOOTH_START_TRIES):
                    try:
                        bluetooth.start()
                        _stage("Bluetooth annoncé")
                        return
                    except Exception as error:          # pas de BlueZ, pas de bless, pas de droits
                        if attempt == BLUETOOTH_START_TRIES - 1 or "bless absent" in str(error):
                            _log(f"Bluetooth : indisponible ({error}) ; Wi-Fi seulement")
                            return
                        time.sleep(BLUETOOTH_RETRY_S)   # bluetoothd pas encore prêt au démarrage
            threading.Thread(target=start_bluetooth, daemon=True, name="Bluetooth : démarrage").start()
        wifi = default_wifi(store.name)
        # Arrêt et redémarrage du Pi (Labo > Sans-fil) : seulement par la
        # calculatrice branchée en USB sur ce Pi ; PISIM_ARRET=simule pour
        # les essais avec le simulateur (la session se ferme, rien ne s'éteint)
        power = None
        if os.environ.get("PISIM_ARRET") == "simule":
            power = "simule"
        elif kind in ("usb", "ep0", "bulk") and wifi is not None and type(wifi).__name__ == "SystemWifi":
            power = "systeme"
        from . import audio
        headsets = audio.shared()
        if headsets is None:
            headsets = audio.default_audio(log=_log)
            audio.set_shared(headsets)
            if headsets is not None:
                def start_audio():
                    # Agent Bluetooth, puis le dernier casque s'il est allumé
                    headsets.start()
                    time.sleep(audio.RECONNECT_DELAY_S)
                    try:
                        headsets.reconnect_last()
                    except audio.AudioError:
                        pass
                threading.Thread(target=start_audio, daemon=True, name="audio : démarrage").start()
        service = WirelessService(session, relay, store, wifi=wifi, log=_log, bluetooth=bluetooth, power=power,
                                  audio=headsets)
        relay.services.append(service)
        # État du module (icônes du Labo) et notifications des changements
        from . import presence
        watcher = presence.ModuleWatcher(wifi=wifi, audio=headsets, relay=relay, bluetooth=bluetooth,
                                         service=service, notify=relay.notify, log=_log)
        watcher.start()
        relay.extra.append(watcher)
        relay.wifi_report = watcher.wifi_report

        def module_info():
            flags, signal, peer = watcher.state()
            return pi_status.module_payload(module_name[0], flags, signal, peer)
        session.module_info = module_info
        relay.module_info = module_info
        if getattr(args, "relier", None):
            _start_bridge(service, args)
        else:
            service.resume_link()       # module relié avant l'arrêt : relié de nouveau (point 10)
    if kind == "tcp":
        inner = TcpServerLink(owner, host, port, log=_log)
        _log(f"pi-sim écoute sur {inner.address[0]}:{inner.address[1]} "
             "(lancer le simulateur et ouvrir Discussion)")
    else:
        # usb : bulk si la calculatrice l'offre, sinon endpoint 0 ; ep0 ou bulk : forcé
        mode = {"usb": "auto", "ep0": "ep0", "bulk": "bulk"}[kind]
        inner = UsbHostLink(owner, log=_log, mode=mode)
        forced = "" if mode == "auto" else f", {kind} forcé"
        _log(f"pi-sim cherche la calculatrice en USB{forced} (ouvrir l'app)")
    if relay is not None:
        relay.inner = inner
        link = relay
    else:
        link = inner
    return link, session


def _start_bridge(service, args):
    """--relier MODULE : pont vers la calculatrice d'un autre module (Pi
    virtuel sur le Mac, ou Pi en ligne de commande)."""
    from . import wireless
    from .bridge import Bridge
    text = args.relier
    target = want = None
    if getattr(args, "par_bluetooth", False):
        want = next((i for i, n, _ in service.store.pairs() if n.upper() == text.upper()), None)
        pair_code = None
        if want is None or service.store.key_for(want) is None:
            def pair_code():
                if args.code:
                    return int(args.code)
                return int(input("code à 4 chiffres affiché sur l'autre calculatrice : ").strip() or -1)
        service.bridge = Bridge(service.relay, service.store, want_id=want, pair_code=pair_code, transport="ble",
                                ble_name=text, log=_log)
        return
    if text.upper().startswith("NUM-") and ":" not in text:
        for found in wireless.discover(4.0):
            if found.name.upper() == text.upper():
                target, want = (found.host, found.port), found.ident
                break
        if target is None:
            for ident, name, entry in service.store.pairs():
                if name.upper() == text.upper() and entry.get("adresse"):
                    target, want = (entry["adresse"], entry.get("port", wireless.DEFAULT_PORT)), ident
        if target is None:
            raise SystemExit(f"module « {text} » introuvable en mDNS (même réseau ? sinon --relier ADRESSE)")
    else:
        target = wireless.parse_target(text)
        # Adresse d'un module déjà appairé : pas de nouveau code
        for ident, _, entry in service.store.pairs():
            if entry.get("adresse") == target[0] and entry.get("port", wireless.DEFAULT_PORT) == target[1]:
                want = ident
    pair_code = None
    paired = want is not None and service.store.key_for(want) is not None
    if not paired:
        def pair_code():
            if args.code:
                return int(args.code)
            return int(input("code à 4 chiffres affiché sur l'autre calculatrice : ").strip() or -1)
    service.bridge = Bridge(service.relay, service.store, target=target, want_id=want, pair_code=pair_code, log=_log)


def _open_wifi(session, args, pair_code=None, transport="wifi"):
    """Mac : liaison à travers le Pi, en Wi-Fi (--pi HÔTE[:PORT], sinon
    mDNS) ou en Bluetooth (transport="ble")."""
    from . import wireless
    store = wireless.open_store(wireless.CLIENT_APP, wireless.client_name())
    target = wireless.parse_target(args.pi) if args is not None and getattr(args, "pi", None) else None
    if pair_code is None and not store.pairs():
        raise SystemExit("aucun Pi appairé : lancer d'abord « python -m pisim pair »")
    if transport == "ble":
        _log("Bluetooth : recherche du Pi (service NUM Link)")
    elif transport == "auto":
        _log("sans fil : Wi-Fi (mDNS) si le Pi y est, sinon Bluetooth")
    else:
        where = f"{target[0]}:{target[1]}" if target else "mDNS (_numlink._tcp)"
        _log(f"Wi-Fi : recherche du Pi ({where})")
    return wireless.WifiClientLink(session, store, log=_log, target=target, pair_code=pair_code,
                                   transport=transport)


def split_command(text: str) -> list:
    """Mots d'une commande de la console (/send, /get…). Les \\ des chemins
    Windows restent tels quels (shlex.split les prenait pour des
    échappements : C:\\a\\b.py devenait C:ab.py) ; un chemin avec espace ou
    apostrophe se met entre guillemets doubles."""
    lexer = shlex.shlex(text, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ""
    lexer.commenters = ""
    return list(lexer)


def _progress(what: str):
    """Affiche l'avancement d'un transfert (une ligne qui se réécrit)."""
    state = {"last": 0.0, "start": time.monotonic()}

    def show(done: int, total: int) -> None:
        now = time.monotonic()
        if done < total and now - state["last"] < 0.2:
            return
        state["last"] = now
        rate = done / max(now - state["start"], 1e-6) / 1024
        percent = 100 * done // total if total else 100
        end = "\n" if done >= total else ""
        print(f"\r  {what} : {done}/{total} octets ({percent} %, {rate:.1f} Ko/s)",
              end=end, flush=True)
    return show


def _file_command(client: FileClient, words) -> None:
    """Commande fichiers (ls, send, get, rm) ; lève FileError."""
    command, rest = words[0], [w for w in words[1:] if w != "--crlf"]
    crlf = "--crlf" in words[1:]
    if command == "ls":
        entries = client.list(rest[0] if rest else "")
        if not entries:
            _log("aucun fichier")
        for name, size in sorted(entries):
            print(f"  {size:>6}  {name}", flush=True)
    elif command == "send":
        if not rest:
            raise FileError("send FICHIER [NOM]")
        path = rest[0]
        name = rest[1] if len(rest) > 1 and rest[1] else os.path.basename(path)
        if not script_name_ok(name):
            _log(f"attention : « {name} » n'est pas un nom de script valide "
                 "(minuscules, chiffres, _ et .py) : la calculatrice va le refuser")
        with open(path, "rb") as source:
            data = source.read()
        start = time.monotonic()
        client.send(name, data, progress=_progress(f"envoi de {name}"))
        _log(f"{name} envoyé ({len(data)} octets en {time.monotonic() - start:.2f} s)")
    elif command == "get":
        if not rest:
            raise FileError("get NOM [DESTINATION] [--crlf]")
        name = rest[0]
        destination = rest[1] if len(rest) > 1 else name
        if os.path.isdir(destination):
            destination = os.path.join(destination, name)
        start = time.monotonic()
        data = client.get(name, progress=_progress(f"réception de {name}"))
        if crlf:
            data = to_crlf(data)
        with open(destination, "wb") as target:
            target.write(data)
        _log(f"{name} reçu ({len(data)} octets en {time.monotonic() - start:.2f} s) "
             f"-> {destination}")
    elif command == "rm":
        if not rest:
            raise FileError("rm NOM")
        if client.delete(rest[0]):
            _log(f"{rest[0]} supprimé")
        else:
            raise FileError(f"{rest[0]} : fichier absent")
    else:
        raise FileError(f"commande inconnue : {command}")


def run_files(args) -> int:
    link, session = _open(args.link, args.host, args.port, args)

    def pump():
        link.poll()
        session.tick()
        # Le chat continue d'arriver pendant un transfert
        while (message := session.receive_normal()) is not None:
            port, data = message
            if port == PORT_CHAT:
                _log(f"calculatrice : {data.decode('utf-8', errors='replace')}")
    client = FileClient(session, pump)
    try:
        end = time.monotonic() + args.timeout
        while not session.connected:
            if time.monotonic() > end:
                _log("pas de calculatrice (ouvrir l'app Discussion)")
                return 1
            pump()
            time.sleep(0.002)
        link.always_active = True      # interroger vite pendant le transfert
        words = [args.command] + [w for w in args.operands if w is not None]
        _file_command(client, words)
        return 0
    except (FileError, OSError) as error:
        _log(f"échec : {error}")
        return 1
    except KeyboardInterrupt:
        return 1
    finally:
        link.always_active = False
        session.close()
        link.close()


def run_pong(args) -> int:
    link, session = _open(args.link, args.host, args.port, args)
    try:
        return pong.run(link, session, _log, auto=args.auto, duration=args.duration)
    except KeyboardInterrupt:
        return 1
    finally:
        session.close()
        link.close()


def run_video(args) -> int:
    if args.command == "video":
        if args.check:
            if args.capture:
                return video.capture(args.file, args.capture, args.format, args.at, args.dither, _log)
            return video.check_file(args.file, args.format, _log, args.dither)
        # Le fichier est vérifié avant de chercher la calculatrice
        _log(f"décodeurs : {video.decoders().describe()}")
        try:
            tiles = video.open_tiles(args.file, args.format, _delta(args, True), _log, args.dither)
        except (video.VideoError, OSError) as error:
            _log(f"échec : {error}")
            return 1
    link, session = _open(args.link, args.host, args.port, args)
    try:
        if args.command == "video":
            return video.run_video(link, session, _log, tiles, delta=_delta(args, True), fps=args.fps,
                                   loop=args.loop)
        return video.run_stream(link, session, _log, args.format or video.DEFAULT_FORMAT, delta=_delta(args, False),
                                fps=args.fps, duration=args.duration, bench=args.bench,
                                bench_seconds=args.bench_seconds)
    except KeyboardInterrupt:
        return 1
    finally:
        session.close()
        link.close()


def _delta(args, default: bool) -> bool:
    """--delta / --no-delta ; sans rien : oui pour les vraies vidéos (video,
    library), non pour la mire (stream)."""
    return default if args.delta is None else args.delta


PRECALC_DELAY_S = 30.0      # précalcul lancé après le démarrage (le CPU va d'abord au boot)


def run_library(args) -> int:
    """Service num-link : l'USB (et le relais sans fil) d'abord, pour que la
    calculatrice ait une réponse au plus tôt ; la bibliothèque, les
    processus de conversion et le précalcul se préparent ensuite dans un
    fil, pendant que la boucle sert déjà la liaison (Discussion, Fichiers,
    HELLO de la Vidéo ; LISTE attend la bibliothèque)."""
    _stage("début")
    link, session = _open(args.link, args.host, args.port, args)
    _stage("liaison ouverte, pi-sim prêt")
    notify_ready()
    ready = {}

    def prepare():
        try:
            from . import native
            folders = args.folders or library.DEFAULT_FOLDERS
            books = library.Library(folders, args.format, _log, probe_cache=library.probe_cache_path())
            books.dither = args.dither
            ready["checked"] = library.check_library(books, _log)
            _stage("bibliothèque lue")
            if ready["checked"] != 0:
                return
            cache = convert.Cache(args.cache_mo, args.limiter_cpu, _log, workers=args.workers,
                                  tolerance=args.tolerance, smooth=args.lisser, hc=args.lz4 == "hc")
            ready["cache"] = cache
            cache.start_workers()
            _log(native.describe())
            _log(f"conversion à la demande : {cache.describe()}, {cache.workers} processus de conversion"
                 + (f", processeur {args.limiter_cpu:g} fois plus lent (--limiter-cpu)" if args.limiter_cpu > 1 else ""))
            _log(f"  tolérance {args.tolerance:g}, lissage {args.lisser}, LZ4 {args.lz4}")
            ready["books"] = books
            _stage("conversion prête")
        except Exception as error:          # le service redémarre ; la cause est dans le journal
            ready["error"] = error

    preparing = threading.Thread(target=prepare, daemon=True, name="démarrage : bibliothèque")
    preparing.start()
    precalc = None
    cache = None
    try:
        while preparing.is_alive():
            link.poll()
            session.tick()
            time.sleep(0.002)
        cache = ready.get("cache")
        if "error" in ready:
            _log(f"démarrage impossible : {ready['error']!r}")
            return 1
        if ready.get("checked", 1) != 0:
            return 1
        books = ready["books"]
        if args.precalc and not args.bench:
            from . import precalc as precalc_module
            precalc = precalc_module.Precalc(books, cache, library.PlaySettings(), _log)
            delay = max(0.0, PRECALC_DELAY_S - process_age())
            if delay:
                # Pas pendant le démarrage du système : le CPU va d'abord au boot
                timer = threading.Timer(delay, lambda: None if precalc._stop.is_set() else precalc.start())
                timer.daemon = True
                timer.start()
                _log(f"précalcul dans {delay:.0f} s")
            else:
                precalc.start()
        if args.bench:
            return library.run_bench(link, session, _log, books, args.bench_seconds,
                                     delta=_delta(args, True), fps=args.fps, formats=args.bench_formats,
                                     cache=cache)
        return library.run_library(link, session, _log, books, delta=_delta(args, True), fps=args.fps,
                                   cache=cache, precalc=precalc)
    except KeyboardInterrupt:
        return 130
    finally:
        if precalc is not None:
            precalc.stop()
        session.close()
        link.close()
        if cache is not None:
            cache.close()       # processus de conversion arrêtés ici (Ctrl+C compris)


def run_prepare(args) -> int:
    fmt_name = args.format or video.format_from_name(os.path.basename(args.file)) or video.DEFAULT_FORMAT
    out = args.output or os.path.splitext(args.file.rstrip("/\\"))[0] + ".numv"
    _log(f"décodeurs : {video.decoders().describe()}")
    _log(f"{args.file} -> {out} ({fmt_name}, {args.fps} images/s au plus)")
    try:
        numv.prepare(args.file, out, fmt_name, args.fps, name=args.name, log=_log, dither=args.dither,
                     tolerance=args.tolerance, hc=args.lz4 == "hc")
    except (video.VideoError, OSError) as error:
        _log(f"échec : {error}")
        return 1
    if not args.sans_son:
        from . import audio
        if not audio.store_audio_in_numv(args.file, out, log=_log):
            _log("pas de son gardé (vidéo muette ou ffmpeg absent)")
    # Miniature (choisie, sinon la plus riche en détails) et titre complet
    from . import thumbnails
    sections = {}
    if args.name:
        sections[numv.SECTION_TITLE] = args.name.encode("utf-8")
    try:
        image = thumbnails.from_user(args.miniature, args.file, numv.read_header(out).duration_ms / 1000, _log)
        if image is not None:
            sections[numv.SECTION_THUMB] = thumbnails.to_png(image)
            _log("miniature : " + (f"choisie ({args.miniature})" if args.miniature else "choisie automatiquement"))
        else:
            _log("miniature : aucune image utilisable")
    except (ValueError, OSError, video.VideoError) as error:
        _log(f"miniature : {error}")
    if sections:
        numv.write_sections(out, sections)
    return 0


def run_bench(args) -> int:
    link, session = _open(args.link, args.host, args.port, args)
    try:
        return bench.run(link, session, _log, pings=args.pings, duration=args.duration,
                         file_size=args.file_size, batches=args.lots)
    except KeyboardInterrupt:
        return 1
    finally:
        session.close()
        link.close()


def run_pair(args) -> int:
    """Mac : appairage si besoin, puis console de discussion à travers le Pi."""
    from . import wireless
    store = wireless.open_store(wireless.CLIENT_APP, wireless.client_name())
    pair_code = None
    if args.nouveau or not store.pairs():
        def pair_code():
            if args.code is not None:
                return int(args.code)
            try:
                text = input("Code affiché sur la calculatrice : ").strip()
            except EOFError:
                return None
            return int(text) if text.isdigit() else None
        _log("appairage : sur la calculatrice, ouvrir Labo > Liaison > Discussion ; le Pi y affiche un code")
    args.link = "ble" if args.bluetooth else "wifi"
    link = None
    from .session import Hello
    session = Session(send_bytes=lambda data: link.send(data), close_link=lambda: link.close_client(), log=_log,
                      hello=Hello(name=f"{wireless.client_name()} (Wi-Fi)"[:32],
                                  mtu=DEFAULT_MTU if args.bluetooth else _direct_mtu()))
    link = _open_wifi(session, args, pair_code=pair_code, transport=args.link)
    try:
        # Appairage et première connexion avant de lire le clavier (le code
        # est demandé par le fil de connexion)
        while link.conn is None and link.error is None:
            link.poll()
            time.sleep(0.02)
        if link.error is not None:
            link.close()
            return 1
        if pair_code is not None:
            _log(f"appairé avec « {link.peer_name} » ; la prochaine fois, pisim pair se connecte sans code")
    except KeyboardInterrupt:
        link.close()
        return 1
    if not args.say:
        _log("tapez un message, ou /send FICHIER, /get NOM, /ls, /quit")
    return run(args, opened=(link, session))


def run_scan(args) -> int:
    """pisim scan [--bluetooth] : ce que le Mac voit (diagnostic)."""
    if args.bluetooth:
        from . import ble
        try:
            devices = ble.scan_devices(args.secondes)
        except ConnectionError as error:
            print(f"échec : {error}")
            return 1
        lines = ble.describe_devices(devices, show_all=args.tout)
        services = sum(1 for d in devices if d["numlink"])
        print(f"Bluetooth : {len(devices)} appareil(s) vu(s) en {args.secondes:g} s, "
              f"{services} avec le service NUM Link ({ble.SERVICE_UUID})")
        for line in lines:
            print(line)
        if not lines:
            print("aucun appareil NUM (--tout pour tout afficher)")
        if services == 0:
            print("Pi absent : sur le Pi, num bluetooth etat et num journal ; le service NUM Link doit être "
                  "dans les UUID annoncés")
        return 0 if services else 1
    from . import wireless
    found = wireless.discover(timeout=args.secondes)
    print(f"Wi-Fi (mDNS {wireless.SERVICE_TYPE}) : {len(found)} Pi vu(s)")
    for f in found:
        print(f"  {f.name}  {f.host}:{f.port}")
    return 0 if found else 1


def pi_store_label(is_pi=None, system=None) -> str:
    """Point 29 : sur un vrai Pi, « ce Pi » ; ailleurs, l'identité de Pi
    est celle du Pi virtuel (pisim tcp --sans-fil, Pi simulé)."""
    if is_pi is None:
        is_pi = _is_local_pi()
    if is_pi:
        return "ce Pi"
    import platform
    machine = {"Darwin": "ce Mac", "Windows": "ce PC"}.get(system or platform.system(), "cet ordinateur")
    return f"Pi virtuel de {machine}"


def run_wireless_admin(args) -> int:
    from . import wireless
    stores = [(label, path) for label, path in ((pi_store_label(), wireless.config_path(wireless.PI_APP)),
                                                ("ce poste", wireless.config_path(wireless.CLIENT_APP)))
              if os.path.exists(path)]
    if not stores:
        _log("aucun appairage sur cette machine")
        return 0 if args.action == "liste" else 1
    from .secure import PairStore
    removed = 0
    for label, path in stores:
        store = PairStore(path, "?")
        if args.action == "liste":
            print(f"{label} : « {store.name} » ({path})")
            for ident, name, entry in store.pairs():
                where = f", vu en {entry['adresse']}" if entry.get("adresse") else ""
                last = f", dernière connexion {entry['vu']}" if entry.get("vu") else ""
                print(f"  {name}  id {ident.hex()[:8]}…  appairé le {entry.get('depuis', '?')}{last}{where}")
            if not store.pairs():
                print("  aucun pair")
        elif args.action == "nettoyer":
            for ident, name in store.tidy(stale_days=args.jours):
                removed += 1
                _log(f"{label} : pair « {name} » oublié ({ident[:8]}…) : doublon, ou pas vu depuis "
                     f"{args.jours:g} jours alors qu'un autre l'a été depuis")
        elif args.nom:
            gone = store.forget(args.nom)
            removed += len(gone)
            for ident in gone:
                _log(f"{label} : {args.nom} oublié ({ident[:8]}…)")
    if args.action == "nettoyer" and not removed:
        _log("aucun pair en double ni oublié")
    if args.action == "oublier" and not removed:
        _log("oublier NOM : nom ou identifiant inconnu (python -m pisim sans-fil liste)")
        return 1
    return 0


def run(args, opened=None) -> int:
    if opened is not None:
        link, session = opened
    elif args.command == "tcp":
        link, session = _open("tcp", args.host, args.port, args)
    else:
        link, session = _open(args.link, args=args)

    lines = queue.Queue()
    if not args.no_input:
        threading.Thread(target=_read_stdin, args=(lines,), daemon=True).start()
    pending_say = list(args.say or [])
    deadline = time.monotonic() + args.duration if args.duration else None

    def pump():
        link.poll()
        session.tick()
        show_messages()

    def show_messages():
        while True:
            message = session.receive_normal()
            if message is None:
                break
            port, data = message
            text = data.decode("utf-8", errors="replace")
            if port == PORT_CHAT:
                _log(f"calculatrice : {text}")
                if args.echo:
                    session.send_chat(f"Echo: {text}")
            else:
                _log(f"port {port} : {data!r}")

    client = FileClient(session, pump)

    try:
        while deadline is None or time.monotonic() < deadline:
            link.poll()
            session.tick()
            if session.connected and pending_say:
                if session.send_chat(pending_say[0]):
                    _log(f"moi : {pending_say.pop(0)}")
            show_messages()
            while session.failed:
                port, data = session.failed.popleft()
                _log(f"non remis (port {port}) : "
                     f"{data.decode('utf-8', errors='replace')}")
            try:
                line = lines.get_nowait()
            except queue.Empty:
                line = ""
            if line is None or line == "/quit":
                break
            if line.startswith("/"):
                try:
                    words = split_command(line[1:])
                except ValueError as error:
                    _log(f"commande illisible : {error}")
                    continue
                if not words:
                    continue
                link.always_active = True
                try:
                    _file_command(client, words)
                except (FileError, OSError) as error:
                    _log(f"échec : {error}")
                finally:
                    link.always_active = False
                continue
            if line:
                if not session.connected:
                    _log("pas connecté : message non envoyé")
                elif not session.send_chat(line):
                    _log("file d'envoi pleine : message non envoyé")
            time.sleep(0.002)
    except KeyboardInterrupt:
        pass
    session.close()
    link.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pisim", description=__doc__.splitlines()[0])
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--echo", action="store_true", help="répondre « Echo: … » à chaque message")
    common.add_argument("--say", action="append", help="message à envoyer dès la connexion (répétable)")
    common.add_argument("--no-input", action="store_true", help="ne pas lire le clavier")
    common.add_argument("--duration", type=float, help="s'arrêter après N secondes")
    wireless_options = argparse.ArgumentParser(add_help=False)
    wireless_options.add_argument("--sans-fil", action="store_true",
                                  help="Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil appairé")
    wireless_options.add_argument("--port-sans-fil", type=int, default=5560, metavar="PORT",
                                  help="port TCP du sans-fil (5560)")
    wireless_options.add_argument("--bluetooth", action="store_true",
                                  help="avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless "
                                       "et BlueZ, docs/sans-fil.md §3)")
    wireless_options.add_argument("--relier", metavar="MODULE",
                                  help="avec --sans-fil : relier cette calculatrice à celle d'un autre module "
                                       "(nom NUM-xxxx trouvé en mDNS, ou HÔTE[:PORT]) : Discussion, fichiers "
                                       "(/envoyer NOM.py) et Pong à deux (docs/sans-fil.md §8)")
    wireless_options.add_argument("--code", metavar="NNNN",
                                  help="avec --relier : code à 4 chiffres affiché sur l'autre calculatrice "
                                       "(premier appairage ; sinon demandé)")
    wireless_options.add_argument("--par-bluetooth", action="store_true",
                                  help="avec --relier NUM-xxxx : se relier en Bluetooth (BLE, bleak) au lieu du Wi-Fi")
    wireless_options.add_argument("--nom-module", metavar="NUM-XXXX",
                                  help="avec --sans-fil : nom de ce module (Pi virtuel sur le Mac ; "
                                       "par défaut celui de la machine)")
    peer_options = argparse.ArgumentParser(add_help=False)
    peer_options.add_argument("--pi", metavar="HÔTE[:PORT]",
                              help="--link wifi : adresse du Pi (par défaut : trouvé en mDNS)")
    sub = parser.add_subparsers(dest="command", required=True)
    tcp = sub.add_parser("tcp", parents=[common, wireless_options], help="avec le simulateur, en TCP")
    tcp.add_argument("--host", default=DEFAULT_HOST)
    tcp.add_argument("--port", type=int, default=DEFAULT_PORT)
    LINK_HELP = ("usb (vraie calculatrice : endpoints bulk s'ils existent, sinon endpoint 0 ; "
                 "par défaut), ep0 ou bulk (USB, transport forcé), tcp (simulateur), "
                 "wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en Bluetooth : pisim pair), "
                 "sans-fil (Wi-Fi si le Pi y est joignable, sinon Bluetooth ; reconnexion automatique)")
    usb = sub.add_parser("usb", parents=[common, wireless_options, peer_options],
                         help="ouvrir la console de discussion et de fichiers avec la calculatrice",
                         description="Ouvre la console de discussion et de fichiers en USB par défaut. "
                                     "Ajoute --link wifi pour passer par un Pi déjà appairé.")
    usb.add_argument("--link", choices=["usb", "ep0", "bulk", "wifi", "ble", "sans-fil"], default="usb", help=LINK_HELP)
    engine_options = argparse.ArgumentParser(add_help=False)
    engine_options.add_argument("--natif", choices=("auto", "oui", "non"), default=None,
                                help="module natif des tuiles (C, compilé au premier usage) : auto (s'il "
                                     "compile, sinon numpy ou Python ; par défaut), oui (obligatoire), non")
    engine_options.add_argument("--materiel", choices=("auto", "oui", "non"), default=None,
                                help="décodage H.264 matériel (h264_v4l2m2m, Raspberry Pi) : auto (s'il marche "
                                     "sur le fichier, sinon logiciel ; par défaut), oui (obligatoire), non")
    engine_options.add_argument("--profil", choices=("auto", "pc", "pi"), default="auto",
                                help="pi : réglages du Pi Zero 2 W (cache 32 Mo, 1 processus de conversion, "
                                     "décodeur matériel si présent) ; auto (par défaut) : pi sur une machine "
                                     "de moins de 1 Go de mémoire, sinon pc")
    measure = sub.add_parser("bench", parents=[engine_options, peer_options],
                             help="mesurer latence et débit de la liaison")
    measure.add_argument("--link", choices=["usb", "ep0", "bulk", "tcp", "wifi", "ble", "sans-fil"], default="usb", help=LINK_HELP)
    measure.add_argument("--pings", type=int, default=100, help="nombre de PING (100)")
    measure.add_argument("--duration", type=float, default=10.0,
                         help="durée de chaque mesure de débit, en s (10)")
    measure.add_argument("--file-size", type=int, default=32768,
                         help="taille du fichier de test, en octets (32768 ; 0 = pas de mesure)")
    measure.add_argument("--lots", action="store_true",
                         help="USB : débit Pi -> calculatrice avec des écritures de 4, 16 et 64 Ko")
    measure.add_argument("--host", default=DEFAULT_HOST)
    measure.add_argument("--port", type=int, default=DEFAULT_PORT)

    link_options = argparse.ArgumentParser(add_help=False, parents=[wireless_options, peer_options])
    link_options.add_argument("--link", choices=["usb", "ep0", "bulk", "tcp", "wifi", "ble", "sans-fil"], default="usb",
                              help=LINK_HELP)
    link_options.add_argument("--host", default=DEFAULT_HOST)
    link_options.add_argument("--port", type=int, default=DEFAULT_PORT)
    link_options.add_argument("--timeout", type=float, default=15.0,
                              help="attente de la calculatrice, en s (15)")
    listing = sub.add_parser("ls", parents=[link_options], help="lister les fichiers")
    listing.add_argument("operands", nargs="*", metavar="EXTENSION", help="py, par exemple")
    sending = sub.add_parser("send", parents=[link_options], help="envoyer un script")
    sending.add_argument("operands", nargs=1, metavar="FICHIER")
    sending.add_argument("--name", help="nom sur la calculatrice (par défaut, celui du fichier)")
    getting = sub.add_parser("get", parents=[link_options], help="récupérer un fichier")
    getting.add_argument("name", metavar="NOM")
    getting.add_argument("destination", nargs="?", metavar="DESTINATION",
                         help="fichier ou dossier (par défaut : NOM, dans le dossier courant)")
    getting.add_argument("--crlf", action="store_true",
                         help="fins de ligne Windows (CRLF) ; LF par défaut")
    removing = sub.add_parser("rm", parents=[link_options], help="supprimer un fichier")
    removing.add_argument("operands", nargs=1, metavar="NOM")
    game = sub.add_parser("pong", parents=[link_options], help="jouer à Pong contre la calculatrice")
    game.add_argument("--auto", action="store_true", help="la raquette suit la balle toute seule")
    game.add_argument("--duration", type=float, help="s'arrêter après N secondes")
    video_options = argparse.ArgumentParser(add_help=False)
    video_options.add_argument("--format", choices=list(video.FORMATS), default=None,
                               help="format des images (par défaut : celui écrit dans le nom du fichier, "
                                    "« -160x120-256c », « -320x240-16bits »…, sinon 160x120-palette)")
    video_options.add_argument("--delta", action=argparse.BooleanOptionalAction, default=None,
                               help="n'envoyer que les tuiles qui ont changé (par défaut : oui pour video et "
                                    "library, non pour stream ; --no-delta : toutes les tuiles)")
    video_options.add_argument("--fps", type=int, default=30, help="images par seconde au plus (30)")
    dither_options = argparse.ArgumentParser(add_help=False)
    dither_options.add_argument("--dither", choices=list(video.DITHERS), default=video.DEFAULT_DITHER,
                                help="formats palette, source en couleurs vraies : tramage vers la palette "
                                     "adaptative (bayer : léger et stable, par défaut ; fs : Floyd-Steinberg, "
                                     "plus fin mais le delta n'économise plus rien ; none). Un GIF garde ses index")
    playing = sub.add_parser("video", parents=[link_options, video_options, dither_options],
                             help="envoyer une vidéo, un GIF ou un dossier d'images (app Vidéo)")
    playing.add_argument("file", metavar="FICHIER")
    playing.add_argument("--loop", action="store_true", help="en boucle (sinon une fois)")
    playing.add_argument("--check", action="store_true",
                         help="vérifier seulement que le fichier est lisible ici (sans calculatrice)")
    playing.add_argument("--capture", metavar="IMAGE.png",
                         help="avec --check : source, avant (palette fixe) et après, côte à côte")
    playing.add_argument("--at", type=float, default=0.0, help="instant de la capture, en s (0)")
    tile_options = argparse.ArgumentParser(add_help=False)
    tile_options.add_argument("--tolerance", type=float, default=convert.DEFAULT_OPTIONS["tolerance"], metavar="N",
                              help="delta : une tuile changée n'est pas renvoyée si l'écart avec ce que montre la "
                                   "calculatrice reste sous N (moyenne 0-255 par bloc de 8 × 5 pixels ; "
                                   "par défaut 3, invisible ; 0 : au moindre changement)")
    tile_options.add_argument("--lz4", choices=("hc", "rapide"), default="hc",
                              help="compression des tuiles : hc (LZ4 HC, plus lent ici, blocs plus petits, "
                                   "même vitesse sur la calculatrice ; par défaut) ou rapide")
    books = sub.add_parser("library", parents=[link_options, video_options, dither_options, tile_options,
                                               engine_options],
                           help="bibliothèque de vidéos pour l'app Vidéo")
    books.add_argument("folders", nargs="*", metavar="DOSSIER",
                       help="dossiers servis (par défaut : tools/pi-sim/samples et tools/pi-sim/videos)")
    books.add_argument("--bench", action="store_true",
                       help="essayer chaque vidéo (et sa version YUV si elle est en 16 bits), puis un tableau")
    books.add_argument("--bench-seconds", type=float, default=10.0, help="durée par essai pour --bench (10)")
    books.add_argument("--bench-formats", metavar="FORMATS",
                       help="--bench : formats essayés, séparés par des virgules, ou « all » (les six) ; "
                            "par défaut celui du nom du fichier, plus le YUV pour une source 16 bits")
    books.add_argument("--cache-mo", type=int, default=None,
                       help="mémoire des vidéos converties, en Mo (par défaut 200, ou le quart de la "
                            "mémoire disponible si c'est moins)")
    books.add_argument("--workers", type=int, default=None, metavar="N",
                       help="processus de conversion des vidéos (par défaut : cœurs - 1, 3 au plus ; "
                            "0 : un seul fil)")
    books.add_argument("--lisser", choices=("auto", "oui", "non"), default="auto",
                       help="flou léger avant conversion, pour les sources tramées (GIF bayer) que ni LZ4 "
                            "ni le delta ne compriment : auto (si la trame est détectée, par défaut), oui, non")
    books.add_argument("--precalc", action="store_true",
                       help="convertir d'avance, en arrière-plan, chaque vidéo avec les réglages par défaut de "
                            "l'app Vidéo (160x120 16 bits, 15 images/s), sur le disque (DOSSIER/.precalc) : "
                            "lecture immédiate, sans conversion ; en pause pendant une lecture")
    books.add_argument("--limiter-cpu", type=float, default=1.0, metavar="N",
                       help="conversion N fois plus lente, pour simuler un Pi Zero 2 W sur un PC (6 à 10)")
    profiling = sub.add_parser("profile", parents=[engine_options], help="où part le temps de conversion d'une vidéo, avant/après, "
                                               "et ce qui est jouable ici")
    profiling.add_argument("file", metavar="VIDÉO")
    profiling.add_argument("--formats", default="160x120-16bits,320x240-16bits,320x240-yuv420,160x120-palette",
                           help="formats mesurés, séparés par des virgules, ou « all »")
    profiling.add_argument("--fps", type=int, default=15, help="images par seconde visées (15)")
    profiling.add_argument("--seconds", type=float, default=10.0, help="durée convertie par mesure (10)")
    profiling.add_argument("--workers", type=int, default=None, metavar="N",
                           help="processus de conversion (par défaut : cœurs - 1, 3 au plus)")
    preparing = sub.add_parser("prepare", parents=[dither_options, tile_options, engine_options], help="convertir une vidéo en .numv (tuiles prêtes, sans décodeur)")
    preparing.add_argument("file", metavar="VIDÉO")
    preparing.add_argument("-o", "--output", metavar="FICHIER.numv",
                           help="fichier produit (par défaut : VIDÉO avec l'extension .numv)")
    preparing.add_argument("--format", choices=list(video.FORMATS), default=None,
                           help="format (par défaut : celui écrit dans le nom, sinon 160x120-palette)")
    preparing.add_argument("--fps", type=int, default=15, help="images par seconde (15)")
    preparing.add_argument("--name", help="nom montré dans la liste Vidéo (par défaut : celui du fichier)")
    preparing.add_argument("--miniature", metavar="INSTANT_OU_IMAGE",
                           help="miniature de la liste : un instant en secondes ou un fichier image "
                                "(par défaut : l'image la plus contrastée et détaillée parmi plusieurs instants)")
    preparing.add_argument("--sans-son", action="store_true",
                           help="ne pas garder la piste audio (sinon rangée dans le .numv, sans réencodage)")
    streaming = sub.add_parser("stream", parents=[link_options, video_options, engine_options],
                               help="mire animée générée (app Vidéo)")
    streaming.add_argument("--duration", type=float, help="s'arrêter après N secondes")
    streaming.add_argument("--bench", action="store_true", help="chaque format pendant 10 s, puis un tableau")
    streaming.add_argument("--bench-seconds", type=float, default=10.0, help="durée par format pour --bench (10)")
    pairing = sub.add_parser("pair", parents=[common, peer_options],
                             help="Mac : trouver le Pi (mDNS), s'appairer avec le code affiché sur la "
                                  "calculatrice, puis discuter et échanger des fichiers à travers lui")
    pairing.add_argument("--nouveau", action="store_true", help="appairer de nouveau (code demandé)")
    pairing.add_argument("--code", metavar="NNNN", help="code d'appairage (sinon demandé)")
    pairing.add_argument("--bluetooth", action="store_true", help="en Bluetooth (BLE, bleak) plutôt qu'en Wi-Fi")
    scanning = sub.add_parser("scan", help="Mac : ce qui est visible (Pi en Wi-Fi par mDNS, ou appareils "
                                           "Bluetooth et leurs UUID annoncés avec --bluetooth)")
    scanning.add_argument("--bluetooth", action="store_true", help="appareils Bluetooth vus par le Mac")
    scanning.add_argument("--tout", action="store_true", help="--bluetooth : tous les appareils, pas seulement NUM")
    scanning.add_argument("--secondes", type=float, default=5.0, help="durée de la recherche (5)")
    admin = sub.add_parser("sans-fil", help="pairs sans fil appairés : liste, oublier NOM, nettoyer (doublons, pairs disparus)")
    admin.add_argument("action", choices=["liste", "oublier", "nettoyer"])
    admin.add_argument("--jours", type=float, default=14.0,
                       help="nettoyer : oublie aussi les pairs pas vus depuis N jours (défaut 14) si un autre "
                            "a été vu depuis")
    admin.add_argument("nom", nargs="?", metavar="NOM", help="oublier : nom ou identifiant du pair")
    sound = sub.add_parser("audio", help="casque Bluetooth du Pi (son des vidéos) : recherche, appairer, "
                                         "connecter, deconnecter, oublier, etat, volume")
    sound.add_argument("action", choices=["recherche", "scan", "appairer", "connecter", "deconnecter", "oublier",
                                          "etat", "volume", "decalage", "mire"])
    sound.add_argument("valeur", nargs="?", metavar="ADRESSE_OU_VALEUR",
                       help="adresse du casque (AA:BB:…), volume en %%, décalage en ms (±300), "
                            "ou fichier de la mire (mire : videos/synchro-320x240-16bits.mp4)")
    sound.add_argument("--secondes", type=float, default=600.0,
                       help="mire : durée (600 s, pour mesurer l'écart au début et à la fin)")
    checking = sub.add_parser("selftest", parents=[engine_options],
                              help="vérifier l'installation sans calculatrice (modules, moteurs, décodage "
                                   "matériel, conversion de chaque format, mémoire, USB)")
    checking.add_argument("--seconds", type=float, default=10.0, help="durée de la vidéo de test (10)")
    checking.add_argument("--workers", type=int, default=None, metavar="N",
                          help="processus de conversion (par défaut : cœurs - 1, 3 au plus)")
    checking.add_argument("--rapide", action="store_true", help="sans la mesure de conversion")
    checking.add_argument("--complet", "--memoire", dest="memoire", action="store_true",
                          help="ajoute le pic de mémoire d'une conversion 1080p (plusieurs minutes sur le Pi ; "
                               "interrompu si la mémoire disponible passe sous 100 Mo)")
    checking.add_argument("--video", metavar="FICHIER",
                          help="mesurer la conversion sur cette vidéo au lieu d'une vidéo de test générée")
    testing = sub.add_parser("test", help="piloter l'app Banc de test de la calculatrice (num test liste|tout|…)")
    testing.add_argument("quoi", nargs="?", default="liste",
                         help="liste, tout, info, ping, bench, discussion, fichiers, notifications, volume, "
                              "ecran, pairs, video, strates, veillees, calibrage, lien")
    testing.add_argument("nom", nargs="?", help="video : nom de la vidéo dans la bibliothèque")
    testing.add_argument("--json", action="store_true", help="résultat en JSON")
    testing.add_argument("--canal", type=int, choices=range(4), help="bench : un seul canal (0 à 3)")
    testing.add_argument("--lien", default="usb", choices=("usb", "wifi", "ble"), help="bench : lien (usb)")
    testing.add_argument("--son", action="store_true", help="video : avec le son (casque du Pi)")
    testing.add_argument("--duree", type=int, default=None, help="video, jeux, tout : secondes (10 ou 15)")
    testing.add_argument("--vers", metavar="NUM-xxxx", help="discussion : autre module")
    testing.add_argument("--volume", type=int, default=40, help="volume : pourcentage envoyé (40)")
    testing.add_argument("--coupure", action="store_true",
                         help="lien : coupe la liaison avec l'autre module et mesure la reconnexion")
    testing.add_argument("--echos", type=int, default=None, help="lien : nombre d'échos de latence (30)")
    testing.add_argument("--ko", type=int, default=None, help="lien : Ko envoyés pour le débit (128, BLE 32)")
    testing.add_argument("--messages", type=int, default=None, help="lien : rafale de messages (100)")
    flashing = sub.add_parser("flash", help="mettre NUM à jour : écrire une image dans le slot A de la calculatrice "
                                            "(dfu-util, adresse fixe 0x90000000), relire, redémarrer, vérifier")
    flashing.add_argument("image", nargs="?", help="image du slot A (epsilon.A.bin) ; un nom seul est cherché "
                                                   "dans ~/NUM-firmware")
    flashing.add_argument("--oui", action="store_true", help="ne pas demander de confirmation")
    flashing.add_argument("--liste", action="store_true", help="lister les images de ~/NUM-firmware")
    flashing.add_argument("--etat", action="store_true",
                          help="calculatrice en mode mise à jour : slots, mode examen, octets d'option, empreinte "
                               "du bootloader (lecture seule)")
    flashing.add_argument("--sauver-bootloader", action="store_true",
                          help="avec --etat : copie du bootloader (64 Ko) dans ~/NUM-firmware/sauvegardes")
    flashing.add_argument("--noter", metavar="IMAGE",
                          help="statut et note d'une image (fichier IMAGE.json à côté) : avec --statut et --note")
    flashing.add_argument("--statut", help="stable, test, bug ou obsolète (avec --noter)")
    flashing.add_argument("--note", help="courte description, 60 caractères au plus (avec --noter)")
    flashing.add_argument("--note-base64", help=argparse.SUPPRESS)   # deploy-pi : note sans guillemets à protéger
    flashing.add_argument("--nettoyer", action="store_true",
                          help="supprimer les vieilles images : garde l'installée, les stables et les 5 plus "
                               "récentes (demande confirmation, sauf --oui)")
    flashing.add_argument("--depuis-labo", action="store_true", help=argparse.SUPPRESS)
    return parser


def run_audio(args) -> int:
    """pisim audio … (num audio sur le Pi) : le casque du son des vidéos."""
    from . import audio
    if args.action == "mire":
        target = Path(args.valeur or Path(__file__).resolve().parent.parent / "videos" / "synchro-320x240-16bits.mp4")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(audio.sync_test_command(target, seconds=args.secondes), check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            _log(f"mire : ffmpeg a échoué ({error})")
            return 1
        print(f"mire écrite : {target} ({args.secondes:.0f} s, éclair + bip chaque seconde)")
        return 0
    backend = audio.default_audio(log=_log)
    if backend is None:
        _log("audio : pas de Bluetooth (bluetoothctl absent)")
        return 1
    backend.start()
    action, value = args.action, args.valeur
    try:
        if action in ("recherche", "scan"):
            _log(f"recherche des casques ({audio.SCAN_S:.0f} s ; mettez le casque en mode appairage)…")
            devices = backend.scan()
            for d in devices:
                state = "connecté" if d["connecte"] else "appairé" if d["appaire"] else "nouveau"
                signal = "" if d["signal"] == 255 else f"  signal {d['signal']} %"
                print(f"  {d['adresse']}  {d['nom']:28} {state}{signal}")
            if not devices:
                print("  aucun casque vu : mettez-le en mode appairage (boîtier ouvert, bouton tenu)")
            return 0
        if action in ("appairer", "connecter", "oublier") and not audio.valid_address(value or ""):
            # Un nom suffit s'il est unique parmi les casques vus ou connus
            matches = [a for a, e in backend.store.headsets.items() if (value or "").lower() in e["nom"].lower()]
            if action == "appairer" or not matches:
                matches += [d["adresse"] for d in backend.scan() if (value or "").lower() in d["nom"].lower()]
            matches = sorted(set(matches))
            if len(matches) != 1:
                _log(f"pisim audio {action} ADRESSE (ou un nom unique) ; {len(matches)} casque(s) trouvé(s)")
                return 2
            value = matches[0]
        if action == "appairer":
            done = backend.pair(value)
            print(f"casque {done['nom']} appairé et connecté")
        elif action == "connecter":
            done = backend.connect(value)
            print(f"casque {done['nom']} connecté")
        elif action == "deconnecter":
            backend.disconnect(value)
            print("casque déconnecté")
        elif action == "oublier":
            backend.forget(value)
            print("casque oublié")
        elif action == "volume":
            if value is not None:
                backend.set_volume(int(value))
            print(f"volume : {backend.store.volume_for()} % (gardé pour ce casque)")
        elif action == "decalage":
            current = backend.connected()
            if value is not None:
                backend.store.set_for(current[0] if current else None, "decalage", audio.clamp_offset(int(value)))
            print(f"réglage du son : {backend.store.offset_for(current[0] if current else None)} ms autour du "
                  f"calcul automatique (±{audio.OFFSET_MAX_MS} ms, positif : son plus tôt ; gardé pour ce casque)")
        else:
            state = backend.status()
            if state["connecte"]:
                delay = state.get("retard_ms")
                print(f"casque : {state['nom']} ({state['adresse']}), connecté ; retard annoncé "
                      f"{'?' if delay is None else f'{delay:.0f}'} ms")
            else:
                print("casque : aucun connecté" + (f" (dernier : {state['dernier']})" if state.get("dernier") else ""))
            print(f"volume {state['volume']} %, décalage {state['decalage']} ms, {state['connus']} casque(s) connu(s)")
        return 0
    except audio.AudioError as error:
        _log(f"audio : {error}")
        return 1
    except ValueError:
        _log("valeur attendue : un nombre")
        return 2


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    meter.warn = _log                   # une mesure impossible : un avertissement, une fois
    _thread_dump_on_signal()
    try:
        return _dispatch(args)
    except KeyboardInterrupt:
        _log("interrompu (Ctrl+C)")
        return 130


def _thread_dump_on_signal() -> None:
    """kill -USR1 <pid> (ou « num fils ») : la pile de chaque fil dans le
    journal, pour voir ce qui bloque (une sortie son figée, un appel qui ne
    rend pas la main) sans arrêter num-link."""
    import faulthandler
    import signal
    if hasattr(signal, "SIGUSR1"):
        try:
            faulthandler.register(signal.SIGUSR1, all_threads=True)
        except (RuntimeError, ValueError, OSError):
            pass                        # pas le fil principal (tests)


def _apply_engine(args) -> None:
    """--natif et --profil : avant toute conversion (les processus de
    conversion héritent de PISIM_NATIF)."""
    from . import native
    args.workers_given = getattr(args, "workers", None) is not None
    profile = resolve_profile(getattr(args, "profil", None))
    if profile == "pi":
        apply_pi_profile(args)
        if getattr(args, "profil", None) == "auto":
            total = meter.total_memory()
            _log(f"profil pi automatique (machine de {total // meter.MB} Mo de mémoire)")
    if getattr(args, "natif", None):
        try:
            native.set_preference(args.natif)
        except native.NativeUnavailable as e:
            raise SystemExit(f"--natif oui : module natif indisponible ({e})")
    if getattr(args, "materiel", None):
        os.environ["PISIM_MATERIEL"] = args.materiel
        if args.materiel == "oui" and not hardware_available():
            raise SystemExit("--materiel oui : décodeur h264_v4l2m2m absent de ce ffmpeg (PyAV)")
    if hasattr(args, "natif") and getattr(args, "command", None) != "library":
        _log(native.describe())         # library : après l'ouverture de l'USB (charge le module natif)


def hardware_available() -> bool:
    """ffmpeg (PyAV) propose un décodeur matériel (fastconv.HARDWARE_DECODERS)."""
    av = video.decoders().av
    if av is None:
        return False
    from . import fastconv
    for name in fastconv.HARDWARE_DECODERS.values():
        try:
            av.codec.Codec(name, "r")
            return True
        except Exception:
            pass
    return False


def resolve_profile(choice) -> str:
    """pc ou pi. auto (ou rien) : PISIM_PROFIL s'il est donné, sinon pi sur
    une machine de moins de 1 Go (le Pi Zero 2 W), sans option à passer
    (le service num-link aussi)."""
    if choice in ("pc", "pi"):
        return choice
    if os.environ.get("PISIM_PROFIL") in ("pc", "pi"):
        return os.environ["PISIM_PROFIL"]
    return "pi" if meter.low_memory_machine() else "pc"


def apply_pi_profile(args) -> None:
    """Profil pi : pi-sim sous 150 Mo en tout sur le Pi Zero 2 W (512 Mo,
    4 cœurs A53), processus de conversion compris, même avec une vidéo
    1080p : cache réduit, un seul processus de conversion, le processus
    principal ne décode rien."""
    os.environ["PISIM_PROFIL"] = "pi"
    if getattr(args, "cache_mo", None) is None and hasattr(args, "cache_mo"):
        args.cache_mo = PI_CACHE_MB
    if getattr(args, "workers", None) is None and hasattr(args, "workers"):
        args.workers = pi_workers()


# Pic mesuré (vidéo 1080p décodée par logiciel, 320x240 16 bits) : principal
# ~30 Mo + 1,3 × le cache (objets Python des tuiles), processus de
# conversion ~60 Mo : 32 Mo de cache tiennent sous 150 Mo
PI_CACHE_MB = 32
PI_WORKERS = 1                          # + le processus principal : 2 processus


def pi_workers() -> int:
    """Profil pi : le mode mesuré par pisim selftest sur ce Pi (calibration,
    P8 : 0 = conversion directe), sinon PI_WORKERS."""
    calibrated = fastconv.load_calibration()
    return calibrated["workers"] if calibrated is not None else PI_WORKERS


def _dispatch(args) -> int:
    _apply_engine(args)
    if args.command == "library":
        return run_library(args)
    if args.command == "profile":
        from . import fastconv
        formats = list(video.FORMATS) if args.formats == "all" else [f.strip() for f in args.formats.split(",")]
        unknown = [f for f in formats if f not in video.FORMATS]
        if unknown:
            _log(f"formats inconnus : {', '.join(unknown)} ({', '.join(video.FORMATS)})")
            return 2
        return fastconv.profile(args.file, formats, args.fps, args.seconds, args.workers, _log)
    if args.command == "prepare":
        return run_prepare(args)
    if args.command == "test":
        from . import banc
        options = {"canal": args.canal, "lien": args.lien, "son": args.son, "vers": args.vers,
                   "nom": args.nom, "volume": args.volume, "echos": args.echos, "ko": args.ko, "messages": args.messages,
                   "coupure": "oui" if args.coupure else None}
        if args.duree is not None:
            options["duree"] = args.duree
        return banc.command(args.quoi, {k: v for k, v in options.items() if v is not None}, args.json)
    if args.command == "flash":
        from . import flash
        if args.liste:
            return flash.show_images(print)
        if args.nettoyer:
            return flash.clean_images(print, assume_yes=args.oui)
        if args.noter:
            note = args.note
            if args.note_base64 is not None:
                import base64
                try:
                    note = base64.b64decode(args.note_base64, validate=True).decode("utf-8")
                except (ValueError, UnicodeDecodeError):
                    _log("--note-base64 : texte illisible")
                    return 2
            if not args.statut:
                _log("--noter IMAGE --statut stable|test|bug|obsolète [--note TEXTE]")
                return 2
            return flash.note_image(args.noter, args.statut, note, print)
        if args.statut or args.note is not None:
            _log("--statut et --note vont avec --noter IMAGE")
            return 2
        if args.etat or args.sauver_bootloader:
            return flash.show_state(print, save_bootloader=args.sauver_bootloader)
        if not args.image:
            _log("quelle image ? pisim flash IMAGE (pisim flash --liste pour celles de ~/NUM-firmware)")
            return 2
        image = args.image
        if not os.path.exists(image) and os.sep not in image and (flash.firmware_dir() / image).exists():
            image = str(flash.firmware_dir() / image)
        return flash.flash_image(image, print, assume_yes=args.oui, from_labo=args.depuis_labo)
    if args.command == "selftest":
        from . import selftest
        return selftest.run(_log, workers=args.workers, seconds=args.seconds, quick=args.rapide, source=args.video,
                            imposed=args.workers_given, memory=args.memoire)
    if args.command in ("video", "stream"):
        return run_video(args)
    if args.command == "pong":
        return run_pong(args)
    if args.command == "bench":
        return run_bench(args)
    if args.command == "pair":
        return run_pair(args)
    if args.command == "sans-fil":
        return run_wireless_admin(args)
    if args.command == "scan":
        return run_scan(args)
    if args.command == "audio":
        return run_audio(args)
    if args.command in ("ls", "send", "get", "rm"):
        if args.command == "send" and args.name:
            args.operands = args.operands + [args.name]
        if args.command == "get":
            args.operands = [args.name, args.destination] + (["--crlf"] if args.crlf else [])
        return run_files(args)
    if args.command == "tcp":
        args.link = "tcp"
    return run(args)


if __name__ == "__main__":
    sys.exit(main())

"""Banc de test : « num test » pilote l'app Banc de test de la calculatrice
(Labo > Outils, apps/testbench) à travers le service num-link.

Quand la calculatrice ouvre une session « NUM Banc », library.Server la
confie à serve() : la boucle de service continue (MODULE, notifications) et
une socket locale (/run/num-link/banc.sock) attend les demandes de la
commande « pisim test » (num test). Chaque test envoie des ORDRES (port 24,
canal 2) et réutilise le code de pi-sim : bench (§8.5), FileClient,
Server.play (vidéo), catalogue des jeux. Rien ne flashe, rien ne touche aux
réglages ni aux fichiers de l'utilisateur (la calculatrice n'accepte que
banc_*.py et numbench.py).
"""
import json
import os
import select
import socket
import struct
import tempfile
import time
from collections import deque
from pathlib import Path

HELLO_NAME = "NUM Banc"
PORT = 24
ORDER, RESULT, PRESENT = 0x01, 0x81, 0x82
OP_INFO, OP_PING, OP_SCREEN, OP_CHAT_SEND, OP_CHAT_RECEIVED = 1, 2, 3, 4, 5
OP_SEND_SCRIPT, OP_NOTICES, OP_TILES, OP_TILES_REPORT, OP_VOLUME = 6, 7, 8, 9, 10
TILES_OFF, TILES_VIDEO, TILES_GAMES = 0, 1, 2
STATUS = {0: "ok", 1: "échec", 2: "inconnu", 3: "refusé"}
PRESENT_TIMEOUT_S = 3.0
NOT_OPEN = "Ouvre Banc de test sur la calculatrice (Labo > Outils > Banc de test)."

TESTS = {
    "info": "batterie, mémoire libre, version, module",
    "ping": "latence du canal 2 (ordres) : moyenne, max, pertes",
    "bench": "canaux 0 à 3 en USB (--canal N, --lien usb)",
    "discussion": "message Pi -> calculatrice puis calculatrice -> Pi",
    "fichiers": "envoi, relecture et effacement d'un banc_test.py",
    "notifications": "NOTIFY reçue et gardée par la calculatrice",
    "volume": "VOLUME de la calculatrice reçu par le Pi",
    "ecran": "capture d'écran (PNG dans ~/NUM-tests)",
    "pairs": "appairages du module (jamais lui-même)",
    "video": "lecture d'une vidéo, i/s mesurées des deux côtés (NOM, --son, --duree)",
    "strates": "Jeux du Pi : Strates, i/s reçues (--duree)",
    "veillees": "Jeux du Pi : Veillées, i/s reçues (--duree)",
    "calibrage": "calibrage du son joué par num-link (casque connecté)",
    "lien": "lien avec l'autre module : latence, pertes, débit (--coupure oui : reconnexion)",
    "tout": "toute la campagne, rapport daté dans ~/NUM-tests",
}


def is_bench_session(session) -> bool:
    remote = getattr(session, "remote_hello", None)
    return remote is not None and remote.name == HELLO_NAME


def socket_path() -> str:
    forced = os.environ.get("PISIM_BANC_SOCKET")
    if forced:
        return forced
    run = Path("/run/num-link")
    if run.is_dir() and os.access(run, os.W_OK):
        return str(run / "banc.sock")
    return os.path.join(tempfile.gettempdir(), f"num-banc-{os.getuid() if hasattr(os, 'getuid') else 0}.sock")


def parse_result(text: bytes) -> dict:
    values = {}
    for piece in text.decode("utf-8", "replace").split(";"):
        if "=" in piece:
            key, value = piece.split("=", 1)
            values[key] = int(value) if value.lstrip("-").isdigit() else value
    return values


class BenchError(Exception):
    pass


class Driver:
    """Ordres à la calculatrice ; les autres messages du canal 2 restent
    disponibles pour les tests (Discussion, VOLUME…)."""

    def __init__(self, server):
        self.server = server
        self.session, self.link, self.log = server.session, server.link, server.log
        self.next_id = 1
        self.present_at = 0.0
        self.counters = (0, 0)
        self.results = {}
        self.others = deque(maxlen=64)

    def pump(self):
        self.server._service()
        self.server._flush_outbox()
        while (message := self.session.receive_normal()) is not None:
            port, data = message
            if port == PORT and data and data[0] == PRESENT and len(data) >= 5:
                self.present_at = time.monotonic()
                self.counters = struct.unpack_from("<HH", data, 1)
            elif port == PORT and data and data[0] == RESULT and len(data) >= 4:
                ident = data[1] | data[2] << 8
                self.results[ident] = (data[3], bytes(data[4:]))
            else:
                self.others.append((port, bytes(data)))

    def present(self) -> bool:
        return self.session.connected and time.monotonic() - self.present_at < PRESENT_TIMEOUT_S

    def order(self, op: int, args: bytes = b"", timeout: float = 5.0, raw: bool = False,
              resend: float = 0.0):
        """resend > 0 (ordres sans effet, lus seulement) : renvoyé avec le même
        numéro après resend secondes sans réponse."""
        ident = self.next_id
        self.next_id = self.next_id % 65535 + 1
        payload = bytes((ORDER, ident & 0xFF, ident >> 8, op)) + args
        start = time.monotonic()
        end = start + timeout

        def send():
            while not self.session.send_normal(PORT, payload):
                if time.monotonic() > end or not self.session.connected:
                    raise BenchError("ordre non envoyé (liaison)")
                self.pump()
                time.sleep(0.001)
            return time.monotonic()

        sent_at = send()
        while ident not in self.results:
            now = time.monotonic()
            if now > end:
                present = now - self.present_at
                raise BenchError(f"pas de réponse à l'ordre {op} en {timeout:g} s "
                                 f"(dernier PRÉSENT il y a {present:.1f} s)")
            if resend and now - sent_at > resend:
                sent_at = send()
            if not self.session.connected:
                raise BenchError("calculatrice déconnectée")
            self.pump()
            time.sleep(0.0005)
        status, text = self.results.pop(ident)
        if raw:
            return status, text
        values = parse_result(text)
        values["etat"] = STATUS.get(status, str(status))
        return values

    def take_other(self, port: int, accept=lambda data: True, timeout: float = 3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.pump()
            for item in list(self.others):
                if item[0] == port and accept(item[1]):
                    self.others.remove(item)
                    return item[1]
            time.sleep(0.002)
        return None


class _TimedSession:
    """La session, « déconnectée » pour le jeu après la durée du test."""

    def __init__(self, session, deadline):
        self._session, self._deadline = session, deadline

    @property
    def connected(self):
        return self._session.connected and time.monotonic() < self._deadline

    def __getattr__(self, name):
        return getattr(self._session, name)


# ---------- Tests ----------

def t_info(d, args):
    values = d.order(OP_INFO)
    return values["etat"] == "ok", values


def t_ping(d, args):
    count = int(args.get("n", 50))
    times, lost = [], 0
    for i in range(count):
        start = time.perf_counter()
        try:
            status, text = d.order(OP_PING, struct.pack("<I", i), timeout=2.0, raw=True)
            if text[:4] == struct.pack("<I", i):
                times.append((time.perf_counter() - start) * 1000)
            else:
                lost += 1
        except BenchError:
            lost += 1
    result = {"essais": count, "perdus": lost}
    if times:
        result.update(moyenne_ms=round(sum(times) / len(times), 2), max_ms=round(max(times), 2),
                      min_ms=round(min(times), 2))
    return lost == 0 and bool(times), result


def t_bench(d, args):
    from . import bench as benchmod
    lien = args.get("lien", "usb")
    if lien not in ("usb", "tcp"):
        return None, {"raison": f"le lien {lien} se mesure depuis le Mac ou le PC appairé : "
                                f"pisim bench --link {lien} (Discussion ouverte)"}
    canal = args.get("canal")
    canaux = [int(canal)] if canal is not None else [0, 1, 2, 3]
    b = benchmod.Bench(d.link, d.session, log=lambda *_: None)
    b._pump_hook = None
    b.connect(10.0)
    result, ok = {}, True
    for c in canaux:
        if c == 0:
            lat = b.latency(50)
            result["canal0"] = {k: round(v, 2) if isinstance(v, float) else v for k, v in lat.items()}
            ok &= lat["lost"] == 0
        elif c == 1:
            files = b.files(32768)
            result["canal1"] = {"octets": files["size"], "envoi_ko_s": round(files["size"] / files["up"] / 1024, 1),
                                "lecture_ko_s": round(files["size"] / files["down"] / 1024, 1)}
        elif c == 2:
            good, ping = t_ping(d, {"n": 30})
            result["canal2"] = ping
            ok &= good
        elif c == 3:
            duration = float(args.get("duree", 3))
            up, down = b.upload(duration), b.download(duration)
            result["canal3"] = {
                "pi_vers_calc": {k: up.get(k) for k in ("bytes", "frames", "sent_frames", "lost")}
                                | {"secondes": round(up["seconds"], 2)},
                "calc_vers_pi": {k: down.get(k) for k in ("bytes", "frames", "sent_frames")}
                                | {"secondes": round(down["seconds"], 2)},
            }
            ok &= not up.get("lost")
    return ok, result


def t_discussion(d, args):
    if args.get("vers"):
        return None, {"raison": "le pont vers un autre module se teste avec Discussion ouverte des deux côtés "
                                "(le Banc tient la session à la place de Discussion)"}
    before = d.order(OP_CHAT_RECEIVED).get("recus", 0)
    text = f"banc {int(time.time()) % 100000}"
    d.session.send_normal(1, text.encode())
    end = time.monotonic() + 3
    got = {}
    while time.monotonic() < end:
        got = d.order(OP_CHAT_RECEIVED)
        if got.get("recus", 0) > before:
            break
        time.sleep(0.05)
    down_ok = got.get("recus", 0) > before and got.get("dernier") == text
    back = f"retour {text}"
    sent = d.order(OP_CHAT_SEND, back.encode())
    up = d.take_other(1, lambda data: data == back.encode(), timeout=3)
    return down_ok and up is not None, {"pi_vers_calc": down_ok, "calc_vers_pi": up is not None,
                                        "envoye": sent.get("envoye")}


def t_fichiers(d, args):
    from .files import FileClient
    client = FileClient(d.session, d.pump)
    content = ("# banc de test NUM\n" + "x = %d\n" % int(time.time())) * 40
    data = content.encode()
    start = time.perf_counter()
    client.send("banc_test.py", data)
    up = time.perf_counter() - start
    start = time.perf_counter()
    back = client.get("banc_test.py")
    down = time.perf_counter() - start
    deleted = client.delete("banc_test.py")
    same = back == data
    return same and deleted, {"octets": len(data), "identique": same, "efface": deleted,
                              "envoi_ko_s": round(len(data) / up / 1024, 1),
                              "lecture_ko_s": round(len(data) / down / 1024, 1)}


def t_notifications(d, args):
    from .presence import notice_payload
    before = d.order(OP_NOTICES).get("serie", 0)
    text = f"Banc de test {int(time.time()) % 1000}"
    if not d.session.send_notice(notice_payload(1, text)):
        return False, {"raison": "NOTIFY non envoyée (calculatrice sans capacité NOTIFY ?)"}
    end = time.monotonic() + 3
    got = {}
    while time.monotonic() < end:
        got = d.order(OP_NOTICES)
        if got.get("serie", 0) > before:
            break
        time.sleep(0.05)
    return got.get("serie", 0) > before and got.get("texte") == text, got


def t_volume(d, args):
    volume = int(args.get("volume", 40))
    d.order(OP_VOLUME, bytes((volume,)))
    data = d.take_other(18, lambda m: m[:1] == b"\x27", timeout=2)
    got = data[1] if data and len(data) > 1 else None
    return got == volume, {"demande": volume, "recu_par_le_pi": got,
                           "note": "le son lui-même se vérifie à l'oreille pendant « num test video … --son »"}


def t_ecran(d, args):
    ident = d.next_id
    d.next_id = d.next_id % 65535 + 1
    d.session.send_normal(PORT, bytes((ORDER, ident & 0xFF, ident >> 8, OP_SCREEN)))
    pixels = bytearray(320 * 240 * 2)
    pieces = 0
    end = time.monotonic() + 30
    while ident not in d.results and time.monotonic() < end:
        d.pump()
        while (message := d.session.receive_reliable()) is not None:
            port, data = message
            if port == PORT and len(data) == 2 + 320:
                row, half = data[0], data[1]
                offset = (row * 320 + half * 160) * 2
                pixels[offset:offset + 320] = data[2:]
                pieces += 1
        time.sleep(0.001)
    # Les derniers morceaux (canal 1) peuvent arriver après le RÉSULTAT
    end = time.monotonic() + 3
    while pieces < 480 and time.monotonic() < end:
        d.pump()
        while (message := d.session.receive_reliable()) is not None:
            port, data = message
            if port == PORT and len(data) == 2 + 320:
                offset = (data[0] * 320 + data[1] * 160) * 2
                pixels[offset:offset + 320] = data[2:]
                pieces += 1
        time.sleep(0.001)
    if ident not in d.results:
        return False, {"raison": "capture incomplète", "morceaux": pieces}
    d.results.pop(ident)
    out = _report_dir() / time.strftime("ecran-%Y%m%d-%H%M%S.png")
    try:
        from PIL import Image
        Image.frombytes("RGB", (320, 240), bytes(_rgb(pixels))).save(out)
    except ImportError:
        out = out.with_suffix(".rgb565")
        out.write_bytes(bytes(pixels))
    return pieces == 480, {"fichier": str(out), "morceaux": pieces}


def _rgb(pixels):
    for i in range(0, len(pixels), 2):
        c = pixels[i] | pixels[i + 1] << 8
        yield ((c >> 11) & 31) * 255 // 31
        yield ((c >> 5) & 63) * 255 // 63
        yield (c & 31) * 255 // 31


def t_pairs(d, args):
    from . import wireless
    # Le vrai nom du module : open_store renomme la fiche « moi » à ce nom
    # (avec « NUM », le banc renommait le module sur le disque)
    store = wireless.open_store(wireless.PI_APP, wireless.pi_name())
    pairs = [entry.get("nom") for entry in store.data.get("pairs", {}).values()]
    selves = [n for n in pairs if n and store.is_self(name=n)]
    return not selves, {"module": store.name, "appairages": pairs, "vers_soi": selves}


def t_video(d, args):
    from .library import PlaySettings
    library = d.server.library
    items = library.scan()
    name = args.get("nom")
    if not name:
        numv = [i for i in items if str(i.name).endswith(".numv")] or items
        if not numv:
            return None, {"raison": "aucune vidéo dans la bibliothèque (~/videos)"}
        name = numv[0].name
    seconds = int(args.get("duree", 15))
    d.order(OP_TILES, struct.pack("<BH", TILES_VIDEO, seconds))
    settings = PlaySettings(sound=bool(args.get("son")))
    start = time.monotonic()
    d.server.play(name, settings)
    report = d.order(OP_TILES_REPORT, timeout=8.0, resend=1.5)
    d.order(OP_TILES, struct.pack("<BH", TILES_OFF, 0))
    ips = report.get("ips_x10", 0) / 10
    report.update(video=name, son_demande=bool(args.get("son")), ips=ips,
                  duree_s=round(time.monotonic() - start, 1))
    return report.get("images", 0) > 0, report


def _game(d, args, folder):
    from . import games
    root = games.games_dir()
    path = root / "games" / folder / "game.py" if root else None
    if path is None or not path.is_file():
        return None, {"raison": f"jeu {folder} absent de ~/NUM-jeux"}
    catalogue = games._load_catalogue(root)
    seconds = int(args.get("duree", 10))
    d.order(OP_TILES, struct.pack("<BH", TILES_GAMES, seconds + 2))
    session = _TimedSession(d.session, time.monotonic() + seconds)
    d.link.always_active = True
    try:
        catalogue._play(path, d.link, session, games.GameHost(d.server))
    finally:
        d.link.always_active = False
        try:
            from garde import KEEPER          # partie « gardée » par la fin du test : arrêtée
            kept = KEEPER.take(folder)
            if kept:
                party, worker = kept
                getattr(party, "finished", getattr(party, "end", None)).set()
                worker.join(5)
        except ImportError:
            pass
    report = d.order(OP_TILES_REPORT, timeout=8.0, resend=1.5)
    d.order(OP_TILES, struct.pack("<BH", TILES_OFF, 0))
    report["ips"] = report.get("ips_x10", 0) / 10
    return report.get("images", 0) > 0, report


def t_strates(d, args):
    return _game(d, args, "strates")


def t_veillees(d, args):
    return _game(d, args, "veillees")


def t_calibrage(d, args):
    """Le calibrage du son, joué par num-link lui-même (le processus qui
    sert la calculatrice) : la sortie Bluetooth s'ouvre-t-elle, en combien
    de temps, et les éclairs partent-ils ? Le réglage à l'œil reste à faire
    sur la calculatrice (Labo > Médias > Son > Calibrer)."""
    from . import audio
    backend = audio.shared()
    if backend is None:
        return None, {"raison": "pas de Bluetooth audio sur ce module"}
    try:
        current = backend.connected()
    except audio.AudioError as error:
        return False, {"erreur": str(error)}
    if current is None:
        return None, {"raison": "aucun casque connecté (Labo > Médias > Son > Casques connus)"}
    try:
        device = backend.playback_device(current[0])
    except audio.AudioError as error:
        return False, {"erreur": str(error)}
    seconds = float(args.get("secondes", 8))
    flashes, errors = [], []
    began = time.monotonic()
    calibration = audio.Calibration(lambda n: flashes.append((round(time.monotonic() - began, 2), n)),
                                    backend.delay_ms(current[0]), backend.store.offset_for(current[0]),
                                    simulated=getattr(backend, "simulated", False), log=d.log,
                                    gain=audio.software_gain(backend.store.volume_for(current[0])) * 0.6,
                                    on_error=errors.append, device=device)
    calibration.start()
    end = began + seconds
    while time.monotonic() < end and not errors:
        d.pump()
        time.sleep(0.01)
    calibration.stop()
    opened = calibration.sounding_after
    return bool(flashes) and not errors, {
        "casque": current[1], "eclairs": len(flashes), "premier_eclair_s": flashes[0][0] if flashes else None,
        "son_apres_s": None if opened is None else round(opened, 2), "erreur": errors[0] if errors else "",
        "note": "à l'oreille : bips 1 à 4 ; à l'œil : Labo > Médias > Son > Calibrer"}


def _peer_link(d):
    """La liaison chiffrée avec l'autre module : pair accueilli par ce Pi
    (RelayLink.peer) ou hôte rejoint par le pont (Bridge.remote_link.conn)."""
    relay = getattr(d.server, "link", None)
    peer = getattr(relay, "peer", None)
    if peer is not None and hasattr(peer, "send_echo") and not peer.closed:
        return peer, "accueilli"
    for service in getattr(relay, "services", []) or []:
        bridge = getattr(service, "bridge", None)
        conn = getattr(getattr(bridge, "remote_link", None), "conn", None)
        if conn is not None and hasattr(conn, "send_echo"):
            return conn, "rejoint"
    return None, None


def _wait_echoes(d, conn, seqs, timeout):
    """Attend les retours des n° seqs ; rend {n°: ms}."""
    wanted = set(seqs)
    end = time.monotonic() + timeout
    got = {}
    while time.monotonic() < end and len(got) < len(wanted):
        d.pump()
        for seq, ms in list(conn.rtts):
            if seq in wanted:
                got[seq] = ms
        time.sleep(0.005)
    return got


def _percentile(values, fraction):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))]


def t_lien(d, args):
    """Lien avec l'autre module (Wi-Fi ou BLE, celui qui sert) : latence
    (ÉCHO chiffré, 1 toutes les 100 ms), pertes, débit (ÉCHOS bourrés de
    1000 octets par la voie ordinaire, fenêtre de 8 en BLE, 32 en Wi-Fi,
    ce Pi -> l'autre) et, avec coupure=1, temps de reconnexion
    après une coupure volontaire. L'autre module doit avoir un pi-sim
    récent (Lot 1) : un plus ancien ignore les ÉCHOS."""
    conn, role = _peer_link(d)
    if conn is None:
        return None, {"raison": "aucun module relié (Labo > Connexions > Se connecter à un module)"}
    info = {"pair": conn.name, "transport": conn.transport, "role": role,
            "verifie": conn.verified(), "silence_s": round(time.monotonic() - conn._last_rx, 2)}
    # Latence et pertes
    count = int(args.get("echos", 30))
    seqs = []
    for _ in range(count):
        seqs.append(conn.send_echo())
        end = time.monotonic() + 0.1
        while time.monotonic() < end:
            d.pump()
            time.sleep(0.005)
    got = _wait_echoes(d, conn, seqs, 3.0 if conn.transport != "Bluetooth" else 6.0)
    if not got:
        info.update(echos_envoyes=count, echos_revenus=0,
                    note="aucun ÉCHO revenu : l'autre module a un pi-sim d'avant le Lot 1 (à mettre à jour), "
                         "ou la liaison ne passe plus")
        return (None if conn.verified() else False), info
    values = list(got.values())
    info.update(echos_envoyes=count, echos_revenus=len(got), pertes_pct=round(100 * (count - len(got)) / count, 1),
                rtt_moyen_ms=round(sum(values) / len(values), 1), rtt_median_ms=round(_percentile(values, 0.5), 1),
                rtt_p95_ms=round(_percentile(values, 0.95), 1), rtt_max_ms=round(max(values), 1))
    # Rafale de messages (100 ÉCHOS d'un coup, ~60 octets comme un message
    # de Discussion) : tous revenus, dans l'ordre ?
    burst_count = int(args.get("messages", 100))
    started = time.monotonic()
    burst_seqs = [conn.send_echo(pad=60) for _ in range(burst_count)]
    burst_back = _wait_echoes(d, conn, burst_seqs, 10.0)
    order = [seq for seq, _ in conn.rtts if seq in set(burst_seqs)]
    info.update(rafale_messages=burst_count, rafale_revenus=len(burst_back),
                rafale_dans_l_ordre=order == sorted(order),
                rafale_s=round(time.monotonic() - started, 2))
    # Débit ce Pi -> l'autre (ÉCHOS bourrés, petites réponses) : par la voie
    # ordinaire, comme un fichier, et au plus `fenetre` en route (sinon la
    # mesure remplissait la voie prioritaire et faisait attendre le pont ;
    # diagnostic du 16/12)
    ble_link = conn.transport == "Bluetooth"
    kilo = int(args.get("ko", 32 if ble_link else 128))
    pad = 1000
    window = int(args.get("fenetre", 8 if ble_link else 32))
    total = max(1, kilo * 1024 // (pad + 5))
    start = time.monotonic()
    end = start + 30.0
    burst, back, sent_at = [], {}, {}
    lost_after = 5.0                        # sans retour depuis 5 s : perdu, sa place se libère

    def in_flight(now):
        return sum(1 for seq in burst if seq not in back and now - sent_at[seq] < lost_after)
    while time.monotonic() < end and len(back) < total:
        now = time.monotonic()
        if len(burst) == total and in_flight(now) == 0:
            break                           # tout est revenu ou perdu
        while len(burst) < total and in_flight(now) < window:
            seq = conn.send_echo(pad=pad, bulk=True)
            burst.append(seq)
            sent_at[seq] = now
        d.pump()
        wanted = set(burst)
        for seq, ms in list(conn.rtts):
            if seq in wanted:
                back[seq] = ms
        time.sleep(0.002)
    elapsed = time.monotonic() - start
    if back:
        info.update(debit_ko_s=round(len(back) * (pad + 5) / 1024 / elapsed, 1), debit_envoye_ko=kilo,
                    debit_pertes_pct=round(100 * (total - len(back)) / total, 1), debit_fenetre=window)
    # Reconnexion après une coupure volontaire
    if str(args.get("coupure", "")).lower() in ("1", "oui", "true"):
        name = conn.name
        cut = time.monotonic()
        conn.close("num test lien : coupure volontaire")
        reconnected = None
        while time.monotonic() - cut < float(args.get("attente", 60)):
            d.pump()
            again, again_role = _peer_link(d)
            # La même liaison revenue (même rôle) : deux modules qui se sont
            # chacun reliés à l'autre ont deux liaisons, l'autre ne compte pas
            if again is not None and again is not conn and again_role == role and again.verified():
                reconnected = time.monotonic() - cut
                break
            time.sleep(0.05)
        info.update(coupure=True, reconnexion_s=None if reconnected is None else round(reconnected, 2))
        if reconnected is None:
            info["note"] = f"« {name} » pas revenu en {args.get('attente', 60)} s"
            return False, info
    ok = (info["pertes_pct"] <= 5 and info["rtt_p95_ms"] < (600 if conn.transport == "Bluetooth" else 200)
          and info["rafale_revenus"] == burst_count and info["rafale_dans_l_ordre"])
    return ok, info


RUNNERS = {"info": t_info, "ping": t_ping, "bench": t_bench, "discussion": t_discussion,
           "fichiers": t_fichiers, "notifications": t_notifications, "volume": t_volume,
           "ecran": t_ecran, "pairs": t_pairs, "video": t_video, "strates": t_strates,
           "veillees": t_veillees, "calibrage": t_calibrage, "lien": t_lien}
CAMPAIGN = ["info", "ping", "bench", "discussion", "fichiers", "notifications", "volume",
            "pairs", "video", "strates", "veillees", "ecran", "calibrage"]


def _report_dir() -> Path:
    path = Path(os.environ.get("PISIM_TESTS_DIR", Path.home() / "NUM-tests"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def run_one(d, name, args) -> dict:
    start = time.monotonic()
    try:
        ok, details = RUNNERS[name](d, args)
    except Exception as error:          # un test cassé ne fait pas tomber le service
        ok, details = False, {"erreur": f"{type(error).__name__}: {error}"}
    verdict = {True: "ok", False: "ECHEC", None: "non lancé"}[ok]
    d.log(f"num test {name} : {verdict} {json.dumps(details, ensure_ascii=False)}")
    return {"test": name, "resultat": verdict, "duree_s": round(time.monotonic() - start, 2), "details": details}


def run_campaign(d, args) -> dict:
    results = [run_one(d, name, {"duree": args.get("duree", 10)}) for name in CAMPAIGN]
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    report = {"date": stamp, "compteurs_calculatrice": d.counters, "tests": results,
              "bilan": {v: sum(r["resultat"] == v for r in results) for v in ("ok", "ECHEC", "non lancé")}}
    folder = _report_dir()
    (folder / f"rapport-{stamp}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    (folder / f"rapport-{stamp}.txt").write_text(format_report(report))
    report["fichiers"] = [str(folder / f"rapport-{stamp}.json"), str(folder / f"rapport-{stamp}.txt")]
    return report


def format_result(r: dict) -> str:
    details = ", ".join(f"{k}={v}" for k, v in r["details"].items())
    return f"{r['resultat']:>9}  {r['test']:<14} {r['duree_s']:>6.1f} s  {details}"


def format_report(report: dict) -> str:
    lines = [f"Banc de test NUM, {report['date']}"]
    lines += [format_result(r) for r in report["tests"]]
    b = report["bilan"]
    lines.append(f"bilan : {b['ok']} ok, {b['ECHEC']} échec(s), {b['non lancé']} non lancé(s)")
    return "\n".join(lines) + "\n"


# ---------- Service (dans num-link) ----------

def serve(server) -> bool:
    """La session « NUM Banc », jusqu'à la déconnexion ; répond à pisim test."""
    d = Driver(server)
    path = socket_path()
    try:
        os.unlink(path)
    except OSError:
        pass
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    os.chmod(path, 0o600)
    listener.listen(2)
    listener.setblocking(False)
    server.log(f"Banc de test : piloté par {path}")
    if server.precalc:
        server.precalc.pause()
    try:
        while server.session.connected:
            d.pump()
            ready, _, _ = select.select([listener], [], [], 0.01)
            if ready:
                client, _ = listener.accept()
                _answer(d, client)
    finally:
        listener.close()
        try:
            os.unlink(path)
        except OSError:
            pass
        if server.precalc:
            server.precalc.resume()
    server.log("Banc de test : fin du pilotage")
    return True


def _answer(d, client):
    with client:
        client.settimeout(5)
        data = b""
        while not data.endswith(b"\n"):
            chunk = client.recv(65536)
            if not chunk:
                return
            data += chunk
        request = json.loads(data)
        name, args = request.get("test"), request.get("args", {})
        end = time.monotonic() + PRESENT_TIMEOUT_S
        while not d.present() and d.session.connected and time.monotonic() < end:
            d.pump()                    # PRÉSENT en retard (après un bench chargé)
            time.sleep(0.01)
        if not d.present():
            answer = {"erreur": NOT_OPEN}
        elif name == "liste":
            answer = {"tests": TESTS}
        elif name == "tout":
            answer = run_campaign(d, args)
        elif name in RUNNERS:
            answer = run_one(d, name, args)
        else:
            answer = {"erreur": f"test inconnu : {name} (num test liste)"}
        client.settimeout(None)
        client.sendall(json.dumps(answer, ensure_ascii=False).encode() + b"\n")


# ---------- Commande (pisim test, num test) ----------

def command(name: str, args: dict, as_json: bool) -> int:
    path = socket_path()
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(path)
    except OSError:
        print(json.dumps({"erreur": NOT_OPEN}, ensure_ascii=False) if as_json else NOT_OPEN)
        return 2
    with sock:
        sock.sendall(json.dumps({"test": name, "args": args}).encode() + b"\n")
        data = b""
        while not data.endswith(b"\n"):
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
    answer = json.loads(data or b"{}")
    if as_json:
        print(json.dumps(answer, ensure_ascii=False, indent=1))
    elif "erreur" in answer:
        print(answer["erreur"])
    elif "tests" in answer and isinstance(answer["tests"], dict):
        for key, text in answer["tests"].items():
            print(f"  {key:<14} {text}")
    elif "tests" in answer:
        print(format_report(answer), end="")
        for f in answer.get("fichiers", []):
            print(f"rapport : {f}")
    else:
        print(format_result(answer))
    if "erreur" in answer:
        return 2
    if answer.get("resultat") == "ECHEC" or answer.get("bilan", {}).get("ECHEC"):
        return 1
    return 0

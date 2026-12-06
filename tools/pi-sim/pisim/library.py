"""Bibliothèque de vidéos pour l'app Vidéo (catalogue, §8.7).

`python -m pisim library [DOSSIER…]` sert les fichiers d'un ou plusieurs
dossiers (par défaut tools/pi-sim/samples et tools/pi-sim/videos) : la
calculatrice demande la LISTE à la connexion, puis LIRE avec un nom ; pi-sim
envoie la vidéo (video.Streamer), qui suit PAUSE, REPRENDRE, AVANCE et STOP,
puis attend la commande suivante. Les fichiers sont vérifiés avant de
chercher la calculatrice, puis à chaque LISTE (les ajouts sont vus).

Fichiers servis : .numv (préparés, aucun décodeur), GIF, PNG animés, WebP
(Pillow), vidéos (PyAV, sinon ffmpeg). Le format envoyé est celui du .numv,
sinon celui écrit dans le nom (« -160x120-256c », « -320x240-16bits »…),
sinon --format (160x120-palette par défaut).
"""

import os
import time
import unicodedata

from . import video
from .video import (ENTRY, ERROR, IMAGE_EXTENSIONS, LIST, LIST_END, PLAY, PORT_CATALOG, VIDEO_EXTENSIONS,
                    FORMATS, Streamer, VideoError)

PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_FOLDERS = [os.path.join(PACKAGE_ROOT, "samples"), os.path.join(PACKAGE_ROOT, "videos")]
MAX_NAME = 48                           # octets (NFKD), comme Video::k_maxNameLength
MAX_ENTRIES = 40                        # comme Video::k_maxEntries
EXTENSIONS = IMAGE_EXTENSIONS + VIDEO_EXTENSIONS + (".numv",)


def _fit_utf8(text: str, limit: int) -> bytes:
    data = unicodedata.normalize("NFKD", text).encode("utf-8")[:limit]
    while data:
        try:
            data.decode("utf-8")
            return data
        except UnicodeDecodeError:
            data = data[:-1]
    return data


class Item:
    def __init__(self, path, name, fmt, duration, images, decoder):
        self.path, self.name, self.fmt = path, name, fmt
        self.duration, self.images, self.decoder = duration, images, decoder


def entry_message(index: int, total: int, item: Item) -> bytes:
    name = _fit_utf8(item.name, MAX_NAME)
    duration = int((item.duration or 0) * 1000)
    return (bytes([ENTRY]) + index.to_bytes(2, "little") + total.to_bytes(2, "little")
            + duration.to_bytes(4, "little") + bytes([item.fmt.code])
            + item.fmt.width.to_bytes(2, "little") + item.fmt.height.to_bytes(2, "little")
            + (item.images or 0).to_bytes(4, "little") + bytes([len(name)]) + name)


def list_end_message(total: int) -> bytes:
    return bytes([LIST_END]) + total.to_bytes(2, "little")


def error_message(text: str) -> bytes:
    return bytes([ERROR]) + _fit_utf8(text, 120)


class Library:
    """Les fichiers des dossiers ; ce qu'on sait d'eux est gardé tant
    qu'ils ne changent pas (taille, date)."""

    def __init__(self, folders, fmt_name=None, log=print):
        self.folders = list(folders)
        self.fmt_name = fmt_name
        self.log = log
        self.dither = video.DEFAULT_DITHER
        self._cache = {}                # chemin -> ((taille, date), Item ou message d'erreur)
        self.items = []

    def _format_for(self, path):
        name = self.fmt_name or video.format_from_name(os.path.basename(path)) or video.DEFAULT_FORMAT
        return FORMATS[name]

    def _item(self, path):
        stat = os.stat(path)
        key = (stat.st_size, stat.st_mtime)
        cached = self._cache.get(path)
        if cached is not None and cached[0] == key:
            return cached[1]
        try:
            info = video.probe(path)
            if path.lower().endswith(".numv"):
                from . import numv
                fmt = numv.read_header(path).fmt
            else:
                fmt = self._format_for(path)
            result = Item(path, video.display_name(path), fmt, info.get("duration"), info.get("images") or 0,
                          info["decoder"])
        except (VideoError, OSError) as error:
            result = str(error)
            self.log(f"ignoré : {os.path.basename(path)} ({result})")
        self._cache[path] = (key, result)
        return result

    def scan(self):
        items, names = [], set()
        for folder in self.folders:
            if not os.path.isdir(folder):
                continue
            for entry in sorted(os.listdir(folder), key=str.lower):
                path = os.path.join(folder, entry)
                if entry.startswith(".") or not os.path.isfile(path) or not entry.lower().endswith(EXTENSIONS):
                    continue
                item = self._item(path)
                if isinstance(item, str):
                    continue
                # Noms uniques (LIRE désigne une vidéo par son nom)
                base, n = _fit_utf8(item.name, MAX_NAME - 4).decode("utf-8"), 2
                name = _fit_utf8(item.name, MAX_NAME).decode("utf-8")
                while name in names:
                    name = f"{base} ({n})"
                    n += 1
                item.name = name
                names.add(name)
                items.append(item)
        if len(items) > MAX_ENTRIES:
            self.log(f"{len(items)} vidéos : seules les {MAX_ENTRIES} premières sont proposées")
            items = items[:MAX_ENTRIES]
        self.items = items
        return items

    def find(self, name: str):
        for item in self.items:
            if item.name == name:
                return item
        return None


def describe_item(item: Item) -> str:
    duration = f"{item.duration:.1f} s" if item.duration else "durée inconnue"
    images = f", {item.images} images" if item.images else ""
    return f"{item.name} : {duration}{images}, {item.fmt.name}, {item.decoder}"


class Server:
    """Répond au catalogue pendant que la calculatrice est connectée."""

    def __init__(self, link, session, library: Library, log, delta=False, fps=30):
        self.link, self.session, self.library, self.log = link, session, library, log
        self.delta, self.fps = delta, fps

    def _service(self):
        # Sans lire les messages reçus : ils restent dans la file
        self.link.poll()
        self.session.tick()

    def _send(self, data: bytes, timeout=3.0) -> bool:
        end = time.monotonic() + timeout
        while not self.session.send_normal(PORT_CATALOG, data):
            if time.monotonic() > end or not self.session.connected:
                return False
            self._service()
            time.sleep(0.001)
        return True

    def send_list(self):
        items = self.library.scan()
        for index, item in enumerate(items):
            if not self._send(entry_message(index, len(items), item)):
                return
        self._send(list_end_message(len(items)))
        self.log(f"liste envoyée : {len(items)} vidéo{'s' if len(items) > 1 else ''}")

    def play(self, name: str) -> bool:
        """Lit une vidéo ; False si Ctrl+C l'a interrompue."""
        item = self.library.find(name)
        if item is None:
            self.library.scan()
            item = self.library.find(name)
        if item is None:
            self._send(error_message(f"Vidéo introuvable : {name}"))
            self.log(f"LIRE {name} : introuvable")
            return True
        try:
            tiles = video.open_tiles(item.path, None if item.path.lower().endswith(".numv") else item.fmt.name,
                                     self.delta, self.log, self.library.dither)
        except (VideoError, OSError) as error:
            self._send(error_message(f"Illisible : {error}"))
            self.log(f"LIRE {name} : illisible ({error})")
            return True
        self.log(f"lecture : {describe_item(item)}")
        streamer = Streamer(self.link, self.session, self.log, tiles.fmt, self.delta, self.fps)
        try:
            result = streamer.run(tiles, item.name)
        except VideoError as error:
            self.log(f"échec : {error}")
            return True
        finally:
            close = getattr(tiles, "close", None)
            if close is not None:
                close()
        video.print_result(result, self.log)
        return not result["interrupted"]

    def serve(self) -> bool:
        """Jusqu'à la déconnexion (True) ou Ctrl+C (False)."""
        while self.session.connected:
            self._service()
            while (message := self.session.receive_normal()) is not None:
                port, data = message
                if port != PORT_CATALOG or not data:
                    continue        # BILAN en retard, KEYFRAME hors lecture…
                if data[0] == LIST:
                    self.send_list()
                elif data[0] == PLAY:
                    name = data[1:].decode("utf-8", errors="replace")
                    if not self.play(name):
                        return False
                # PAUSE, REPRENDRE, AVANCE, STOP hors lecture : rien à faire
            time.sleep(0.002)
        return True


def run_library(link, session, log, library: Library, delta=False, fps=30) -> int:
    """Sert la bibliothèque, calculatrice après calculatrice, jusqu'à Ctrl+C."""
    server = Server(link, session, library, log, delta, fps)
    try:
        while True:
            video.wait_connected(link, session, log, timeout=None)
            if not server.serve():
                break
            log("calculatrice partie ; en attente (Ctrl+C pour finir)")
    except KeyboardInterrupt:
        pass
    log("bibliothèque arrêtée")
    return 0


def bench_variants(item: Item):
    """Formats essayés par library --bench : celui du fichier, plus le YUV
    de même taille pour une source en couleurs vraies (16 bits)."""
    names = [item.fmt.name]
    if not item.path.lower().endswith(".numv") and item.fmt.name.endswith("-16bits"):
        names.append(item.fmt.name.replace("-16bits", "-yuv420"))
    return names


def run_bench(link, session, log, library: Library, seconds=10.0, delta=True, fps=30) -> int:
    """Chaque vidéo de la bibliothèque (et sa version YUV) pendant `seconds`,
    en temps réel, puis un tableau : images/s, débit, images sautées, pertes,
    coût du décodage et de l'écran par image. L'app Vidéo doit être ouverte
    (la liste suffit : le DÉBUT lance chaque essai)."""
    items = library.scan()
    if not items:
        log("aucune vidéo à essayer")
        return 1
    video.wait_connected(link, session, log, timeout=None)
    rows = []
    try:
        for item in items:
            for fmt_name in bench_variants(item):
                if not session.connected:
                    break
                log(f"banc : {item.name} en {fmt_name}, {seconds:.0f} s")
                try:
                    tiles = video.open_tiles(item.path, None if item.path.lower().endswith(".numv") else fmt_name,
                                             delta, log, library.dither)
                except (VideoError, OSError) as error:
                    log(f"  illisible : {error}")
                    continue
                try:
                    result = Streamer(link, session, log, tiles.fmt, delta, fps).run(
                        tiles, item.name, duration=seconds, report=False)
                finally:
                    close = getattr(tiles, "close", None)
                    if close is not None:
                        close()
                result["source"] = item.name
                video.print_result(result, log)
                rows.append(result)
                if result["interrupted"]:
                    raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    video.print_bench_table(rows, link, log)
    return 0


def check_library(library: Library, log) -> int:
    """Avant la connexion : ce qui sera proposé, et avec quel décodeur."""
    log(f"décodeurs : {video.decoders().describe()}")
    folders = [f for f in library.folders if os.path.isdir(f)]
    if not folders:
        log("aucun dossier : " + ", ".join(library.folders))
        return 1
    log("dossiers : " + ", ".join(folders))
    items = library.scan()
    for item in items:
        log(f"  {describe_item(item)}")
    if not items:
        log("aucune vidéo lisible (la calculatrice affichera une liste vide)")
    return 0

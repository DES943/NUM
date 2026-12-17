"""Bibliothèque de vidéos pour l'app Vidéo (catalogue, §8.7).

`python -m pisim library [DOSSIER…]` sert les fichiers d'un ou plusieurs
dossiers (par défaut tools/pi-sim/samples et tools/pi-sim/videos) : la
calculatrice demande la LISTE à la connexion, puis LIRE avec un nom ; pi-sim
envoie la vidéo (video.Streamer), qui suit PAUSE, REPRENDRE, AVANCE et STOP,
puis attend la commande suivante. Les fichiers sont vérifiés avant de
chercher la calculatrice, puis à chaque LISTE (les ajouts sont vus).

Fichiers servis : .numv (préparés, aucun décodeur), GIF, PNG animés, WebP
(Pillow), vidéos (PyAV, sinon ffmpeg). Une seule source par film suffit :
LIRE porte les réglages de la calculatrice (taille, couleurs, images/s,
delta, tramage) et pi-sim convertit à la demande, en mémoire (convert.py,
cache --cache-mo). Un .numv part tel quel si la calculatrice demande son
format, sinon il est converti comme une vidéo (images recomposées à partir
de ses tuiles). Calculatrice
d'avant les réglages : format écrit dans le nom (« -160x120-256c »,
« -320x240-16bits »…), sinon --format (160x120-palette par défaut),
converti en direct comme avant.
"""

import json
import os
import queue
import threading
import time
import unicodedata
from collections import deque
from copy import copy

from . import convert, video
from .session import NORMAL_MAX_PAYLOAD
from .thumbnails import THUMB_REQUEST
from .video import (ENTRY, ERROR, IMAGE_EXTENSIONS, LIST, LIST_END, PLAY, PORT_CATALOG, VIDEO_EXTENSIONS,
                    FORMATS, Streamer, VideoError)

PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_FOLDERS = [os.path.join(PACKAGE_ROOT, "samples"), os.path.join(PACKAGE_ROOT, "videos")]
MAX_NAME = 48                           # octets (NFKD), comme Video::k_maxNameLength
MAX_ENTRIES = 40                        # comme Video::k_maxEntries
EXTENSIONS = IMAGE_EXTENSIONS + VIDEO_EXTENSIONS + (".numv",)
PROBE_CACHE_VERSION = 1


def probe_cache_path() -> str:
    """Sondages des vidéos gardés d'un lancement à l'autre (démarrage du
    Pi : plus aucune vidéo décodée avant de chercher la calculatrice)."""
    folder = os.environ.get("PISIM_CACHE_DIR") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), "pisim")
    return os.path.join(folder, "bibliotheque.json")


def _short_name(text: str, limit: int) -> str:
    """Nom d'au plus limit octets (NFKD) ; trop long : coupé à une espace
    (pas au milieu d'un mot ni d'un nombre), suivi de « ... »."""
    data = _fit_utf8(text, limit)
    full = unicodedata.normalize("NFKD", text).encode("utf-8")
    if len(data) == len(full):
        return data.decode("utf-8")
    head = _fit_utf8(text, limit - 3).decode("utf-8")
    cut = head.rfind(" ")
    if cut >= len(head) // 2:
        head = head[:cut]
    return head.rstrip(" ,-_") + "..."


def _unique_name(title: str, used: set, extension: str = "") -> str:
    """Réserve la place du format et du numéro dans le nom envoyé."""
    name = _short_name(title, MAX_NAME - len(extension)) + extension
    number = 2
    while name in used:
        suffix = f" ({number}){extension}"
        name = _short_name(title, MAX_NAME - len(suffix)) + suffix
        number += 1
    used.add(name)
    return name


def _fit_utf8(text: str, limit: int) -> bytes:
    data = unicodedata.normalize("NFKD", text).encode("utf-8")[:limit]
    while data:
        try:
            data.decode("utf-8")
            return data
        except UnicodeDecodeError:
            data = data[:-1]
    return data


# État d'une ENTRÉE (octet après le nom) : la calculatrice grise les autres
PLAYABLE, NO_DECODER, UNREADABLE = 0, 1, 2
ACCEPTS_SETTINGS = 0x01                 # FIN DE LISTE, drapeaux : réglages lus dans LIRE


ENTRY_FILE_EXTENSION = 0x02              # extension ASCII après les drapeaux
ENTRY_THUMB = 0x01                      # ENTRÉE, drapeaux après l'état : miniature disponible


class Item:
    def __init__(self, path, name, fmt, duration, images, decoder, status=PLAYABLE, reason=""):
        self.path, self.name, self.fmt = path, name, fmt
        self.catalogue_name = name
        self.duration, self.images, self.decoder = duration, images, decoder
        self.status, self.reason = status, reason
        self.thumb = False              # miniature disponible (thumbnails.Thumbnails.available)

    @property
    def playable(self) -> bool:
        return self.status == PLAYABLE


def entry_message(index: int, total: int, item: Item) -> bytes:
    name = _fit_utf8(item.catalogue_name, MAX_NAME)
    duration = int((item.duration or 0) * 1000)
    extension = os.path.splitext(item.path)[1].lower()[1:].encode("ascii")
    flags = (ENTRY_THUMB if item.thumb else 0) | (ENTRY_FILE_EXTENSION if extension else 0)
    return (bytes([ENTRY]) + index.to_bytes(2, "little") + total.to_bytes(2, "little")
            + duration.to_bytes(4, "little") + bytes([item.fmt.code])
            + item.fmt.width.to_bytes(2, "little") + item.fmt.height.to_bytes(2, "little")
            + (item.images or 0).to_bytes(4, "little") + bytes([len(name)]) + name + bytes([item.status])
            + bytes([flags]) + extension)


def list_end_message(total: int) -> bytes:
    return bytes([LIST_END]) + total.to_bytes(2, "little") + bytes([ACCEPTS_SETTINGS])


class PlaySettings:
    """Réglages envoyés par la calculatrice dans LIRE (§8.7) : nom, 0, puis
    version 1, taille (0 160x120, 1 320x240), couleurs (0 16 bits, 1 256
    couleurs, 2 YUV), images/s (10, 15, 20, 30), delta, tramage (0 aucun,
    1 léger, 2 fort), mesures affichées (calculatrice seulement) ; puis,
    depuis le son (facultatif) : son u8 (0 non, 1 oui) ; une calculatrice
    d'avant la mémoire par casque ajoute volume u8 (%) et décalage i16 (ms,
    positif : son plus tôt)."""

    SIZES = ("160x120", "320x240")
    OFFSET_LIMIT = 300
    COLORS = ("16bits", "palette", "yuv420")
    DITHERS = ("none", "bayer", "fs")       # aucun, léger, fort
    FPS = (10, 15, 20, 30)

    def __init__(self, size=0, colors=0, fps=15, delta=True, dither=1, banner=True, sound=True, volume=None,
                 offset=None):
        self.size, self.colors, self.fps = size, colors, fps
        self.delta, self.dither, self.banner = delta, dither, banner
        # volume, offset : None = réglage du Pi (num audio volume / decalage)
        self.sound, self.volume, self.offset = sound, volume, offset

    @classmethod
    def decode(cls, data: bytes):
        if len(data) < 7 or data[0] != 1 or data[1] > 1 or data[2] > 2 or data[3] not in cls.FPS or data[5] > 2:
            return None
        settings = cls(data[1], data[2], data[3], bool(data[4]), data[5], bool(data[6]))
        if len(data) >= 8:
            settings.sound = bool(data[7])
        if len(data) >= 11 and data[8] <= 100:
            # Calculatrice d'avant la mémoire par casque : volume et décalage
            # de Vidéo > Réglages ; depuis, seul « son » part (8 octets)
            settings.volume = data[8]
            settings.offset = max(-cls.OFFSET_LIMIT, min(cls.OFFSET_LIMIT, int.from_bytes(data[9:11], "little", signed=True)))
        return settings

    def encode(self) -> bytes:
        data = bytes([1, self.size, self.colors, self.fps, int(self.delta), self.dither, int(self.banner)])
        if self.volume is not None or self.offset is not None:
            data += bytes([int(self.sound), 60 if self.volume is None else self.volume]) + \
                int(self.offset or 0).to_bytes(2, "little", signed=True)
        elif not self.sound:
            data += bytes([0])
        return data

    @property
    def format_name(self) -> str:
        return f"{self.SIZES[self.size]}-{self.COLORS[self.colors]}"

    @property
    def dither_name(self) -> str:
        return self.DITHERS[self.dither]

    def key(self):
        """Ce qui change la vidéo convertie (le bandeau n'en fait pas partie)."""
        return (self.format_name, self.fps, self.delta, self.dither_name if self.colors == 1 else None)

    def describe(self) -> str:
        text = f"{self.format_name}, {self.fps} images/s, {'delta' if self.delta else 'sans delta'}"
        return text + (f", tramage {self.dither_name}" if self.colors == 1 else "")

    def __eq__(self, other):
        return isinstance(other, PlaySettings) and self.encode() == other.encode()

    def __repr__(self):
        return f"PlaySettings({self.describe()})"


def play_description(item, settings, tiles, how, prepared) -> str:
    """Ligne « lecture : … » du journal. Un .numv part dans son propre
    format : celui des réglages de la calculatrice n'est alors pas cité
    comme s'il servait."""
    fmt = getattr(getattr(tiles, "fmt", None), "name", None) or settings.format_name
    timing = f"{settings.fps} images/s au plus, {'delta' if settings.delta else 'sans delta'}"
    if prepared:
        asked = settings.format_name
        note = "" if asked == fmt else f" ; réglage {asked} ignoré"
        return f"lecture : {item.name} (.numv préparé, {fmt}{note}) ; {timing}"
    decoder = item.decoder or "Pillow"
    return f"lecture : {item.name} ({decoder}) ; {fmt}, {timing} ; {how}"


def parse_play(data: bytes):
    """LIRE -> (nom, PlaySettings ou None). Calculatrice d'avant les
    réglages : le nom seul, jusqu'à la fin du message."""
    body = data[1:]
    if b"\0" in body:
        raw, settings = body.split(b"\0", 1)
        return raw.decode("utf-8", errors="replace"), PlaySettings.decode(settings)
    return body.decode("utf-8", errors="replace"), None


def error_message(text: str) -> bytes:
    return bytes([ERROR]) + _fit_utf8(text, 120)


class Library:
    """Les fichiers des dossiers ; ce qu'on sait d'eux est gardé tant
    qu'ils ne changent pas (taille, date)."""

    def __init__(self, folders, fmt_name=None, log=print, probe_cache=None):
        self.folders = list(folders)
        self.fmt_name = fmt_name
        self.log = log
        self.dither = video.DEFAULT_DITHER
        self._cache = {}                # chemin -> ((taille, date), Item ou message d'erreur)
        self.items = []
        # Sur le disque (probe_cache_path) : durée, images et décodeur des
        # vidéos lisibles, par chemin, taille et date ; valable tant que les
        # décodeurs disponibles ne changent pas
        self.probe_cache = probe_cache
        self._disk = {}
        self._disk_dirty = False
        self.probes = 0                 # vidéos vraiment sondées (pas lues du disque)
        self._decoders = None
        if probe_cache:
            self._load_probes()

    def _decoder_key(self) -> str:
        if self._decoders is None:
            self._decoders = video.decoders().describe()
        return self._decoders

    def _load_probes(self) -> None:
        try:
            with open(self.probe_cache, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        if (isinstance(data, dict) and data.get("version") == PROBE_CACHE_VERSION
                and data.get("decodeurs") == self._decoder_key() and isinstance(data.get("videos"), dict)):
            self._disk = data["videos"]

    def _save_probes(self, seen) -> None:
        stale = set(self._disk) - set(seen)
        if not (self._disk_dirty or stale) or not self.probe_cache:
            return
        for path in stale:
            del self._disk[path]
        data = {"version": PROBE_CACHE_VERSION, "decodeurs": self._decoder_key(), "videos": self._disk}
        try:
            os.makedirs(os.path.dirname(self.probe_cache), exist_ok=True)
            temporary = self.probe_cache + ".tmp"
            with open(temporary, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(temporary, self.probe_cache)
            self._disk_dirty = False
        except OSError as error:
            self.log(f"sondages non gardés ({error})")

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
            known = self._disk.get(path)
            if known is not None and known.get("cle") == [stat.st_size, stat.st_mtime]:
                info = {"duration": known.get("duree"), "images": known.get("images"), "decoder": known["decodeur"]}
            else:
                info = video.probe(path, check_decode=True)
                self.probes += 1
                if self.probe_cache:
                    self._disk[path] = {"cle": [stat.st_size, stat.st_mtime], "duree": info.get("duration"),
                                        "images": info.get("images") or 0, "decodeur": info["decoder"]}
                    self._disk_dirty = True
            name = video.display_name(path)
            if path.lower().endswith(".numv"):
                from . import numv
                header = numv.read_header(path)
                fmt = header.fmt
                # Nom donné par prepare --name : le titre complet (section 3),
                # sinon celui de l'en-tête (31 octets), sinon le nom du fichier
                title = numv.title_of(path) or header.name.strip("\0")
                if title:
                    name = unicodedata.normalize("NFKD", title)
            else:
                fmt = self._format_for(path)
            result = Item(path, name, fmt, info.get("duration"), info.get("images") or 0, info["decoder"])
        except (VideoError, OSError) as error:
            # Gardé dans la liste, grisé, avec la raison
            no_decoder = isinstance(error, video.NoDecoderError)
            result = Item(path, video.display_name(path), self._format_for(path), None, 0, "",
                          NO_DECODER if no_decoder else UNREADABLE, str(error))
            self.log(f"grisé : {os.path.basename(path)} ({error})")
        self._cache[path] = (key, result)
        return result

    def scan(self):
        items, names, catalogue_names, seen = [], set(), set(), []
        for folder in self.folders:
            if not os.path.isdir(folder):
                continue
            for entry in sorted(os.listdir(folder), key=str.lower):
                path = os.path.join(folder, entry)
                if entry.startswith(".") or not os.path.isfile(path) or not entry.lower().endswith(EXTENSIONS):
                    continue
                seen.append(path)
                item = copy(self._item(path))
                title = item.name
                item.name = _unique_name(title, names)
                extension = os.path.splitext(entry)[1].lower()
                if title.lower().endswith(extension):
                    title = title[:-len(extension)]
                item.catalogue_name = _unique_name(title, catalogue_names, extension)
                items.append(item)
        if self.probe_cache:
            self._save_probes(seen)
        if len(items) > MAX_ENTRIES:
            self.log(f"{len(items)} vidéos : seules les {MAX_ENTRIES} premières sont proposées")
            items = items[:MAX_ENTRIES]
        self.items = items
        return items

    def find(self, name: str):
        for item in self.items:
            if item.catalogue_name == name:
                return item
        # Compatibilité avec les clients qui envoient le titre seul.
        return next((item for item in self.items if item.name == name), None)


def describe_item(item: Item) -> str:
    if not item.playable:
        return f"{item.name} : grisé ({item.reason})"
    duration = f"{item.duration:.1f} s" if item.duration else "durée inconnue"
    images = f", {item.images} images" if item.images else ""
    return f"{item.name} : {duration}{images}, {item.fmt.name}, {item.decoder}"



# Nom annoncé dans le HELLO de l'app Pong (apps/pong/app.cpp)
PONG_HELLO_NAME = "NUM Pong"

class Server:
    """Répond au catalogue pendant que la calculatrice est connectée."""

    def __init__(self, link, session, library: Library, log, delta=False, fps=30, cache=None, precalc=None,
                 thumbnails=None):
        self.link, self.session, self.library, self.log = link, session, library, log
        self.delta, self.fps = delta, fps
        self.cache = cache if cache is not None else convert.Cache(log=log)
        self.precalc = precalc          # precalc.Precalc (--precalc), ou None
        from .thumbnails import Thumbnails
        self.thumbnails = thumbnails if thumbnails is not None else Thumbnails(log=log)
        self._outbox = queue.Queue()    # messages prêts dans un fil (miniatures) -> boucle de service
        self._pending = deque()
        # Mise à jour de NUM par le module (Labo > Outils > Mise à jour, num flash)
        from .maj import UpdateService
        self.update = UpdateService(session, log)

    def _pong_opponent(self):
        remote = getattr(self.session, "remote_hello", None)
        if remote is None or remote.name != PONG_HELLO_NAME:
            return None
        from .pong import PongPlayer
        self.log("Pong : le module joue la raquette de droite")
        self.link.always_active = True          # interroger vite pendant la partie
        return PongPlayer(self.session, auto=True)

    def _service(self):
        # Sans lire les messages reçus : ils restent dans la file
        self.link.poll()
        self.session.tick()
        self.update.service()

    def _send(self, data: bytes, timeout=3.0) -> bool:
        end = time.monotonic() + timeout
        while not self.session.send_normal(PORT_CATALOG, data):
            if time.monotonic() > end or not self.session.connected:
                return False
            self._service()
            time.sleep(0.001)
        return True

    def _flush_outbox(self) -> None:
        """Messages préparés dans un fil (miniatures) : envoyés sans bloquer,
        dans l'ordre ; le reste attend le tour suivant."""
        while self._pending or not self._outbox.empty():
            if not self._pending:
                self._pending.append(self._outbox.get_nowait())
            if not self.session.connected:
                self._pending.clear()
                return
            if not self.session.send_normal(PORT_CATALOG, self._pending[0]):
                return
            self._pending.popleft()

    def _thumbnail(self, index: int) -> None:
        """MINIATURE ? : calculée (ou relue) dans un fil, envoyée en morceaux."""
        from . import thumbnails
        items = self.library.items
        item = items[index] if 0 <= index < len(items) else None

        def work():
            pixels = b""
            if item is not None and item.thumb:
                try:
                    pixels = self.thumbnails.pixels(item)
                except Exception as error:      # vidéo illisible : pas de miniature
                    self.log(f"miniature : {item.name} : {error!r}")
            for message in thumbnails.messages(index, pixels, mtu=NORMAL_MAX_PAYLOAD):
                self._outbox.put(message)
        threading.Thread(target=work, daemon=True, name="miniature").start()

    def send_list(self):
        items = self.library.scan()
        for item in items:
            try:
                item.thumb = self.thumbnails.available(item)
            except OSError:
                item.thumb = False
        for index, item in enumerate(items):
            if not self._send(entry_message(index, len(items), item)):
                return
        self._send(list_end_message(len(items)))
        self.log(f"liste envoyée : {len(items)} vidéo{'s' if len(items) > 1 else ''}")

    def play(self, name: str, settings=None) -> bool:
        """Lit une vidéo avec les réglages de la calculatrice (None :
        calculatrice d'avant les réglages, format du nom ou réglages par
        défaut) ; False si Ctrl+C l'a interrompue."""
        item = self.library.find(name)
        if item is None:
            self.library.scan()
            item = self.library.find(name)
        if item is None:
            self._send(error_message("Vidéo introuvable sur le Pi : choisissez-en une autre"))
            self.log(f"LIRE {name} : introuvable")
            return True
        if not item.playable:
            self._send(error_message(item.reason))
            self.log(f"LIRE {name} : {item.reason}")
            return True
        prepared = item.path.lower().endswith(".numv")
        try:
            if settings is None:
                settings = PlaySettings()
                fmt_name = video.format_from_name(os.path.basename(item.path)) or settings.format_name
                delta, fps, dither = self.delta, self.fps, self.library.dither
                tiles = video.open_tiles(item.path, None if prepared else fmt_name, delta, self.log, dither)
                how = f".numv tel quel ({tiles.fmt.name})" if prepared else "conversion en direct"
            elif prepared and settings.format_name == item.fmt.name:
                delta, fps = settings.delta, settings.fps
                tiles = video.open_tiles(item.path, None, delta, self.log)
                how = f".numv tel quel ({tiles.fmt.name})"
            elif self.precalc is not None and (ready := self.precalc.ready_path(item, settings)) is not None:
                delta, fps = settings.delta, settings.fps
                tiles = video.open_tiles(ready, None, delta, self.log)
                how = "précalculée (--precalc)"
            else:
                # Converti à la demande (ou repris du cache), pendant la lecture
                delta, fps = settings.delta, settings.fps
                entry, fresh = self.cache.open(item.path, settings.format_name, fps, delta, settings.dither_name,
                                               item.duration)
                tiles = convert.MemoryTiles(self.cache, entry)
                how = "conversion à la demande" if fresh else \
                    ("du cache" if entry.complete else "conversion déjà en cours")
        except (VideoError, OSError) as error:
            self._send(error_message("Vidéo illisible : choisissez-en une autre"))
            self.log(f"LIRE {name} : illisible ({error})")
            return True
        self.log(play_description(item, settings, tiles, how, prepared and how.startswith(".numv")))
        if self.precalc is not None:
            self.precalc.remember(settings)     # précalculés ensuite pour toute la bibliothèque
        streamer = Streamer(self.link, self.session, self.log, tiles.fmt, delta, fps)
        self._attach_audio(streamer, item, settings)
        if self.precalc is not None:
            self.precalc.pause()        # le CPU va à la lecture
        try:
            result = streamer.run(tiles, item.name)
        except VideoError as error:
            self.log(f"échec : {error}")
            return True
        finally:
            if self.precalc is not None:
                self.precalc.resume()
            close = getattr(tiles, "close", None)
            if close is not None:
                close()
        video.print_result(result, self.log)
        if isinstance(tiles, convert.MemoryTiles):
            if tiles.error:
                self.log(f"conversion interrompue : {tiles.error}")
            self.log(self.cache.describe())
        return not result["interrupted"]

    def _attach_audio(self, streamer, item, settings) -> None:
        """Son sur le casque Bluetooth du Pi (audio.shared()), s'il y en a un
        de connecté, si la vidéo a une piste audio (la sienne, la section
        son du .numv, ou l'ancien NOM.son.mka à côté) et si le son est
        demandé (Vidéo > Réglages > Son) ; sinon vidéo muette, sans ouvrir
        le casque, et la calculatrice affiche « sans son » (et pourquoi).
        Volume et décalage : ceux gardés pour ce casque."""
        from . import audio
        backend = audio.shared()
        if backend is None or (settings is not None and not settings.sound):
            return
        try:
            current = backend.connected()
        except audio.AudioError:
            current = None
        if current is None:
            return
        found = audio.audio_source_for(item.path)
        if found is None:
            if item.path.lower().endswith(".numv"):
                reason = "vidéo à refaire avec pisim prepare"
                self.log(f"son : {item.name} : ce .numv n'a pas de son (ni section son ni "
                         f"{os.path.basename(audio.sidecar_path(item.path))}) ; "
                         f"vidéo à refaire avec pisim prepare si la source en a un")
            else:
                reason = "pas de piste son"
                self.log(f"son : {item.name} n'a pas de piste audio (vidéo muette, casque non ouvert)")
            streamer.sound_note = (video.SOUND_OFF, reason)
            return
        source, section = found
        store = backend.store
        volume = settings.volume if settings is not None and settings.volume is not None else \
            store.volume_for(current[0])
        offset = settings.offset if settings is not None and settings.offset is not None else \
            store.offset_for(current[0])
        delay = backend.delay_ms(current[0])
        hardware = backend.set_volume(volume)
        simulated = getattr(backend, "simulated", False)

        def open_headset():
            device = backend.playback_device(current[0])
            return audio.open_output(device=device, log=self.log)

        speaker = None if simulated else lambda: audio.Speaker(open_headset, self.log)
        streamer.audio = audio.AudioPlayer(source, delay, offset, volume, speaker=speaker, log=self.log,
                                           section=section, software_volume=not hardware, simulated=simulated)
        streamer.volume = volume
        streamer.on_volume = lambda v, muted: backend.set_volume(v) and not muted
        where = " ; piste du .numv" if section else (" ; ancien son à côté du .numv" if source != item.path else "")
        self.log(f"son : {current[1]}, retard du casque {'?' if delay is None else f'{delay:.0f}'} ms, "
                 f"réglage {offset:+d} ms, volume {volume} % ({'casque' if hardware else 'logiciel'}){where}")

    def serve(self) -> bool:
        """Jusqu'à la déconnexion (True) ou Ctrl+C (False). Si c'est l'app
        Pong qui a ouvert la session (et qu'aucun pair sans fil ne la tient),
        le module joue la raquette de droite : pas de commande à lancer.
        Si c'est Jeux du Pi (« NUM Jeux »), le catalogue des jeux installés
        prend la session, la boucle de service continue (pisim/games.py)."""
        from . import banc, games
        if games.is_games_session(self.session):
            return games.serve(self)
        if banc.is_bench_session(self.session):
            return banc.serve(self)
        opponent = self._pong_opponent()
        while self.session.connected:
            self._service()
            if opponent is not None:
                opponent.step()
            self._flush_outbox()
            while (message := self.session.receive_normal()) is not None:
                port, data = message
                if port != PORT_CATALOG or not data:
                    continue        # BILAN en retard, KEYFRAME hors lecture…
                if data[0] == THUMB_REQUEST and len(data) >= 3:
                    self._thumbnail(int.from_bytes(data[1:3], "little"))
                elif data[0] == LIST:
                    self.send_list()
                elif data[0] == PLAY:
                    name, settings = parse_play(data)
                    if not self.play(name, settings):
                        return False
                # PAUSE, REPRENDRE, AVANCE, STOP hors lecture : rien à faire
            time.sleep(0.001 if opponent is not None else 0.002)
        if opponent is not None:
            self.link.always_active = False
        return True


def run_library(link, session, log, library: Library, delta=False, fps=30, cache=None, precalc=None) -> int:
    """Sert la bibliothèque, calculatrice après calculatrice, jusqu'à Ctrl+C."""
    server = Server(link, session, library, log, delta, fps, cache, precalc)
    server.update.listen()          # num flash : demandes par /run/num-link/maj.sock
    try:
        while True:
            video.wait_connected(link, session, log, timeout=None)
            if not server.serve():
                break
            lent = getattr(link, "lent_to", None)
            if lent:
                log(f"calculatrice prêtée à « {lent} » (sans fil), liaison USB gardée ; elle reviendra ici")
            else:
                log("calculatrice partie ; en attente (Ctrl+C pour finir)")
    except KeyboardInterrupt:
        pass
    if precalc is not None:
        precalc.stop()
    server.update.close()
    server.cache.close()
    log("bibliothèque arrêtée")
    return 0


def bench_variants(item: Item, formats=None):
    """Formats essayés par library --bench : ceux demandés (--bench-formats,
    « all » : les six), sinon celui du fichier, plus le YUV de même taille
    pour une source en couleurs vraies (16 bits). Un .numv : le sien."""
    if item.path.lower().endswith(".numv"):
        return [item.fmt.name]
    if formats == "all":
        return list(FORMATS)
    if formats:
        return [name.strip() for name in formats.split(",") if name.strip() in FORMATS]
    names = [item.fmt.name]
    if item.fmt.name.endswith("-16bits"):
        names.append(item.fmt.name.replace("-16bits", "-yuv420"))
    return names


def _bench_tiles(link, session, cache, item, fmt_name, seconds, delta, fps, dither, log):
    """Source d'un essai : la vidéo convertie d'avance (au moins `seconds`
    + 1 s, sans attendre plus que 4 fois cette durée), pour mesurer la
    liaison et la calculatrice, pas la conversion."""
    if item.path.lower().endswith(".numv"):
        return video.open_tiles(item.path, None, delta, log), None
    entry, _ = cache.open(item.path, fmt_name, fps, delta, dither, item.duration)
    end = time.monotonic() + max(20.0, 4 * seconds)
    while not entry.complete and entry.error is None and time.monotonic() < end \
            and entry.converted_ms < (seconds + 1) * 1000:
        link.poll()                     # la session reste vivante pendant la conversion
        session.tick()
        with entry.lock:
            entry.lock.wait(0.02)
        if not session.connected:
            break
    if entry.error is not None:
        raise VideoError(entry.error)
    return convert.MemoryTiles(cache, entry), entry


def run_bench(link, session, log, library: Library, seconds=10.0, delta=True, fps=30, formats=None,
              cache=None) -> int:
    """Chaque vidéo de la bibliothèque, dans chaque format essayé (voir
    bench_variants), pendant `seconds`, en temps réel, puis un tableau :
    images/s, débit, images sautées, pertes, coût du décodage et de l'écran
    par image. Les vidéos passent par la conversion à la demande, faite
    d'avance. L'app Vidéo doit être ouverte (la liste suffit : le DÉBUT
    lance chaque essai)."""
    items = library.scan()
    if not items:
        log("aucune vidéo à essayer")
        return 1
    cache = cache if cache is not None else convert.Cache(log=log)
    video.wait_connected(link, session, log, timeout=None)
    rows = []
    try:
        for item in (i for i in items if i.playable):
            for fmt_name in bench_variants(item, formats):
                if not session.connected:
                    break
                log(f"banc : {item.name} en {fmt_name}, {seconds:.0f} s")
                try:
                    tiles, _ = _bench_tiles(link, session, cache, item, fmt_name, seconds, delta, fps, library.dither, log)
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
    cache.close()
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
    if any(item.status == NO_DECODER for item in items):
        log("des vidéos sont grisées : aucun décodeur vidéo ne marche ici (installer ffmpeg, "
            "ou les convertir ailleurs en .numv ou GIF)")
    for item in items:
        log(f"  {describe_item(item)}")
    if not items:
        log("aucune vidéo lisible (la calculatrice affichera une liste vide)")
    return 0

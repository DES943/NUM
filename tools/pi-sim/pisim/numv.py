"""Fichiers .numv : vidéos déjà découpées en tuiles pour l'app Vidéo.

`python -m pisim prepare VIDÉO -o FICHIER.numv --format … --fps …` convertit
une fois (sur un Mac ou sur le Pi, là où PyAV ou ffmpeg marchent) ; la
bibliothèque sert ensuite le fichier sans aucun décodeur (Python seul, plus
lz4 pour les tuiles déjà compressées, qui ne sont pas décompressées ici).

Format (petit-boutiste, docs/protocole.md §8.7) :

  En-tête, 64 octets :
    0   « NUMV »
    4   version (3 si des écarts sont écrits, sinon 2 ; la version 1, sans
        palette, se lit encore)
    5   format (code §8.6 : 0 à 3)
    6   largeur u16, 8 hauteur u16
    10  images par seconde (nominal) u8, 11 réservé
    12  nombre d'images u32
    16  durée en ms u32
    20  position de l'index u64
    28  nombre d'entrées de l'index u32
    32  longueur du nom u8, 33 nom (UTF-8 NFKD, 31 octets au plus)
  Images, à la suite :
    instant en ms u32, drapeaux u8 (bit 0 : image clé, toutes les tuiles ;
    bit 1 : palette, v2 ; bit 2 : écarts, v3), nombre de tuiles u16,
    [palette : 256 couleurs RGB565 u16, 512 octets, si bit 1], puis pour
    chaque tuile : longueur u16 et la tuile
    sans les 5 premiers octets de §8.6 (x u16, y u16, largeur, hauteur,
    codage, données ; le bit « dernière de l'image » n'est pas gardé) ;
    [écarts : un octet par tuile, 0-255, mesurés à la conversion
    (Tiler.scores), si bit 2 : la qualité peut baisser à la lecture].
  Index (une entrée par image clé, une par seconde environ) :
    « NUMI », puis instant en ms u32, n° d'image u32, position u64.
  Sections (facultatives, octet 11 de l'en-tête, bit 0) : à la suite de
    l'index, les données de chaque section, puis la table (genre u8,
    position u64, longueur u64 par section) et, dans les 16 derniers octets
    du fichier, « NUMX », nombre de sections u32, position de la table u64.
    Genres : 1 son (la piste audio de la source, copiée sans réencodage dans
    un conteneur Matroska), 2 miniature (PNG), 3 titre (UTF-8, --name).
    Un lecteur qui ignore l'octet 11 lit le fichier comme avant.

Formats palette (v2) : la palette des index est écrite sur chaque image clé
et sur chaque image où elle change (qui est alors une image clé) ; sans
palette, la calculatrice garde sa palette fixe.

Entre deux images clés, seules les tuiles qui ont changé sont gardées. À la
lecture, pi-sim tient à jour la dernière version de chaque tuile : une image
sautée (retard) n'est pas perdue, ses tuiles partent avec la suivante, et
une image complète demandée par la calculatrice (bandeau masqué) est
reconstruite sans rien décoder.
"""

import os
import struct
import time
import unicodedata
from collections import OrderedDict

from .video import (DEFAULT_DITHER, FORMAT_BY_CODE, FORMATS, LAST_OF_IMAGE, FileSource, Tiler,
                    VideoError, display_name)

MAGIC = b"NUMV"
INDEX_MAGIC = b"NUMI"
VERSION = 2                     # sans écarts
VERSION_SCORES = 3              # avec les écarts des tuiles (bit 2)
VERSIONS = (1, 2, 3)
HEADER_SIZE = 64
KEY = 0x01
HAS_PALETTE = 0x02
HAS_SCORES = 0x04
PALETTE_SIZE = 512
HEADER_EXTRAS = 0x01            # octet 11 de l'en-tête : sections à la fin du fichier
EXTRAS_MAGIC = b"NUMX"
SECTION_AUDIO, SECTION_THUMB, SECTION_TITLE = 1, 2, 3
_SECTION = struct.Struct("<BQQ")
_FOOTER = struct.Struct("<4sIQ")
_HEADER = struct.Struct("<4sBBHHBBIIQIB")      # 33 octets, puis le nom
_IMAGE = struct.Struct("<IBH")
_INDEX = struct.Struct("<IIQ")


class Header:
    def __init__(self, fmt, fps, images, duration_ms, index_offset, index_count, name, version=VERSION, flags=0):
        self.version = version
        self.flags = flags
        self.fmt, self.fps = fmt, fps
        self.images, self.duration_ms = images, duration_ms
        self.index_offset, self.index_count = index_offset, index_count
        self.name = name


def _pack_header(header: Header) -> bytes:
    name = unicodedata.normalize("NFKD", header.name).encode("utf-8")[:31]
    while name:                         # pas de suite UTF-8 coupée
        try:
            name.decode("utf-8")
            break
        except UnicodeDecodeError:
            name = name[:-1]
    data = _HEADER.pack(MAGIC, header.version, header.fmt.code, header.fmt.width, header.fmt.height,
                        min(header.fps, 255), header.flags & 0xFF, header.images, header.duration_ms,
                        header.index_offset, header.index_count, len(name)) + name
    return data.ljust(HEADER_SIZE, b"\0")


def _parse_header(data: bytes) -> Header:
    if len(data) < HEADER_SIZE or data[:4] != MAGIC:
        raise VideoError("pas un fichier .numv")
    (_, version, code, width, height, fps, flags, images, duration_ms, index_offset, index_count,
     name_length) = _HEADER.unpack_from(data)
    if version not in VERSIONS:
        raise VideoError(f".numv version {version} (attendues : 1 à 3)")
    fmt = FORMAT_BY_CODE.get(code)
    if fmt is None or (fmt.width, fmt.height) != (width, height):
        raise VideoError(f".numv : format inconnu ({code})")
    name = data[33:33 + name_length].decode("utf-8", errors="replace")
    return Header(fmt, fps, images, duration_ms, index_offset, index_count, name, version, flags)


def read_header(path: str) -> Header:
    with open(path, "rb") as f:
        return _parse_header(f.read(HEADER_SIZE))


# --- Sections : son, miniature, titre ---

def _index_end(header: Header) -> int:
    return header.index_offset + len(INDEX_MAGIC) + header.index_count * _INDEX.size


def read_sections(path: str) -> dict:
    """{genre: (position, longueur)} des sections d'un .numv ({} sans)."""
    try:
        with open(path, "rb") as f:
            header = _parse_header(f.read(HEADER_SIZE))
            if not header.flags & HEADER_EXTRAS:
                return {}
            f.seek(0, os.SEEK_END)
            size = f.tell()
            if size < _FOOTER.size:
                return {}
            f.seek(size - _FOOTER.size)
            magic, count, table = _FOOTER.unpack(f.read(_FOOTER.size))
            if magic != EXTRAS_MAGIC or table + count * _SECTION.size > size:
                return {}
            f.seek(table)
            sections = {}
            for _ in range(count):
                kind, offset, length = _SECTION.unpack(f.read(_SECTION.size))
                if offset + length <= table:
                    sections[kind] = (offset, length)
            return sections
    except (OSError, VideoError, struct.error):
        return {}


def read_section(path: str, kind: int):
    """Octets d'une section, ou None."""
    where = read_sections(path).get(kind)
    if where is None:
        return None
    with open(path, "rb") as f:
        f.seek(where[0])
        return f.read(where[1])


def write_sections(path: str, updates: dict) -> dict:
    """Ajoute ou remplace des sections ({genre: octets, ou None pour la
    retirer}) : les tuiles et l'index ne bougent pas, seule la fin du
    fichier est réécrite. Rend {genre: (position, longueur)}."""
    kept = {}
    for kind, (offset, length) in read_sections(path).items():
        if kind not in updates:
            with open(path, "rb") as f:
                f.seek(offset)
                kept[kind] = f.read(length)
    for kind, data in updates.items():
        if data is not None:
            kept[kind] = bytes(data)
    with open(path, "r+b") as f:
        header = _parse_header(f.read(HEADER_SIZE))
        end = _index_end(header)
        f.seek(end)
        f.truncate()
        table = []
        for kind in sorted(kept):
            table.append((kind, f.tell(), len(kept[kind])))
            f.write(kept[kind])
        if table:
            table_offset = f.tell()
            for entry in table:
                f.write(_SECTION.pack(*entry))
            f.write(_FOOTER.pack(EXTRAS_MAGIC, len(table), table_offset))
            header.flags |= HEADER_EXTRAS
        else:
            header.flags &= ~HEADER_EXTRAS
        f.seek(0)
        f.write(_pack_header(header))
    return {kind: (offset, length) for kind, offset, length in table}


def title_of(path: str):
    """Titre complet donné par --name (section 3), sinon None."""
    data = read_section(path, SECTION_TITLE)
    return data.decode("utf-8", errors="replace") if data else None


# --- Écriture ---

def pack_palette(colors) -> bytes:
    return b"".join(c.to_bytes(2, "little") for c in colors)


def prepare(source_path: str, out_path: str, fmt_name: str, fps: int = 15, name=None,
            log=print, progress=True, dither=DEFAULT_DITHER, tolerance=0.0, hc=True) -> Header:
    """Convertit une vidéo (ou GIF, PNG animé, dossier d'images) en .numv.
    Image clé chaque seconde, et à chaque palette ; entre deux, les tuiles
    qui ont changé."""
    fmt = FORMATS[fmt_name]
    fps = max(1, min(int(fps), 60))
    source = FileSource(source_path, fmt, log, dither)
    tiler = Tiler(fmt, delta=True, refresh=False, tolerance=tolerance, hc=hc)
    index = []
    images = 0
    started = time.monotonic()
    temporary = out_path + ".part"
    last_time = 0
    with open(temporary, "wb") as f:
        f.write(bytes(HEADER_SIZE))
        number = 0
        last_frame = None
        palette = None
        while True:
            t = number / fps
            # Une demi-période d'avance : une source à 60/70 ms par image
            # échantillonnée à 15 images/s ne perd pas une image sur trois
            frame = source.frame_at(t + 0.5 / fps)
            if frame is None:
                break
            number += 1
            if frame is last_frame:
                continue                # même image (source plus lente que --fps)
            last_frame = frame
            key = images == 0 or (images % fps) == 0
            colors = getattr(frame, "palette", None)
            if colors is not palette:
                key = True              # autres couleurs : tout l'écran
                palette = colors
            if key:
                tiler.request_keyframe()
                index.append((int(t * 1000), images, f.tell()))
            payloads = tiler.tiles(frame)
            last_time = int(t * 1000)
            flags = (KEY if key else 0) | (HAS_PALETTE if key and palette is not None else 0)
            f.write(_IMAGE.pack(last_time, flags, len(payloads)))
            if flags & HAS_PALETTE:
                f.write(pack_palette(palette))
            for payload in payloads:
                body = bytearray(payload[5:])
                body[6] &= ~LAST_OF_IMAGE & 0xFF
                f.write(len(body).to_bytes(2, "little"))
                f.write(body)
            images += 1
            if progress and images % 25 == 0:
                print(f"\r  {images} images, {t:.1f} s de vidéo, {f.tell() / 1024:.0f} Ko", end="", flush=True)
        if images == 0:
            raise VideoError("aucune image dans la source")
        index_offset = f.tell()
        f.write(INDEX_MAGIC)
        for entry in index:
            f.write(_INDEX.pack(*entry))
        duration_ms = last_time + int(1000 / fps)
        header = Header(fmt, fps, images, duration_ms, index_offset, len(index),
                        name if name is not None else display_name(source_path))
        f.seek(0)
        f.write(_pack_header(header))
    if progress:
        print()
    os.replace(temporary, out_path)
    size = os.path.getsize(out_path)
    log(f"{out_path} : {images} images, {duration_ms / 1000:.1f} s, {fmt.name}, {fps} images/s, "
        f"{size / 1024:.0f} Ko ({size / 1024 / max(duration_ms / 1000, 0.001):.0f} Ko/s), "
        f"en {time.monotonic() - started:.1f} s")
    return header


class Writer:
    """Écrit un .numv image par image, à partir d'enregistrements comme
    ceux de convert.Converted : (instant ms, drapeaux, corps des tuiles,
    palette ou None, écarts ou absent). Écrit dans FICHIER.part, renommé
    par close() (un fichier interrompu ne se confond pas avec un bon)."""

    def __init__(self, path: str, fmt, fps: int, name: str):
        self.path, self.fmt, self.fps, self.name = path, fmt, fps, name
        self.temporary = path + ".part"
        self._file = open(self.temporary, "wb")
        self._file.write(bytes(HEADER_SIZE))
        self.index = []
        self.images = 0
        self.last_ms = 0
        self.scores = False

    def write(self, record) -> None:
        time_ms, flags, bodies, palette = record[0], record[1] & KEY, record[2], record[3]
        scores = record[4] if len(record) > 4 else None
        if scores is not None and len(scores) != len(bodies):
            scores = None
        if flags & KEY:
            self.index.append((time_ms, self.images, self._file.tell()))
        if palette is not None:
            flags |= HAS_PALETTE
        if scores is not None:
            flags |= HAS_SCORES
            self.scores = True
        f = self._file
        f.write(_IMAGE.pack(time_ms, flags, len(bodies)))
        if palette is not None:
            f.write(pack_palette(palette))
        for body in bodies:
            f.write(len(body).to_bytes(2, "little"))
            f.write(body)
        if scores is not None:
            f.write(bytes(scores))
        self.images += 1
        self.last_ms = time_ms

    def close(self, duration_ms=None) -> Header:
        """Index, en-tête, puis le fichier prend son nom définitif."""
        f = self._file
        if self.images == 0:
            self.abort()
            raise VideoError("aucune image dans la source")
        index_offset = f.tell()
        f.write(INDEX_MAGIC)
        for entry in self.index:
            f.write(_INDEX.pack(*entry))
        if duration_ms is None:
            duration_ms = self.last_ms + int(1000 / self.fps)
        header = Header(self.fmt, self.fps, self.images, duration_ms, index_offset, len(self.index), self.name,
                        VERSION_SCORES if self.scores else VERSION)
        f.seek(0)
        f.write(_pack_header(header))
        f.close()
        os.replace(self.temporary, self.path)
        return header

    def abort(self) -> None:
        try:
            self._file.close()
        finally:
            try:
                os.unlink(self.temporary)
            except OSError:
                pass


# --- Lecture ---

class NumvTiles:
    """Source de tuiles pour video.Streamer (même interface que
    video.FrameTiles)."""

    def __init__(self, path: str):
        self._file = open(path, "rb")
        try:
            self.header = _parse_header(self._file.read(HEADER_SIZE))
            self._file.seek(self.header.index_offset)
            if self._file.read(4) != INDEX_MAGIC:
                raise VideoError(".numv : index absent")
            self._index = [_INDEX.unpack(self._file.read(_INDEX.size))
                           for _ in range(self.header.index_count)]
        except (VideoError, struct.error):
            self._file.close()
            raise
        self.fmt = self.header.fmt
        self.adaptive = self.header.version >= VERSION_SCORES    # écarts écrits : la qualité peut baisser
        self.name = self.header.name or display_name(path)
        self.duration = self.header.duration_ms / 1000
        self.frame_period = 1 / max(1, self.header.fps)
        self.skipped = 0                # images passées sans être envoyées seules (retard)
        self._image = 0                 # numérotation des images envoyées
        self._serial = 0
        self._screen = OrderedDict()    # (x, y) -> corps de tuile ; ordre : du plus ancien au plus récent
        self._pending = OrderedDict()   # tuiles à envoyer
        self._next = None               # (instant, drapeaux, tuiles, palette ou None) lue d'avance
        self.palette = None             # palette des index (tuple RGB565), None : palette fixe
        self._palettes = {}             # octets -> tuple (le même objet tant qu'elle ne change pas)
        self._init_sending()
        self._seek_to(HEADER_SIZE)

    # --- Ce qui part vraiment ---
    # La calculatrice garde chaque tuile reçue : une tuile identique à la
    # dernière envoyée à cette place ne repart pas (images clés d'une vidéo
    # convertie, qui ont toutes les tuiles pour l'avance). min_change : les
    # tuiles qui ont changé de moins que ça (écart mesuré à la conversion,
    # Tiler.scores) restent de côté, au plus STALE_MS ; le Streamer le monte
    # quand la liaison ne suit pas (qualité plus basse plutôt qu'images
    # sautées).
    STALE_MS = 2000
    adaptive = False                    # des écarts mesurés : min_change a un effet

    def _init_sending(self):
        self.min_change = 0
        self.held = 0                   # tuiles laissées de côté (min_change)
        self._shown = {}                # (x, y) -> corps envoyé à cette place
        self._waiting = {}              # (x, y) -> instant (ms) depuis lequel elle attend
        self._now_ms = 0

    def close(self):
        self._file.close()

    def __del__(self):
        try:
            self._file.close()
        except Exception:
            pass

    def _read_image(self):
        if self._file.tell() >= self.header.index_offset:
            return None
        head = self._file.read(_IMAGE.size)
        if len(head) < _IMAGE.size:
            return None
        time_ms, flags, count = _IMAGE.unpack(head)
        colors = None
        if flags & HAS_PALETTE:
            raw = self._file.read(PALETTE_SIZE)
            colors = self._palettes.get(raw)
            if colors is None:
                colors = tuple(raw[2 * i] | raw[2 * i + 1] << 8 for i in range(256))
                self._palettes[raw] = colors
        tiles = []
        for _ in range(count):
            length = int.from_bytes(self._file.read(2), "little")
            tiles.append(self._file.read(length))
        if flags & HAS_SCORES:
            return time_ms, flags, tiles, colors, self._file.read(count)
        return time_ms, flags, tiles, colors

    def _apply(self, image):
        if image[3] is not None:
            if image[3] is not self.palette and image[3] != self.palette:
                self._shown.clear()     # autres couleurs : mêmes index, autre image
            self.palette = image[3]
        tiles = image[2]
        scores = image[4] if len(image) > 4 else None
        for i, body in enumerate(tiles):
            key = (body[0] | body[1] << 8, body[2] | body[3] << 8)
            self._screen[key] = body
            self._screen.move_to_end(key)
            if self._shown.get(key) == body:
                self._pending.pop(key, None)       # la calculatrice l'a déjà
                self._waiting.pop(key, None)
                continue
            if scores is not None and scores[i] < self.min_change and key in self._shown:
                self._pending.pop(key, None)       # petit changement : attendra
                self._waiting.setdefault(key, image[0])
                self.held += 1
                continue
            self._waiting.pop(key, None)
            self._pending[key] = body
            self._pending.move_to_end(key)

    def _release_waiting(self, ms):
        """Les tuiles laissées de côté depuis STALE_MS partent quand même."""
        for key, since in list(self._waiting.items()):
            if ms - since >= self.STALE_MS:
                del self._waiting[key]
                self._pending[key] = self._screen[key]
                self._pending.move_to_end(key)

    def _forget_overlaps(self, body):
        """Une tuile envoyée recouvre les moitiés (ou la tuile entière) de
        la même case : elles ne sont plus à l'écran telles quelles."""
        x, y = body[0] | body[1] << 8, body[2] | body[3] << 8
        tw, th = self.fmt.tile
        x0, y0 = x - x % tw, y - y % th
        for key in ((x0, y0), (x0 + tw // 2, y0), (x0, y0 + th // 2)):
            if key != (x, y):
                self._shown.pop(key, None)

    def _seek_to(self, offset):
        self._file.seek(offset)
        self._screen.clear()
        self._pending.clear()
        self._shown.clear()
        self._waiting.clear()
        self._next = self._read_image()

    def payloads_at(self, t: float):
        """Tuiles de l'image de l'instant t (avec celles des images sautées) ;
        [] si rien de nouveau, None à la fin."""
        ms = t * 1000
        advanced = 0
        if self._next is None:
            self._next = self._read_image()      # en mémoire : convertie depuis (convert.MemoryTiles)
        while self._next is not None and self._next[0] <= ms:
            self._apply(self._next)
            self._next = self._read_image()
            advanced += 1
        if advanced > 1:
            self.skipped += advanced - 1
        if self._waiting:
            self._release_waiting(ms)
        if not advanced and not self._pending:
            if self._next is None and self._at_end(ms):
                return None
            return []
        return self._flush()

    def _at_end(self, ms) -> bool:
        return ms >= self.header.duration_ms

    def _flush(self):
        bodies = list(self._pending.values())
        self._pending.clear()
        if not bodies:
            # Rien de nouveau à montrer (tout est déjà à l'écran) : une tuile
            # quand même, pour que l'image compte
            if not self._screen:
                return []
            key = next(reversed(self._screen))
            bodies = [self._screen[key]]
        for body in bodies:
            key = (body[0] | body[1] << 8, body[2] | body[3] << 8)
            self._forget_overlaps(body)
            self._shown[key] = body
        payloads = []
        for i, body in enumerate(bodies):
            body = bytearray(body)
            if i == len(bodies) - 1:
                body[6] |= LAST_OF_IMAGE
            payloads.append(b"\x01" + (self._image & 0xFFFF).to_bytes(2, "little")
                            + (self._serial & 0xFFFF).to_bytes(2, "little") + bytes(body))
            self._serial = (self._serial + 1) & 0xFFFF
        self._image = (self._image + 1) & 0xFFFF
        return payloads

    def request_keyframe(self, rows=None):
        """Tout l'écran, ou les tuiles qui touchent les lignes rows = (haut,
        bas exclu) en pixels de l'écran ; du plus ancien au plus récent
        (une moitié de tuile plus récente passe après la tuile entière
        qu'elle recouvre)."""
        if rows is None:
            self._pending = OrderedDict(self._screen)
            self._shown.clear()         # écran recouvert (préparation) ou à refaire
            self._waiting.clear()
            return
        scale = self.fmt.scale
        top, bottom = rows[0] // scale, -(-rows[1] // scale)
        for key, body in self._screen.items():
            y, h = key[1], body[5]
            if y < bottom and y + h > top:
                self._pending[key] = body
                self._pending.move_to_end(key)
                self._shown.pop(key, None)
                self._waiting.pop(key, None)

    def seek(self, t: float) -> float:
        """Repart de l'image clé qui précède t ; renvoie son instant."""
        ms = max(0, min(int(t * 1000), self.header.duration_ms - 1))
        entry = self._index[0]
        for candidate in self._index:
            if candidate[0] <= ms:
                entry = candidate
            else:
                break
        self._seek_to(entry[2])
        return entry[0] / 1000

    def restart(self):
        self._seek_to(self._index[0][2] if self._index else HEADER_SIZE)


def decoded_images(path: str, start: float = 0.0):
    """Images d'un .numv, recomposées à partir de ses tuiles : (instant s,
    octets de l'image dans le format du fichier, palette RGB565 ou None),
    depuis l'image clé qui précède start. Sert de source quand la
    calculatrice demande un autre format que celui du .numv
    (video.FileSource) : le .numv est alors converti comme une vidéo."""
    from .video import CODING_MASK, INDEXED_LZ4, RGB565_LZ4, YUV420_LZ4, _lz4
    tiles = NumvTiles(path)
    fmt = tiles.fmt
    width, height = fmt.width, fmt.height
    half = width // 2
    frame = bytearray(fmt.frame_size)
    lz4 = _lz4()
    try:
        if start > 0:
            tiles.seek(start)
        colors = None
        image = tiles._next
        while image is not None:
            if image[3] is not None:
                colors = image[3]
            for body in image[2]:
                x, y = body[0] | body[1] << 8, body[2] | body[3] << 8
                w, h, coding = body[4], body[5], body[6] & CODING_MASK
                data = body[7:]
                if fmt.yuv:
                    size = w * h + 2 * (w // 2) * (h // 2)
                else:
                    size = w * h * fmt.bpp
                if coding in (RGB565_LZ4, INDEXED_LZ4, YUV420_LZ4):
                    if lz4 is None:
                        raise VideoError("lz4 manque : python -m pip install lz4")
                    data = lz4.decompress(data, uncompressed_size=size)
                if len(data) < size:
                    raise VideoError(".numv : tuile tronquée")
                if fmt.yuv:
                    for r in range(h):
                        at = (y + r) * width + x
                        frame[at:at + w] = data[r * w:(r + 1) * w]
                    offset = w * h
                    for plane in (width * height, width * height + half * (height // 2)):
                        for r in range(h // 2):
                            at = plane + (y // 2 + r) * half + x // 2
                            frame[at:at + w // 2] = data[offset:offset + w // 2]
                            offset += w // 2
                else:
                    bpp, line = fmt.bpp, w * fmt.bpp
                    for r in range(h):
                        at = ((y + r) * width + x) * bpp
                        frame[at:at + line] = data[r * line:(r + 1) * line]
            yield image[0] / 1000, bytes(frame), colors
            image = tiles._read_image()
    finally:
        tiles.close()


def decoded_picture(data: bytes, fmt, colors=None):
    """Image Pillow RGB, à la taille du format, d'une image de
    decoded_images()."""
    from .video import _pil, fixed_palette565, rgb_from_565, yuv420_to_rgb
    Image = _pil()
    if fmt.yuv:
        return yuv420_to_rgb(data, fmt.width, fmt.height)
    if fmt.bpp == 2:
        return Image.frombytes("RGB", (fmt.width, fmt.height), data, "raw", "BGR;16")
    picture = Image.frombytes("P", (fmt.width, fmt.height), data)
    flat = []
    for value in (colors or fixed_palette565()):
        flat.extend(rgb_from_565(value))
    picture.putpalette(flat)
    return picture.convert("RGB")


# Pour les tests : relit les tuiles d'un .numv, image par image
def iter_images(path: str):
    tiles = NumvTiles(path)
    try:
        tiles._seek_to(HEADER_SIZE)
        while tiles._next is not None:
            yield tiles._next
            tiles._next = tiles._read_image()
    finally:
        tiles.close()


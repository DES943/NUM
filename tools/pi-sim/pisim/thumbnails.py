"""Miniatures de la liste Vidéo (point 6).

Une miniature par vidéo : celle choisie par l'utilisateur (`pisim prepare
--miniature INSTANT_OU_IMAGE`), rangée dans le .numv (section 2, PNG) ;
sinon une image prise automatiquement dans la vidéo, jamais noire ni
presque unie : plusieurs instants sont essayés (`CANDIDATES`), chacun
reçoit une note (contraste + détails, `score`) et la meilleure gagne. Les
miniatures calculées pour les vidéos ordinaires sont gardées sur le disque
(~/.cache/pisim/miniatures), calculées une fois, à la première demande de
la calculatrice.

La calculatrice ne garde pas les miniatures (pas de mémoire en plus) :
elle les dessine à l'écran à leur arrivée et les redemande quand la liste
défile. MINIATURE ? (0x28, index u16) ; MINIATURE (0xA6) : index u16,
largeur u8, hauteur u8, première ligne u8, lignes u8, puis les pixels
RGB565 de ces lignes (aucune ligne : pas de miniature).
"""

import hashlib
import io
import os
import threading

THUMB_W, THUMB_H = 40, 30           # sur la calculatrice (liste Vidéo)
STORED_W, STORED_H = 160, 120       # PNG rangé dans le .numv et dans le cache
CANDIDATES = (0.12, 0.22, 0.33, 0.45, 0.55, 0.67, 0.8)     # fractions de la durée
EARLY_TIMES = (1.0, 3.0, 6.0, 10.0)                         # durée inconnue
DARK, BRIGHT = 24, 232              # moyenne de luminance : noire, blanche
FLAT_STDDEV = 14                    # écart-type sous lequel l'image est presque unie
THUMB_REQUEST = 0x28                # calculatrice -> Pi, port 18
THUMB = 0xA6                        # Pi -> calculatrice, port 18
HEADER = 7                          # type, index u16, largeur, hauteur, première ligne, lignes


def score(image):
    """(utilisable, note) : note = contraste (écart-type de la luminance) +
    2 × détails (moyenne des contours). Inutilisable : noire, blanche ou
    presque unie."""
    from PIL import ImageFilter, ImageStat
    gray = image.convert("L")
    if gray.width > 160:
        gray = gray.resize((160, max(1, gray.height * 160 // gray.width)))
    stat = ImageStat.Stat(gray)
    mean, stddev = stat.mean[0], stat.stddev[0]
    edges = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0]
    usable = DARK <= mean <= BRIGHT and stddev >= FLAT_STDDEV
    return usable, stddev + 2 * edges


def choose(images):
    """Index de la meilleure image (une utilisable d'abord), ou None."""
    best, best_key = None, None
    for index, image in enumerate(images):
        if image is None:
            continue
        usable, note = score(image)
        key = (usable, note)
        if best_key is None or key > best_key:
            best, best_key = index, key
    return best


def candidate_times(duration):
    if duration and duration > 2:
        return [round(duration * f, 2) for f in CANDIDATES]
    return [t for t in EARLY_TIMES if not duration or t < duration] or [0.0]


def pick_from_video(path, duration=None, log=lambda m: None):
    """Image Pillow (RGB) choisie dans la vidéo, ou None."""
    from .video import FORMATS, FileSource, VideoError
    images = []
    try:
        source = FileSource(path, FORMATS["320x240-16bits"], log, raw=True, threads=1)
    except (VideoError, OSError) as error:
        log(f"miniature : {os.path.basename(path)} illisible ({error})")
        return None
    try:
        for t in candidate_times(duration or source.duration):
            try:
                source.seek(t)
                frame = source.frame_at(t)
            except (VideoError, OSError):
                frame = None
            images.append(frame.convert("RGB") if frame is not None else None)
    finally:
        source.close()
    index = choose(images)
    return None if index is None else images[index]


def from_user(choice, path, duration=None, log=lambda m: None):
    """--miniature : un fichier image, ou un instant en secondes dans la
    vidéo."""
    from PIL import Image
    if choice is None:
        return pick_from_video(path, duration, log)
    if os.path.isfile(choice):
        with Image.open(choice) as image:
            return image.convert("RGB")
    try:
        at = float(choice.replace(",", "."))
    except ValueError:
        raise ValueError(f"--miniature : ni une image ni un instant en secondes ({choice})")
    from .video import FORMATS, FileSource
    source = FileSource(path, FORMATS["320x240-16bits"], log, raw=True, threads=1)
    try:
        source.seek(at)
        frame = source.frame_at(at)
    finally:
        source.close()
    if frame is None:
        raise ValueError(f"--miniature : pas d'image à {at:.1f} s")
    return frame.convert("RGB")


def fit(image, width, height):
    """Recadrée au centre au rapport width:height, puis réduite."""
    from PIL import Image
    w, h = image.size
    target = width / height
    if w / h > target:
        crop = int(h * target)
        image = image.crop(((w - crop) // 2, 0, (w - crop) // 2 + crop, h))
    elif w / h < target:
        crop = int(w / target)
        image = image.crop((0, (h - crop) // 2, w, (h - crop) // 2 + crop))
    return image.resize((width, height), Image.LANCZOS)


def to_png(image) -> bytes:
    out = io.BytesIO()
    fit(image, STORED_W, STORED_H).save(out, "PNG", optimize=True)
    return out.getvalue()


def from_png(data: bytes):
    from PIL import Image
    return Image.open(io.BytesIO(data)).convert("RGB")


def rgb565(image, width=THUMB_W, height=THUMB_H) -> bytes:
    """Pixels RGB565 petit-boutistes (comme les tuiles), ligne par ligne."""
    rgb = fit(image, width, height).convert("RGB").tobytes()
    out = bytearray(width * height * 2)
    for i in range(width * height):
        r, g, b = rgb[3 * i], rgb[3 * i + 1], rgb[3 * i + 2]
        value = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
        out[2 * i] = value & 0xFF
        out[2 * i + 1] = value >> 8
    return bytes(out)


def messages(index: int, pixels: bytes, width=THUMB_W, height=THUMB_H, mtu=512) -> list:
    """MINIATURE en morceaux de lignes entières qui tiennent dans le MTU ;
    pixels vides : un seul message « pas de miniature »."""
    if not pixels:
        return [bytes([THUMB]) + index.to_bytes(2, "little") + bytes([0, 0, 0, 0])]
    row_bytes = width * 2
    rows = max(1, min(height, (mtu - HEADER) // row_bytes))
    out = []
    for first in range(0, height, rows):
        count = min(rows, height - first)
        out.append(bytes([THUMB]) + index.to_bytes(2, "little") + bytes([width, height, first, count])
                   + pixels[first * row_bytes:(first + count) * row_bytes])
    return out


def cache_dir() -> str:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "pisim", "miniatures")


class Thumbnails:
    """Miniatures de la bibliothèque : section du .numv, sinon calculée une
    fois et gardée sur le disque. get(item) peut décoder la vidéo :
    à appeler hors de la boucle de service."""

    def __init__(self, folder=None, log=lambda m: None):
        self.folder = folder or cache_dir()
        self._log = log
        self._lock = threading.Lock()
        self.computed = 0

    def available(self, item) -> bool:
        """Annoncée dans ENTRÉE : .numv avec sa section, ou vidéo lisible."""
        if item.path.lower().endswith(".numv"):
            from . import numv
            return numv.SECTION_THUMB in numv.read_sections(item.path)
        return item.playable

    def _cache_path(self, path):
        stat = os.stat(path)
        key = f"{os.path.abspath(path)}|{stat.st_size}|{int(stat.st_mtime)}".encode()
        return os.path.join(self.folder, hashlib.sha1(key).hexdigest()[:20] + ".png")

    def png(self, item):
        """PNG de la miniature, ou None."""
        if item.path.lower().endswith(".numv"):
            from . import numv
            return numv.read_section(item.path, numv.SECTION_THUMB)
        if not item.playable:
            return None
        try:
            cached = self._cache_path(item.path)
        except OSError:
            return None
        if os.path.exists(cached):
            with open(cached, "rb") as f:
                return f.read()
        with self._lock:                # une vidéo décodée à la fois
            if os.path.exists(cached):
                with open(cached, "rb") as f:
                    return f.read()
            image = pick_from_video(item.path, item.duration, self._log)
            if image is None:
                return None
            data = to_png(image)
            self.computed += 1
            try:
                os.makedirs(self.folder, exist_ok=True)
                temporary = cached + ".tmp"
                with open(temporary, "wb") as f:
                    f.write(data)
                os.replace(temporary, cached)
            except OSError:
                pass
            return data

    def pixels(self, item) -> bytes:
        data = self.png(item)
        if not data:
            return b""
        try:
            return rgb565(from_png(data))
        except Exception:
            return b""

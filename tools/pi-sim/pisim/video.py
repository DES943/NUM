"""Vidéo vers la calculatrice (app Vidéo), canal 3, port 17 (§8.6).

pi-sim découpe chaque image en tuiles et les envoie aussi vite que la liaison
les prend (au plus --fps images par seconde) ; la calculatrice les dessine
directement à l'écran. DÉBUT et FIN passent par le canal 2 (confirmés) ; à la
FIN, la calculatrice renvoie son BILAN, affiché à côté des chiffres de
pi-sim.

Formats :
- 320x240-16bits : RGB565, tuiles de 32 × 15 compressées en LZ4 (coupées en
  deux tuiles brutes de 16 × 15, 480 octets, si elles ne tiennent pas) ;
- 160x120-16bits : la même chose, agrandi ×2 par la calculatrice ;
- 160x120-palette : palette fixe de 256 couleurs (cube 6 × 7 × 6 et 4 gris),
  agrandi ×2, tuiles de 32 × 30 compressées en LZ4 (coupées en deux tuiles de
  32 × 15 si elles ne tiennent pas) ;
- 320x240-palette : la même chose, sans agrandissement.
Une tuile tient en 500 octets : 4 trames remplissent une écriture USB.

Sources :
- `stream` : mire générée (barres fixes, dégradé qui défile, compteur), sans
  aucun paquet ;
- `video FICHIER` : GIF, PNG animé ou dossier d'images (Pillow), vidéo (PyAV,
  sinon ffmpeg s'il est installé), fichier .numv préparé (numv.py, sans
  décodeur).

Pendant la lecture, la calculatrice envoie PAUSE, REPRENDRE, AVANCE, VITESSE et STOP
sur le port du catalogue (§8.7) ; pi-sim répond par des POSITION.
"""

import math
import os
import re
import sys
import shutil
import subprocess
import time
import unicodedata
from collections import deque

from .frame import DEFAULT_MTU
from .meter import show_mb

PORT_VIDEO = 17
TILE = 0x01
TILE_BATCH = 0x02               # LOT DE TUILES : (longueur u16 + TUILE)… dans une trame (MTU > 512)
BATCH_MIN_MTU = 1024            # en dessous (ancienne calculatrice, sans-fil) : une tuile par trame
START = 0x10
END = 0x11
SUMMARY_REQUEST = 0x13          # BILAN ? : la calculatrice renvoie son dernier BILAN
SUMMARY = 0x90
KEYFRAME = 0x91
TILE_HEADER = 12
MAX_TILE_PAYLOAD = 500
MAX_TILE_DATA = MAX_TILE_PAYLOAD - TILE_HEADER
SCALE2 = 0x40
LAST_OF_IMAGE = 0x80
RGB565, INDEXED, INDEXED_LZ4, RGB565_LZ4, YUV420, YUV420_LZ4 = 0, 1, 2, 3, 4, 5
CODING_MASK = 0x0F
SUMMARY_SIZE = 45                 # 33 avant les images sautées et les temps de calcul
END_REASONS = {0: "fin de la vidéo", 1: "arrêtée (Retour)", 2: "app quittée", 3: "liaison fermée"}

# Catalogue (§8.7), canal 2
PORT_CATALOG = 18
LIST, PLAY, PAUSE, RESUME, SEEK, STOP = 0x20, 0x21, 0x22, 0x23, 0x24, 0x25
SPEED = 0x26                    # VITESSE + pourcentage u16 (100, 200 : OK tenu sur la calculatrice)
VOLUME = 0x27                   # VOLUME + volume u8 (%) + muet u8 (+ et − pendant la lecture)
ENTRY, LIST_END, POSITION, ERROR = 0xA0, 0xA1, 0xA2, 0xA3
POSITION_PERIOD = 1.0           # POSITION toutes les secondes pendant la lecture
PALETTE = 0x12                  # Pi -> calculatrice, canal 2, port 17 : couleurs de la palette
PREPARATION = 0xA4              # Pi -> calculatrice, port 18 : conversion en cours, la lecture attend
USAGE = 0xA5                    # Pi -> calculatrice, port 18 : charge de pi-sim (CONSO)
SOUND = 0xA7                    # Pi -> calculatrice, port 18 : SON + état u8 + texte (« sans son » et pourquoi)
SOUND_OFF, SOUND_ON, SOUND_WAIT = 0, 1, 2
PREPARE_BUFFER = 3.0            # s converties d'avance avant de lire (convert.BUFFER_SECONDS)
PREPARATION_PERIOD = 0.25       # s entre deux PRÉPARATION
USAGE_PERIOD = 0.5              # s entre deux CONSO
UPLOAD_QUEUE = 64               # trames en attente côté pi-sim (USB : un lot bulk part pendant que le suivant se prépare)
# File de la liaison pendant une lecture, en octets : de quoi remplir deux
# écritures bulk de 64 Ko (link_usb.BULK_BATCH) sans trou ; sans fil, la
# fenêtre de crédits du Pi (flow_window) borne en plus le nombre de trames
LINK_QUEUE_BYTES = 128 * 1024
MAX_STRIDE = 10                 # temps réel : une image sur 10 au moins
STRIDE_STEP = 0.125             # paliers de l'écart entre deux images envoyées (en images de la source)
STRIDE_DOWN_PERIOD = 0.5        # s au moins entre deux baisses de l'écart
FIN_ACK_TIMEOUT = 3.0           # s : confirmation de la FIN (et de ce qui la précède sur le canal 2)
SUMMARY_TIMEOUT = 6.0           # s : BILAN après la FIN confirmée
SUMMARY_ASK_AFTER = 1.0         # s : puis BILAN ? toutes les secondes (firmware récent)
COST_WINDOW = 1.0               # s : le coût d'une image est la moyenne de la dernière seconde
# (une image clé ou un à-coup du système ne fait pas monter l'écart à lui seul)
STRIDE_DOWN_MARGIN = 1.08       # l'écart baisse quand le coût moyen laisse 8 % de marge
# (15 % bloquait l'écart à 1,125-1,25 pour un coût de 29 à 31 ms sur 33 : 24 i/s
# au lieu de 30 ; la montée garde 5 %, la moyenne sur 1 s évite les allers-retours)
# Adaptation au débit : d'abord moins d'images par seconde, par paliers fins
# (une sur 1,125, 1,25… : l'écart suit le coût mesuré d'une image), jusqu'à
# ADAPT_MIN_FPS ; ensuite la qualité baisse : les
# tuiles qui ont changé de moins que QUALITY_STEPS[niveau] (écart 0-255
# mesuré à la conversion) attendent, 2 s au plus (NumvTiles.min_change).
ADAPT_MIN_FPS = 7.5
QUALITY_STEPS = (0, 4, 8, 16, 32, 64)
REFRESH_SHARE = 30              # --delta : 1/30 des tuiles inchangées renvoyées à chaque image



def _interactive() -> bool:
    """Sortie dans un terminal (ligne de progression réécrite avec \\r) ?"""
    try:
        return sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False

def stride_for(ratio: float, margin: float = 1.05) -> float:
    """Écart (en images de la source) entre deux images envoyées quand une
    image coûte « ratio » durées d'image : arrondi au palier supérieur, avec
    5 % de marge, entre 1 et MAX_STRIDE."""
    steps = math.ceil(ratio * margin / STRIDE_STEP - 1e-9)
    return min(float(MAX_STRIDE), max(1.0, steps * STRIDE_STEP))


def new_stages() -> dict:
    """Temps passé par étape de l'envoi, en secondes cumulées : source
    (tuiles de l'image : lecture du cache, du .numv ou conversion en
    direct), palette, link (attente de place dans la file de la liaison),
    send (envoi des tuiles, palette et attente comprises), pump (service
    de la liaison), idle (attente de l'instant de l'image suivante) ; late :
    retard cumulé au moment d'envoyer ; resets : reprises après trop de
    retard (images sautées d'un coup, hors écart régulier)."""
    return {"images": 0, "source": 0.0, "palette": 0.0, "link": 0.0, "send": 0.0, "pump": 0.0,
            "idle": 0.0, "late": 0.0, "late_max": 0.0, "resets": 0}


def stage_report(stages) -> dict:
    """Les étapes en ms par image envoyée (late_max en ms, resets en nombre)."""
    count = max(1, stages["images"])
    report = {key: stages[key] * 1000 / count for key in ("source", "palette", "link", "send", "pump", "idle", "late")}
    report["late_max"] = stages["late_max"] * 1000
    report["resets"] = stages["resets"]
    report["images"] = stages["images"]
    return report


def stage_text(report) -> str:
    """« source 0.4 ms, envoi 1.2 (liaison 0.0, palette 0.0), service 0.3,
    libre 31.0 ; retard 2.1 ms (max 40), 0 reprise » : où passe le temps
    de pi-sim, par image envoyée."""
    if not report or not report.get("images"):
        return ""
    resets = report["resets"]
    return (f"source {report['source']:.1f} ms, envoi {report['send']:.1f} (liaison {report['link']:.1f}, "
            f"palette {report['palette']:.1f}), service {report['pump']:.1f}, libre {report['idle']:.1f} ; "
            f"retard {report['late']:.1f} ms (max {report['late_max']:.0f}), "
            f"{resets} reprise{'s' if resets > 1 else ''}")


def stride_text(stride) -> str:
    """« 2 », « 1,375 » : l'écart affiché à la française"""
    return f"{float(stride):g}".replace(".", ",")


class Format:
    def __init__(self, code, name, width, height, scale, bpp, tile, lz4, yuv=False):
        self.code, self.name = code, name
        self.width, self.height, self.scale = width, height, scale
        self.bpp = bpp                  # octets par pixel : 2 (RGB565), 1 (index), 0 (YUV 4:2:0, plans)
        self.tile = tile                # (largeur, hauteur)
        self.lz4 = lz4
        self.yuv = yuv                  # Y plein, Cb et Cr à demi-résolution : 1,5 octet par pixel

    @property
    def frame_size(self) -> int:
        pixels = self.width * self.height
        return pixels + pixels // 2 if self.yuv else pixels * self.bpp


FORMATS = {
    "320x240-16bits": Format(0, "320x240-16bits", 320, 240, 1, 2, (32, 15), True),
    "160x120-16bits": Format(1, "160x120-16bits", 160, 120, 2, 2, (32, 15), True),
    "160x120-palette": Format(2, "160x120-palette", 160, 120, 2, 1, (32, 30), True),
    "320x240-palette": Format(3, "320x240-palette", 320, 240, 1, 1, (32, 30), True),
    "160x120-yuv420": Format(4, "160x120-yuv420", 160, 120, 2, 0, (32, 16), True, yuv=True),
    "320x240-yuv420": Format(5, "320x240-yuv420", 320, 240, 1, 0, (32, 16), True, yuv=True),
}
FORMAT_NAMES = {f.code: f.name for f in FORMATS.values()}
FORMAT_BY_CODE = {f.code: f for f in FORMATS.values()}
DEFAULT_FORMAT = "160x120-palette"


def format_from_name(name: str):
    """Format écrit dans un nom de fichier (« film-320x240-256c.gif »,
    « film-160x120-16bits.png »…), ou None."""
    match = re.search(r"(160x120|320x240)[-_ ]?(256c|palette|16bits|16b|yuv420|yuv)", name.lower())
    if match is None:
        return None
    kind = {"256c": "palette", "palette": "palette", "yuv420": "yuv420", "yuv": "yuv420"}.get(match.group(2), "16bits")
    return f"{match.group(1)}-{kind}"


# --- Couleurs ---

def palette():
    """Les 256 couleurs de la palette fixe (comme Video::PaletteColor)."""
    colors = []
    for index in range(252):
        r, g, b = index // 42, (index // 6) % 7, index % 6
        colors.append((r * 255 // 5, g * 255 // 6, b * 255 // 5))
    for gray in (0x24, 0x49, 0xB6, 0xDB):
        colors.append((gray, gray, gray))
    return colors


def nearest_index(r, g, b) -> int:
    """Index du cube le plus proche (sans tramage)."""
    return 42 * round(r * 5 / 255) + 6 * round(g * 6 / 255) + round(b * 5 / 255)


def rgb565(r, g, b) -> bytes:
    value = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
    return value.to_bytes(2, "little")


# --- Tuiles ---

def tile_payload(image, serial, x, y, width, height, coding, data) -> bytes:
    return (bytes([TILE]) + (image & 0xFFFF).to_bytes(2, "little")
            + (serial & 0xFFFF).to_bytes(2, "little")
            + x.to_bytes(2, "little") + y.to_bytes(2, "little")
            + bytes([width, height, coding]) + data)


def rgb_to_yuv420(image, Image=None):
    """Image Pillow RGB (à la taille du format) -> plans Y, Cb, Cr (JPEG,
    pleine échelle ; chrominance moyennée sur 2 × 2)."""
    Image = Image or _pil()
    y, cb, cr = image.convert("YCbCr").split()
    half = (image.width // 2, image.height // 2)
    return y.tobytes() + cb.resize(half, Image.BOX).tobytes() + cr.resize(half, Image.BOX).tobytes()


def yuv420_to_rgb(frame: bytes, width: int, height: int):
    """Plans Y, Cb, Cr -> image Pillow RGB (chrominance répétée 2 × 2,
    comme la calculatrice)."""
    Image = _pil()
    pixels, quarter = width * height, (width // 2) * (height // 2)
    half = (width // 2, height // 2)
    y = Image.frombytes("L", (width, height), bytes(frame[:pixels]))
    cb = Image.frombytes("L", half, bytes(frame[pixels:pixels + quarter])).resize((width, height), Image.NEAREST)
    cr = Image.frombytes("L", half, bytes(frame[pixels + quarter:pixels + 2 * quarter])).resize((width, height), Image.NEAREST)
    return Image.merge("YCbCr", (y, cb, cr)).convert("RGB")


def _lz4():
    try:
        import lz4.block
        return lz4.block
    except ImportError:
        return None


# LZ4 HC niveau 9 : même décompression ; 12 ne gagne que 0,5 % d'octets
# pour deux fois plus de CPU (film 320x240 : 18,6 contre 18,5 Ko par image)
LZ4_HC_LEVEL = 9


class Tiler:
    """Découpe des images (octets, ligne par ligne) en tuiles numérotées.

    tolerance : avec delta, une tuile changée dont l'écart moyen (0-255 par
    canal ; luminance en YUV) avec ce que montre la calculatrice reste sous
    ce seuil n'est pas renvoyée. La référence est la dernière version
    envoyée de chaque tuile, pas l'image d'avant : l'écart ne s'accumule
    pas. measure : calcule cet écart pour chaque tuile envoyée (scores),
    pour que la lecture puisse laisser de côté les petits changements si
    la liaison ne suit pas. hc : LZ4 HC (plus lent ici, même vitesse sur la
    calculatrice)."""

    def __init__(self, fmt: Format, delta=False, refresh=True, tolerance=0.0, measure=False, hc=False,
                 engine=None):
        self.fmt = fmt
        self.delta = delta
        self.refresh = refresh          # renouvellement tournant (--delta en direct)
        self.tolerance = max(0.0, tolerance)
        self.measure = bool(delta and (measure or self.tolerance > 0))
        self.hc = hc
        self.image = 0
        self.serial = 0
        self.scores = []                # écart de chaque tuile de la dernière image (0-255, entier)
        self._sent = {}                 # (x, y) -> données de la dernière tuile envoyée
        self._refresh = 0
        self._keyframe = True
        self._lz4 = _lz4() if fmt.lz4 else None
        self._reference = None          # image Pillow (ou octets, moteur natif/numpy) : ce que montre la calculatrice
        self._palette_rgb = (None, None)
        self._palette_raw = (None, None)
        self._positions = [(x, y) for y in range(0, fmt.height, fmt.tile[1])
                           for x in range(0, fmt.width, fmt.tile[0])]
        self._sent_frame = None         # natif : copie de ce qui a été envoyé, tuile par tuile
        self._known = None              # natif : 1 par tuile déjà envoyée
        # Moteur (pisim.native) : None = Pillow, comme avant ; même sortie
        from . import native
        self._engine = native.engine(engine)
        tw, th = fmt.tile
        self._block = (max(1, tw // 4), th // next((d for d in (3, 4, 5, 2) if th % d == 0), 1))
        if self._engine is not None and (fmt.width % self._block[0] or fmt.height % self._block[1]):
            self._engine = None         # blocs qui ne pavent pas l'image : Pillow
        self._kind = 2 if fmt.yuv else (0 if fmt.bpp == 2 else 1)
        self._bands = 1 if fmt.yuv else 3
        self._native_lz4 = self._engine is not None and self._engine.lz4_ok

    @property
    def engine_name(self) -> str:
        return "python" if self._engine is None else self._engine.name

    def request_keyframe(self) -> None:
        self._keyframe = True

    def _compress(self, raw):
        if self._native_lz4:
            return self._engine.compress(raw, LZ4_HC_LEVEL if self.hc else 0)
        if self.hc:
            return self._lz4.compress(raw, store_size=False, mode="high_compression", compression=LZ4_HC_LEVEL)
        return self._lz4.compress(raw, store_size=False)

    def _picture(self, frame):
        """L'image à comparer, pour Pillow : RGB, ou la luminance en YUV."""
        Image = _pil()
        size = (self.fmt.width, self.fmt.height)
        if self.fmt.yuv:
            return Image.frombytes("L", size, bytes(frame[:size[0] * size[1]]))
        if self.fmt.bpp == 2:
            return Image.frombytes("RGB", size, bytes(frame), "raw", "BGR;16")
        colors = getattr(frame, "palette", None) or fixed_palette565()
        if self._palette_rgb[0] is not colors:
            self._palette_rgb = (colors, b"".join(bytes(rgb_from_565(c)) for c in colors))
        image = Image.frombytes("P", size, bytes(frame))
        image.putpalette(self._palette_rgb[1])
        return image.convert("RGB")

    def _differences(self, picture):
        """Écart de chaque tuile avec la référence, ligne par ligne : le plus
        fort des écarts moyens de ses blocs (8 × 5 pixels en 32 × 15), pour
        qu'un petit objet qui change ne se noie pas dans la tuile (Pillow :
        différence, puis réduction d'un bloc à un pixel)."""
        from PIL import ImageChops
        tw, th = self.fmt.tile
        cw = max(1, tw // 4)
        rows = next((d for d in (3, 4, 5, 2) if th % d == 0), 1)
        ch = th // rows
        grid = ImageChops.difference(picture, self._reference).reduce((cw, ch))
        bands = len(grid.getbands())
        data = grid.tobytes()
        width = grid.width
        cells = list(data) if bands == 1 else \
            [sum(data[i:i + bands]) / bands for i in range(0, len(data), bands)]
        per_row, per_column = tw // cw, rows
        columns = -(-self.fmt.width // tw)
        lines = -(-self.fmt.height // th)
        scores = []
        for ty in range(lines):
            for tx in range(columns):
                best = 0
                for cy in range(ty * per_column, min((ty + 1) * per_column, grid.height)):
                    start = cy * width + tx * per_row
                    row = cells[start:min(start + per_row, (cy + 1) * width)]
                    if row:
                        best = max(best, max(row))
                scores.append(best)
        return scores, columns

    def _palette_bytes(self, frame) -> bytes:
        """Palette RGB888 (768 octets) des images en couleurs indexées."""
        colors = getattr(frame, "palette", None) or fixed_palette565()
        if self._palette_raw[0] is not colors:
            table = b"".join(bytes(rgb_from_565(c)) for c in colors)
            self._palette_raw = (colors, table + bytes(768 - len(table)) if len(table) < 768 else table[:768])
        return self._palette_raw[1]

    def _measure_fast(self, frame):
        """(image à comparer, écarts par tuile ou None) avec le moteur."""
        fmt = self.fmt
        palette = self._palette_bytes(frame) if self._kind == 1 else None
        if self._reference is None:
            return self._engine.picture(frame, self._kind, fmt.width, fmt.height, palette), None
        picture, sums = self._engine.scores(frame, self._kind, fmt.width, fmt.height, fmt.tile, self._block,
                                            palette, self._reference)
        if self._bands == 1:
            return picture, sums
        return picture, [s / self._bands for s in sums]

    def _raw(self, frame, x, y, w, h) -> bytes:
        if self._engine is not None and self._engine.name == "natif":
            return self._engine.raw(frame, self._kind, self.fmt.bpp, self.fmt.width, self.fmt.height, x, y, w, h)
        if self.fmt.yuv:
            width, height = self.fmt.width, self.fmt.height
            half = width // 2
            parts = [frame[(y + r) * width + x:(y + r) * width + x + w] for r in range(h)]
            for plane in (width * height, width * height + half * (height // 2)):
                parts += [frame[plane + (y // 2 + r) * half + x // 2:plane + (y // 2 + r) * half + (x + w) // 2]
                          for r in range(h // 2)]
            return b"".join(parts)
        stride, bpp = self.fmt.width * self.fmt.bpp, self.fmt.bpp
        return b"".join(frame[(y + r) * stride + x * bpp:(y + r) * stride + (x + w) * bpp]
                        for r in range(h))

    def _encode(self, x, y, w, h, raw):
        """[(x, y, w, h, codage, données)] : une tuile, ou deux moitiés."""
        scale = SCALE2 if self.fmt.scale == 2 else 0
        if self.fmt.yuv:
            if self._lz4 is not None:
                packed = self._compress(raw)
                if len(packed) <= MAX_TILE_DATA and len(packed) < len(raw):
                    return [(x, y, w, h, YUV420_LZ4 | scale, packed)]
            if len(raw) <= MAX_TILE_DATA:
                return [(x, y, w, h, YUV420 | scale, raw)]
            # Deux moitiés gauche et droite, brutes (16 × 16 : 384 octets)
            half = w // 2
            return (self._encode(x, y, half, h, self._raw(self._frame, x, y, half, h))
                    + self._encode(x + half, y, w - half, h, self._raw(self._frame, x + half, y, w - half, h)))
        if self.fmt.bpp == 2:
            if self._lz4 is not None:
                packed = self._compress(raw)
                if len(packed) <= MAX_TILE_DATA and len(packed) < len(raw):
                    return [(x, y, w, h, RGB565_LZ4 | scale, packed)]
            if len(raw) <= MAX_TILE_DATA:
                return [(x, y, w, h, RGB565 | scale, raw)]
            # Deux moitiés gauche et droite, brutes (16 × 15 : 480 octets)
            half = w // 2
            left = b"".join(raw[r * w * 2:r * w * 2 + half * 2] for r in range(h))
            right = b"".join(raw[r * w * 2 + half * 2:(r + 1) * w * 2] for r in range(h))
            return [(x, y, half, h, RGB565 | scale, left), (x + half, y, w - half, h, RGB565 | scale, right)]
        if self._lz4 is not None:
            packed = self._compress(raw)
            if len(packed) <= MAX_TILE_DATA and len(packed) < len(raw):
                return [(x, y, w, h, INDEXED_LZ4 | scale, packed)]
        if len(raw) <= MAX_TILE_DATA:
            return [(x, y, w, h, INDEXED | scale, raw)]
        half = h // 2
        return (self._encode(x, y, w, half, raw[:w * half])
                + self._encode(x, y + half, w, h - half, raw[w * half:]))

    def _tiles_native(self, frame):
        """Comme tiles(), avec le module natif : détection des tuiles
        changées, écarts, extraction et mises à jour en trois appels par
        image (même sortie, tests/test_native.py)."""
        fmt, eng = self.fmt, self._engine
        tw, th = fmt.tile
        positions = self._positions
        count = len(positions)
        refresh_count = max(1, count // REFRESH_SHARE)
        picture = grid = None
        if self.measure:
            picture, grid = self._measure_fast(frame)
        if self._sent_frame is None or len(self._sent_frame) != len(frame):
            self._sent_frame = bytearray(len(frame))
            self._known = bytearray(count)
        flags = eng.changed(frame, self._sent_frame, self._known, self._kind, fmt.bpp, fmt.width, fmt.height,
                            fmt.tile)
        everything = not self.delta or self._keyframe
        tolerance = self.tolerance
        chosen, scores = [], []
        for index in range(count):
            changed = flags[index]
            score = 255 if grid is None else grid[index]
            if changed and grid is not None and score <= tolerance:
                changed = False
            rolling = self.refresh and (index - self._refresh) % count < refresh_count
            if everything or changed or rolling:
                chosen.append(index)
                scores.append(score)
        reference = self._reference if picture is not None else None
        if not chosen:                  # rien n'a changé : une tuile quand même
            chosen, scores = [0], [0]
        raws = eng.commit(frame, self._sent_frame, self._known, picture if reference is not None else None,
                          reference, self._bands, self._kind, fmt.bpp, fmt.width, fmt.height, fmt.tile, chosen)
        if picture is not None and self._reference is None:
            self._reference = picture
        self._refresh = (self._refresh + refresh_count) % count
        self._keyframe = False
        self._frame = frame
        encoded = []
        self.scores = []
        for index, raw, score in zip(chosen, raws, scores):
            x, y = positions[index]
            w, h = min(tw, fmt.width - x), min(th, fmt.height - y)
            pieces = self._encode(x, y, w, h, raw)
            encoded.extend(pieces)
            self.scores.extend([min(255, int(math.ceil(score)))] * len(pieces))
        return self._payloads(encoded)

    def _payloads(self, encoded):
        payloads = []
        for i, (x, y, w, h, coding, data) in enumerate(encoded):
            if i == len(encoded) - 1:
                coding |= LAST_OF_IMAGE
            payloads.append(tile_payload(self.image, self.serial, x, y, w, h, coding, data))
            self.serial = (self.serial + 1) & 0xFFFF
        self.image = (self.image + 1) & 0xFFFF
        return payloads

    def tiles(self, frame: bytes):
        """Charges utiles des tuiles d'une image (la dernière marquée)."""
        if self._engine is not None and self._engine.name == "natif":
            return self._tiles_native(frame)
        tw, th = self.fmt.tile
        self._frame = frame
        chosen = []
        positions = [(x, y) for y in range(0, self.fmt.height, th)
                     for x in range(0, self.fmt.width, tw)]
        refresh_count = max(1, len(positions) // REFRESH_SHARE)
        picture = grid = None
        fast = self._engine is not None
        columns = -(-self.fmt.width // tw)
        if self.measure:
            if fast:
                picture, grid = self._measure_fast(frame)
            else:
                picture = self._picture(frame)
                if self._reference is not None:
                    grid, columns = self._differences(picture)
        for index, (x, y) in enumerate(positions):
            w, h = min(tw, self.fmt.width - x), min(th, self.fmt.height - y)
            raw = self._raw(frame, x, y, w, h)
            changed = self._sent.get((x, y)) != raw
            score = 255 if grid is None else grid[(y // th) * columns + x // tw]
            if changed and grid is not None and score <= self.tolerance:
                changed = False         # presque pareil : la calculatrice garde la sienne
            # Renouvellement tournant : répare peu à peu une tuile perdue
            rolling = self.refresh and (index - self._refresh) % len(positions) < refresh_count
            if not self.delta or self._keyframe or changed or rolling:
                self._sent[(x, y)] = raw
                chosen.append((x, y, w, h, raw, score))
                if picture is not None and self._reference is not None:
                    if fast:
                        self._engine.copy_box(picture, self._reference, self.fmt.width, self._bands, x, y, w, h)
                    else:
                        box = (x, y, x + w, y + h)
                        self._reference.paste(picture.crop(box), box)
        if picture is not None and self._reference is None:
            self._reference = picture
        self._refresh = (self._refresh + refresh_count) % len(positions)
        self._keyframe = False
        if not chosen:                  # rien n'a changé : une tuile quand même
            x, y = positions[0]
            w, h = min(tw, self.fmt.width), min(th, self.fmt.height)
            raw = self._raw(frame, x, y, w, h)
            chosen.append((x, y, w, h, raw, 0))
            self._sent[(x, y)] = raw
            if picture is not None and self._reference is not picture:
                if fast:
                    self._engine.copy_box(picture, self._reference, self.fmt.width, self._bands, x, y, w, h)
                else:
                    self._reference.paste(picture.crop((x, y, x + w, y + h)), (x, y))
        encoded = []
        self.scores = []
        for x, y, w, h, raw, score in chosen:
            pieces = self._encode(x, y, w, h, raw)
            encoded.extend(pieces)
            self.scores.extend([min(255, int(math.ceil(score)))] * len(pieces))
        return self._payloads(encoded)


# --- Sources d'images ---

_DIGITS = {
    "0": ["111", "101", "101", "101", "111"], "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"], "3": ["111", "001", "111", "001", "111"],
    "4": ["101", "101", "111", "001", "001"], "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"], "7": ["111", "001", "010", "010", "010"],
    "8": ["111", "101", "111", "101", "111"], "9": ["111", "101", "111", "001", "111"],
}


def _hue(position, count):
    """Couleur vive n° position sur count (tour de la roue des couleurs)."""
    h = 6 * position / count
    i, f = int(h) % 6, h - int(h)
    v, q, t = 255, int(255 * (1 - f)), int(255 * f)
    return [(v, t, 0), (q, v, 0), (0, v, t), (0, q, v), (t, 0, v), (v, 0, q)][i]


class TestPattern:
    """Mire : barres fixes en haut (les tuiles ne changent pas : --delta les
    économise), dégradé qui défile en bas, compteur d'images au milieu. Tout
    est produit directement au format de la calculatrice."""

    CYCLE = 64
    __test__ = False                    # pas une classe de test pour pytest

    def __init__(self, fmt: Format):
        self.fmt = fmt
        self.name = "mire"
        self._bpp = 3 if fmt.yuv else fmt.bpp   # YUV : mire en RGB, convertie ensuite
        encode = self._encoder()
        self._white, self._black = encode(255, 255, 255), encode(0, 0, 0)
        cycle = b"".join(encode(*_hue(i, self.CYCLE)) for i in range(self.CYCLE))
        repeats = fmt.width // self.CYCLE + 2
        self._long = cycle * repeats
        bars = [(192, 192, 192), (192, 192, 0), (0, 192, 192), (0, 192, 0),
                (192, 0, 192), (192, 0, 0), (0, 0, 192)]
        row = b"".join(encode(*bars[x * len(bars) // fmt.width]) for x in range(fmt.width))
        self._bars_height = fmt.height * 2 // 3
        self._bars = row * self._bars_height
        self.frame_number = 0

    def _encoder(self):
        if self.fmt.yuv:
            return lambda r, g, b: bytes((r, g, b))
        if self.fmt.bpp == 2:
            return rgb565
        return lambda r, g, b: bytes([nearest_index(r, g, b)])

    def next_frame(self):
        fmt, bpp = self.fmt, self._bpp
        image = bytearray(self._bars)
        offset = (3 * self.frame_number) % self.CYCLE
        for y in range(self._bars_height, fmt.height):
            start = ((offset + y // 2) % self.CYCLE) * bpp
            image += self._long[start:start + fmt.width * bpp]
        self._draw_counter(image)
        self.frame_number += 1
        if fmt.yuv:
            Image = _pil()
            if Image is None:
                raise VideoError("Pillow manque pour la mire en YUV : python -m pip install pillow")
            return rgb_to_yuv420(Image.frombytes("RGB", (fmt.width, fmt.height), bytes(image)), Image)
        return bytes(image)

    def _draw_counter(self, image):
        fmt, bpp = self.fmt, self._bpp
        text = f"{self.frame_number:05d}"
        cell = max(2, fmt.height // 40)          # taille d'un « pixel » des chiffres
        box_w, box_h = (4 * len(text) + 1) * cell, 7 * cell
        x0, y0 = (fmt.width - box_w) // 2, self._bars_height // 2 - box_h // 2
        stride = fmt.width * bpp
        for y in range(box_h):
            row = y0 + y
            image[row * stride + x0 * bpp:row * stride + (x0 + box_w) * bpp] = self._black * box_w
        for k, char in enumerate(text):
            for gy, line in enumerate(_DIGITS[char]):
                for gx, bit in enumerate(line):
                    if bit == "1":
                        x = x0 + (1 + 4 * k + gx) * cell
                        for dy in range(cell):
                            row = y0 + (1 + gy) * cell + dy
                            image[row * stride + x * bpp:row * stride + (x + cell) * bpp] = self._white * cell


def _pil():
    try:
        from PIL import Image, GifImagePlugin
    except ImportError:
        return None
    # Les images d'un GIF restent en palette (mode « P ») tant que la palette
    # ne change pas : index et couleurs repris tels quels (PilConverter)
    strategy = getattr(GifImagePlugin, "LoadingStrategy", None)
    if strategy is not None:
        GifImagePlugin.LOADING_STRATEGY = strategy.RGB_AFTER_DIFFERENT_PALETTE_ONLY
    return Image


_BAYER4 = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]
DITHER_AMPLITUDE = 40           # palette fixe : < 2 × 21, une couleur exacte de la palette reste exacte
LIGHT_DITHER_AMPLITUDE = 16     # palette adaptative : tramage léger
DITHERS = ("none", "bayer", "fs")
DEFAULT_DITHER = "bayer"
SCENE_THRESHOLD = 24            # écart moyen (0–255) des vignettes 16 × 12 : nouvelle scène
SCENE_MIN_FRAMES = 15           # images au moins entre deux palettes


def rgb565_value(r, g, b) -> int:
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def rgb_from_565(value: int):
    r, g, b = (value >> 11) & 0x1F, (value >> 5) & 0x3F, value & 0x1F
    return (r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)


FIXED_PALETTE = None            # tuple des 256 couleurs RGB565 de la palette fixe (calculée à la demande)


def fixed_palette565():
    global FIXED_PALETTE
    if FIXED_PALETTE is None:
        FIXED_PALETTE = tuple(rgb565_value(*c) for c in palette())
    return FIXED_PALETTE


def batch_tiles(payloads, mtu: int):
    """Regroupe des messages TUILE en LOTS (§8.6) d'au plus mtu octets, dans
    l'ordre. Avec un MTU de 512 (ancienne calculatrice), chaque tuile part
    seule, comme avant."""
    if mtu < BATCH_MIN_MTU:
        return [bytes(p) for p in payloads]
    batches, current = [], bytearray()
    for payload in payloads:
        size = 2 + len(payload)
        if current and len(current) + size > mtu:
            batches.append(bytes(current))
            current = bytearray()
        if not current:
            current.append(TILE_BATCH)
        current += len(payload).to_bytes(2, "little")
        current += payload
    if current:
        batches.append(bytes(current))
    return batches


def palette_messages(colors) -> list:
    """Messages PALETTE (§8.6) : 100 couleurs RGB565 au plus par message."""
    messages = []
    for first in range(0, 256, 100):
        chunk = colors[first:first + 100]
        messages.append(bytes([PALETTE, first, len(chunk)])
                        + b"".join(c.to_bytes(2, "little") for c in chunk))
    return messages


class Frame(bytes):
    """Image au format de la calculatrice ; palette : les 256 couleurs
    RGB565 de ses index (tuple ; le même objet tant qu'elle ne change pas),
    ou None (16 bits, ou palette fixe)."""
    palette = None


def _frame(data: bytes, palette=None) -> Frame:
    frame = Frame(data)
    frame.palette = palette
    return frame


class PilConverter:
    """Image Pillow -> octets au format de la calculatrice.

    Formats palette (§8.6, PALETTE) :
    - source déjà en palette (GIF) : ses index et sa palette sont repris tels
      quels, sans requantifier ni retramer ;
    - autres sources : palette adaptative, calculée sur l'image au début et
      à chaque changement de scène (vignettes 16 × 12 qui changent beaucoup),
      puis chaque image y est ramenée avec un tramage léger (--dither) :
      bayer (ordonné, stable d'une image à l'autre : les tuiles inchangées
      le restent), none, ou fs (Floyd-Steinberg : plus fin, mais le moindre
      changement se propage et le delta n'économise plus rien) ;
    - adaptive=False : l'ancienne palette fixe (cube 6 × 7 × 6), tramage
      ordonné fort ; sert aux comparaisons (video --check --capture)."""

    def __init__(self, fmt: Format, dither: str = DEFAULT_DITHER, adaptive: bool = True, raw: bool = False):
        if dither not in DITHERS:
            raise VideoError(f"tramage inconnu : {dither} (none, bayer ou fs)")
        self.fmt = fmt
        self.dither = dither
        self.adaptive = adaptive
        self.raw = raw                  # image Pillow RGB à la taille du format (captures)
        self.Image = _pil()
        if self.Image is None:
            raise VideoError("Pillow manque : python -m pip install pillow")
        self.palettes = 0               # palettes calculées ou reprises
        self.kind = None                # dernière image : "gif" (index repris) ou "adaptive"
        if fmt.bpp == 1:
            self._fixed = self.Image.new("P", (1, 1))
            self._fixed.putpalette([c for color in palette() for c in color])
            self._bayer_fixed = self._bayer_image(fmt.width, fmt.height, DITHER_AMPLITUDE)
            self._bayer_light = self._bayer_image(fmt.width, fmt.height, LIGHT_DITHER_AMPLITUDE)
            self._palette_image = None  # palette adaptative en cours (image « P » de 1 × 1)
            self._palette = None        # ses couleurs RGB565
            self._signature = None
            self._frames_since = 0
            self._source_palettes = {}  # palette d'un GIF (octets) -> tuple RGB565

    def _bayer_image(self, width, height, amplitude):
        Image = self.Image
        tile = Image.new("L", (4, 4))
        tile.putdata([int((v + 0.5) * amplitude / 16) for row in _BAYER4 for v in row])
        plane = Image.new("L", (width, height))
        for y in range(0, height, 4):
            for x in range(0, width, 4):
                plane.paste(tile, (x, y))
        return Image.merge("RGB", (plane, plane, plane))

    def convert(self, image) -> bytes:
        Image = self.Image
        if self.raw:
            image = image.convert("RGB")
            return image if image.size == (self.fmt.width, self.fmt.height) else _fit(
                image, self.fmt.width, self.fmt.height, Image)
        if self.fmt.bpp == 1 and self.adaptive and image.mode == "P":
            return self._from_palette_image(image)
        image = image.convert("RGB")
        if image.size != (self.fmt.width, self.fmt.height):
            image = _fit(image, self.fmt.width, self.fmt.height, Image)
        if self.fmt.yuv:
            return rgb_to_yuv420(image, Image)
        from PIL import ImageChops
        if self.fmt.bpp == 1:
            if not self.adaptive:
                image = ImageChops.add(image, self._bayer_fixed, 1.0, -(DITHER_AMPLITUDE // 2))
                return _frame(image.quantize(palette=self._fixed, dither=Image.Dither.NONE).tobytes())
            return self._adaptive(image)
        r, g, b = image.split()
        high = ImageChops.add(r.point(lambda v: v & 0xF8), g.point(lambda v: v >> 5))
        low = ImageChops.add(g.point(lambda v: (v << 3) & 0xE0), b.point(lambda v: v >> 3))
        return Image.merge("LA", (low, high)).tobytes()   # petit-boutiste

    def _from_palette_image(self, image) -> Frame:
        """GIF : index et palette repris tels quels."""
        Image = self.Image
        self.kind = "gif"
        raw = bytes(image.getpalette() or [])[:768].ljust(768, b"\0")
        colors = self._source_palettes.get(raw)
        if colors is None:
            colors = tuple(rgb565_value(raw[3 * i], raw[3 * i + 1], raw[3 * i + 2]) for i in range(256))
            self._source_palettes[raw] = colors
            self.palettes += 1
        if image.size != (self.fmt.width, self.fmt.height):
            # Agrandi ou réduit sans mélanger les index, bandes de l'index le plus sombre
            frame = image.copy()
            scale = min(self.fmt.width / frame.width, self.fmt.height / frame.height)
            size = (max(1, round(frame.width * scale)), max(1, round(frame.height * scale)))
            frame = frame.resize(size, Image.NEAREST)
            darkest = min(range(256), key=lambda i: sum(raw[3 * i:3 * i + 3]))
            canvas = Image.new("P", (self.fmt.width, self.fmt.height), darkest)
            canvas.paste(frame, ((self.fmt.width - size[0]) // 2, (self.fmt.height - size[1]) // 2))
            return _frame(canvas.tobytes(), colors)
        return _frame(image.tobytes(), colors)

    def _adaptive(self, image) -> Frame:
        Image = self.Image
        self.kind = "adaptive"
        signature = image.resize((16, 12), Image.BOX).tobytes()
        self._frames_since += 1
        if self._palette_image is None or (
                self._frames_since >= SCENE_MIN_FRAMES
                and sum(abs(a - b) for a, b in zip(signature, self._signature)) / len(signature) > SCENE_THRESHOLD):
            quantized = image.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
            raw = bytes(quantized.getpalette() or [])[:768]
            used = len(raw) // 3
            if used < 256:
                # Image de peu de couleurs : le reste de la palette reprend la
                # palette fixe, pour les couleurs qui apparaîtront ensuite
                fixed = palette()
                raw += bytes(c for i in range(256 - used)
                             for c in fixed[round(i * 255 / max(1, 255 - used))])
            self._palette_image = Image.new("P", (1, 1))
            self._palette_image.putpalette(raw)
            self._palette = tuple(rgb565_value(raw[3 * i], raw[3 * i + 1], raw[3 * i + 2]) for i in range(256))
            self._signature = signature
            self._frames_since = 0
            self.palettes += 1
        if self.dither == "bayer":
            from PIL import ImageChops
            image = ImageChops.add(image, self._bayer_light, 1.0, -(LIGHT_DITHER_AMPLITUDE // 2))
        dither = Image.Dither.FLOYDSTEINBERG if self.dither == "fs" else Image.Dither.NONE
        return _frame(image.quantize(palette=self._palette_image, dither=dither).tobytes(), self._palette)


def render(frame: bytes, fmt: Format, colors=None):
    """Ce que la calculatrice affiche (image RGB Pillow, 320 × 240) : pixels
    RGB565, ou index et palette (colors, sinon la palette fixe)."""
    Image = _pil()
    if fmt.yuv:
        image = yuv420_to_rgb(frame, fmt.width, fmt.height)
        if fmt.scale == 2:
            image = image.resize((fmt.width * 2, fmt.height * 2), Image.NEAREST)
        return image
    if fmt.bpp == 2:
        values = [frame[2 * i] | (frame[2 * i + 1] << 8) for i in range(fmt.width * fmt.height)]
        rgb = b"".join(bytes(rgb_from_565(v)) for v in values)
    else:
        table = [bytes(rgb_from_565(c)) for c in (colors or fixed_palette565())]
        rgb = b"".join(table[i] for i in frame)
    image = Image.frombytes("RGB", (fmt.width, fmt.height), rgb)
    if fmt.scale == 2:
        image = image.resize((fmt.width * 2, fmt.height * 2), Image.NEAREST)
    return image


def _fit(image, width, height, Image):
    """Redimensionne en gardant les proportions, bandes noires autour."""
    scale = min(width / image.width, height / image.height)
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    resized = image.resize(size, Image.BILINEAR)
    canvas = Image.new("RGB", (width, height))
    canvas.paste(resized, ((width - size[0]) // 2, (height - size[1]) // 2))
    return canvas


class VideoError(Exception):
    pass


class NoDecoderError(VideoError):
    """Vidéo, mais aucun décodeur utilisable ici (PyAV bloqué ou absent, pas
    de ffmpeg) : la bibliothèque la montre grisée."""


# --- Décodeurs ---

class Decoders:
    """Ce qui est disponible pour lire les fichiers, détecté une fois.

    PyAV peut être installé mais refusé au chargement (Windows : « DLL load
    failed… une stratégie de contrôle d'application a bloqué ce fichier ») :
    toute erreur à l'import le met de côté, avec la raison. Ordre : PyAV,
    puis ffmpeg (déjà installé), puis Pillow seul (GIF, PNG animés, dossiers
    d'images). Les .numv n'ont besoin d'aucun décodeur."""

    def __init__(self):
        self.av, self.av_error = None, None
        try:
            import av
            # Les modules chargés à la lecture (DLL bloquées sous Windows)
            import av.container  # noqa: F401
            import av.codec  # noqa: F401
            import av.video.frame  # noqa: F401
            import av.video.reformatter  # noqa: F401
            self.av = av
        except BaseException as error:          # ImportError, OSError, DLL bloquée…
            if isinstance(error, KeyboardInterrupt):
                raise
            self.av_error = f"{type(error).__name__}: {error}".strip()
        self.ffmpeg = shutil.which("ffmpeg")
        self.ffprobe = shutil.which("ffprobe")
        self.pillow = _pil()

    def av_failed(self, error) -> None:
        """PyAV importé, mais refusé à l'usage (Windows : une DLL chargée
        seulement au premier décodage) : on ne s'en sert plus."""
        if self.av is not None:
            self.av = None
            self.av_error = f"{type(error).__name__}: {error}".strip()

    def video_decoder(self) -> str:
        if self.av is not None:
            return "PyAV"
        if self.ffmpeg is not None:
            return "ffmpeg"
        return ""

    def describe(self) -> str:
        """Une ligne : quel décodeur sert, et pourquoi pas les autres."""
        parts = []
        if self.av is not None:
            parts.append("vidéos : PyAV")
        elif self.ffmpeg is not None:
            parts.append(f"vidéos : ffmpeg ({self.ffmpeg})")
        else:
            parts.append("vidéos : aucun décodeur (seulement GIF, PNG animés, dossiers d'images et .numv)")
        if self.av is None and self.av_error and "No module named" not in self.av_error:
            parts.append(f"PyAV indisponible ({_short(self.av_error)})")
        parts.append("images : Pillow" if self.pillow is not None else "images : Pillow manque")
        return " ; ".join(parts)


def _short(text: str, limit=90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


_decoders = None


def decoders() -> Decoders:
    global _decoders
    if _decoders is None:
        _decoders = Decoders()
    return _decoders


IMAGE_EXTENSIONS = (".gif", ".png", ".apng", ".jpg", ".jpeg", ".bmp", ".webp")
VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mpg", ".mpeg", ".wmv", ".flv")


def display_name(path: str) -> str:
    """Nom montré à la calculatrice : sans extension, décomposé (NFKD,
    comme les polices de la calculatrice)."""
    base = os.path.basename(path.rstrip("/\\"))
    stem, extension = os.path.splitext(base)
    if extension.lower() in IMAGE_EXTENSIONS + VIDEO_EXTENSIONS + (".numv",):
        base = stem
    return unicodedata.normalize("NFKD", base)


def _video_duration_ffmpeg(path: str):
    """Durée (s) d'après ffprobe, ou la sortie de ffmpeg -i ; None sinon."""
    d = decoders()
    try:
        if d.ffprobe:
            out = subprocess.run([d.ffprobe, "-v", "error", "-show_entries", "format=duration",
                                  "-of", "default=noprint_wrappers=1:nokey=1", path],
                                 capture_output=True, text=True, timeout=20).stdout.strip()
            return float(out) if out else None
        if d.ffmpeg:
            err = subprocess.run([d.ffmpeg, "-hide_banner", "-i", path],
                                 capture_output=True, text=True, timeout=20).stderr
            match = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", err)
            if match:
                h, m, sec = match.groups()
                return int(h) * 3600 + int(m) * 60 + float(sec)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return None


def _av_first_frame(d, path):
    """Décode vraiment la première image avec PyAV (et la convertit, comme à
    la lecture) : c'est là que Windows refuse les DLL de PyAV, pas à
    l'import."""
    with d.av.open(path) as container:
        stream = container.streams.video[0]
        for frame in container.decode(stream):
            frame.to_image(width=32, height=24)
            return container, stream
    raise VideoError("aucune image")


def probe(path: str, check_decode: bool = False) -> dict:
    """Ce qu'on sait d'un fichier sans le lire en entier : durée (s), nombre
    d'images (0 si inconnu) et décodeur. Lève VideoError s'il est illisible,
    NoDecoderError si c'est une vidéo qu'aucun décodeur ne sait lire ici.
    check_decode : décoder la première image (bibliothèque), pour ne pas
    annoncer PyAV s'il est refusé à l'usage."""
    d = decoders()
    lower = path.lower()
    if os.path.isdir(path):
        if d.pillow is None:
            raise VideoError("Pillow manque : python -m pip install pillow")
        names = [n for n in os.listdir(path) if n.lower().endswith(IMAGE_EXTENSIONS)]
        if not names:
            raise VideoError(f"aucune image dans {path}")
        return {"duration": len(names) / 10.0, "images": len(names), "decoder": "Pillow (dossier)"}
    if not os.path.isfile(path):
        raise VideoError(f"fichier introuvable : {path}")
    if lower.endswith(".numv"):
        from . import numv
        header = numv.read_header(path)
        return {"duration": header.duration_ms / 1000, "images": header.images, "decoder": "aucun (.numv)",
                "format": header.fmt.name}
    if lower.endswith(IMAGE_EXTENSIONS):
        if d.pillow is None:
            raise VideoError("Pillow manque : python -m pip install pillow")
        try:
            with d.pillow.open(path) as image:
                count = getattr(image, "n_frames", 1)
                total = 0
                for frame in range(count):
                    image.seek(frame)
                    total += image.info.get("duration") or 100
        except (OSError, EOFError, ValueError) as error:
            raise VideoError(f"image illisible : {error}") from error
        return {"duration": total / 1000, "images": count, "decoder": "Pillow"}
    av_error = None
    if d.av is not None:
        try:
            if check_decode:
                _av_first_frame(d, path)
            with d.av.open(path) as container:
                stream = container.streams.video[0]
                duration = None
                if container.duration:
                    duration = container.duration / 1_000_000
                elif stream.duration and stream.time_base:
                    duration = float(stream.duration * stream.time_base)
                return {"duration": duration, "images": stream.frames or 0, "decoder": "PyAV"}
        except (ImportError, OSError) as error:
            # DLL refusée (Device Guard), bibliothèque absente : PyAV est hors jeu
            d.av_failed(error)
            av_error = error
        except Exception as error:            # fichier que PyAV ne lit pas : on essaie ffmpeg
            av_error = error
            if d.ffmpeg is None:
                raise VideoError(f"PyAV ne lit pas ce fichier : {_short(str(error), 60)}") from error
    if d.ffmpeg is not None:
        duration = _video_duration_ffmpeg(path)
        if duration is None:
            raise VideoError("ffmpeg ne lit pas ce fichier")
        return {"duration": duration, "images": 0, "decoder": "ffmpeg"}
    if av_error is not None or d.av_error:
        reason = _short(str(av_error or d.av_error), 60)
        raise NoDecoderError(f"PyAV bloqué ({reason}), pas de ffmpeg")
    raise NoDecoderError("pas de décodeur vidéo (ni PyAV ni ffmpeg)")


class FileSource:
    """Images d'un fichier ou d'un dossier, au rythme de la vidéo :
    frame_at(t) renvoie l'image à afficher à l'instant t (s depuis le début),
    ou None à la fin ; seek(t) repart de t. Les images sautées ne sont pas
    converties : les générateurs donnent (instant, fonction qui produit les
    octets)."""

    def __init__(self, path: str, fmt: Format, log=print, dither=DEFAULT_DITHER, adaptive=True, raw=False,
                 converter=None, ffmpeg_size=None, threads=0):
        """converter : autre conversion des images (convert.NativeConverter :
        image Pillow à peine réduite, pour recadrer ensuite) ; ffmpeg_size :
        taille des images que ffmpeg produit (par défaut celle du format) ;
        threads : fils de décodage PyAV (0 : autant que de cœurs ; chacun
        garde ses images, ~8 Mo par fil en 1080p)."""
        self.fmt = fmt
        self._threads = threads
        self.name = display_name(path)[:32]
        if converter is not None:
            self._converter = converter
        else:
            self._converter = PilConverter(fmt, dither, adaptive, raw) if _pil() is not None else None
        self._ffmpeg_size = ffmpeg_size or (fmt.width, fmt.height)
        self._frames = None             # générateur de (instant, octets)
        self._path = path
        self._log = log
        self.duration = None            # s, si connue
        self.decoder = None
        self.frame_period = None        # s entre deux images de la source (la plus courte vue)
        self.skipped = 0                # images passées sans être demandées (retard)
        if not os.path.isdir(path) and path.lower().endswith(IMAGE_EXTENSIONS):
            try:
                self.duration = probe(path).get("duration")   # pour POSITION et AVANCE
            except VideoError:
                pass
        self._open(0.0)

    def close(self):
        """Ferme le décodeur tout de suite. Le générateur et la source se
        tiennent l'un l'autre (cycle) : sans cela le conteneur PyAV, ses
        fils de décodage et leurs images (~90 Mo pour une source 1080p)
        restaient jusqu'au passage du ramasse-miettes."""
        frames, self._frames = self._frames, None
        self._current = self._next = self._converted = None
        if frames is not None:
            frames.close()

    def _open(self, start: float):
        path = self._path
        lower = path.lower()
        self.close()
        self._start = start
        if os.path.isdir(path):
            self.decoder = "Pillow (dossier)"
            self._frames = self._folder(path)
        elif lower.endswith(".numv"):
            self.decoder = ".numv"
            self._frames = self._numv(path, start)
        elif lower.endswith(IMAGE_EXTENSIONS):
            self.decoder = "Pillow"
            self._frames = self._pillow(path, start)
        else:
            self._frames = self._video(path, start)
        self._current = next(self._frames, None)
        if self._current is None:
            raise VideoError("aucune image lisible" if start <= 0 else "au-delà de la fin")
        self._next = next(self._frames, None)
        self._converted = None

    def restart(self):
        self._open(0.0)

    def seek(self, t: float) -> float:
        """Repart de t (s) ; renvoie l'instant atteint."""
        t = max(0.0, t)
        if self.duration is not None:
            t = min(t, max(0.0, self.duration - 0.5))
        try:
            self._open(t)
        except VideoError:
            self._open(0.0)
            return 0.0
        return t

    def _need_pillow(self):
        if self._converter is None:
            raise VideoError("Pillow manque : python -m pip install pillow")

    def _folder(self, path):
        self._need_pillow()
        names = sorted(n for n in os.listdir(path) if n.lower().endswith(IMAGE_EXTENSIONS))
        if not names:
            raise VideoError(f"aucune image dans {path}")
        self.duration = len(names) / 10.0
        self.frame_period = 0.1

        def load(name):
            with self._converter.Image.open(os.path.join(path, name)) as image:
                return self._converter.convert(image)
        for i, name in enumerate(names):
            yield i / 10.0, (lambda name=name: load(name))      # 10 images/s

    def _numv(self, path, start=0.0):
        """Un .numv converti dans un autre format (taille, couleurs) que le
        sien : ses images sont recomposées à partir des tuiles."""
        self._need_pillow()
        from . import numv
        header = numv.read_header(path)
        self.duration = header.duration_ms / 1000
        self.frame_period = 1 / max(1, header.fps)
        for t, data, colors in numv.decoded_images(path, start):
            yield t, (lambda data=data, colors=colors:
                      self._converter.convert(numv.decoded_picture(data, header.fmt, colors)))

    def _pillow(self, path, start=0.0):
        self._need_pillow()
        Image = self._converter.Image
        with Image.open(path) as image:
            ms = 0                      # en millisecondes entières : pas d'erreur d'arrondi cumulée
            frame = 0
            while True:
                try:
                    image.seek(frame)
                except EOFError:
                    self.duration = ms / 1000
                    return
                duration = int(image.info.get("duration") or 100)
                if self.frame_period is None or duration / 1000 < self.frame_period:
                    self.frame_period = duration / 1000     # la plus courte (GIF à 60/70 ms)
                if (ms + duration) / 1000 > start:      # avant le point de départ : pas convertie
                    data = self._converter.convert(image)   # avant de passer à la suivante
                    yield ms / 1000, (lambda data=data: data)
                ms += duration
                frame += 1

    def _video(self, path, start=0.0):
        d = decoders()
        if d.av is not None:
            self._need_pillow()
            produced = False
            try:
                with d.av.open(path) as container:
                    stream = container.streams.video[0]
                    stream.thread_type = "AUTO"
                    if self._threads:
                        stream.codec_context.thread_count = self._threads
                    if container.duration:
                        self.duration = container.duration / 1_000_000
                    if start > 0:
                        container.seek(int(start * 1_000_000))   # image clé avant start
                    self.decoder = "PyAV"
                    if stream.average_rate:
                        self.frame_period = 1 / float(stream.average_rate)
                    for frame in container.decode(stream):
                        if frame.time is None:
                            continue
                        if not produced:
                            # La conversion charge d'autres DLL : essayée ici, pas plus tard
                            frame.to_image(width=32, height=24)
                        produced = True
                        yield frame.time, (lambda frame=frame: self._av_convert(frame))
                return
            except Exception as error:
                # PyAV chargé mais refusé ensuite (DLL) : ffmpeg prend le relais
                if isinstance(error, (ImportError, OSError)):
                    d.av_failed(error)
                if produced or d.ffmpeg is None:
                    if d.ffmpeg is None and not produced:
                        raise NoDecoderError(f"PyAV bloqué ({_short(str(error), 60)}), pas de ffmpeg") from error
                    raise VideoError(f"PyAV : {_short(str(error))}") from error
                self._log(f"PyAV a échoué ({_short(str(error), 60)}) : ffmpeg prend le relais")
        if d.ffmpeg is None:
            raise NoDecoderError("pas de décodeur vidéo : PyAV bloqué ou absent, ffmpeg absent. "
                                 "Lire un GIF/PNG animé, ou préparer un .numv ailleurs (python -m pisim prepare)")
        self.decoder = "ffmpeg"
        if self.duration is None:
            self.duration = _video_duration_ffmpeg(path)
        yield from self._ffmpeg(d.ffmpeg, path, start)

    def _av_convert(self, frame):
        try:
            prescale = getattr(self._converter, "prescale", None)
            size = prescale(frame.width, frame.height) if prescale is not None else None
            image = frame.to_image(width=size[0], height=size[1]) if size else frame.to_image()
        except (ImportError, OSError) as error:
            decoders().av_failed(error)
            raise VideoError(f"PyAV refusé pendant la lecture : {_short(str(error), 60)}") from error
        return self._converter.convert(image)

    def _ffmpeg(self, ffmpeg, path, start=0.0):
        width, height = self._ffmpeg_size
        rate = 30
        self.frame_period = 1 / rate
        command = [ffmpeg, "-loglevel", "error"]
        if start > 0:
            command += ["-ss", f"{start:.3f}"]
        command += ["-i", path, "-r", str(rate),
                    "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                           f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2",
                    "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        size = width * height * 3
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
        try:
            index = 0
            while True:
                data = process.stdout.read(size)
                if len(data) < size:
                    return
                t = start + index / rate
                if self._converter is not None:
                    image = self._converter.Image.frombytes("RGB", (width, height), data)
                    yield t, (lambda image=image: self._converter.convert(image))
                else:
                    yield t, (lambda data=data: _rgb24_to_format(data, self.fmt))
                index += 1
        finally:
            if process.poll() is None:
                process.kill()
            process.stdout.close()
            process.wait()

    def frame_at(self, t: float):
        """Image à montrer à l'instant t (on saute celles qui sont passées) ;
        None à la fin."""
        advanced = 0
        while self._next is not None and self._next[0] <= t:
            self._current, self._next = self._next, next(self._frames, None)
            advanced += 1
        if advanced > 1:
            self.skipped += advanced - 1    # jamais montrées
        if self._current is None:
            return None
        if self._next is None and t > self._current[0] + 0.5:
            return None
        if self._converted is None or self._converted[0] is not self._current:
            self._converted = (self._current, self._current[1]())
        return self._converted[1]


def _rgb24_to_format(data: bytes, fmt: Format) -> bytes:
    if fmt.yuv:
        raise VideoError("Pillow manque pour le format YUV : python -m pip install pillow")
    out = bytearray()
    for i in range(0, len(data), 3):
        r, g, b = data[i], data[i + 1], data[i + 2]
        out += rgb565(r, g, b) if fmt.bpp == 2 else bytes([nearest_index(r, g, b)])
    return bytes(out)


# --- Sources de tuiles ---

class FrameTiles:
    """Images (mire ou fichier) découpées en tuiles à la volée.

    Interface commune avec numv.NumvTiles : payloads_at(t) donne les tuiles
    de l'image de l'instant t ([] si c'est la même qu'avant, None à la fin),
    seek(t), restart(), request_keyframe(), duration (s ou None)."""

    def __init__(self, source, fmt: Format, delta=False):
        self.source, self.fmt = source, fmt
        self.tiler = Tiler(fmt, delta)
        self.name = source.name
        self._last = None
        self.palette = None             # palette des index (tuple RGB565), None : palette fixe

    @property
    def duration(self):
        return getattr(self.source, "duration", None)

    @property
    def frame_period(self):
        return getattr(self.source, "frame_period", None)

    @property
    def skipped(self):
        return getattr(self.source, "skipped", 0)

    def payloads_at(self, t: float):
        if isinstance(self.source, TestPattern):
            frame = self.source.next_frame()
        else:
            frame = self.source.frame_at(t)
            if frame is None:
                return None
        if frame is self._last:
            return []
        self._last = frame
        palette = getattr(frame, "palette", None)
        if palette is not self.palette:
            # Autres couleurs : tout l'écran est à redessiner
            self.palette = palette
            self.tiler.request_keyframe()
        return self.tiler.tiles(frame)

    def seek(self, t: float) -> float:
        seek = getattr(self.source, "seek", None)
        if seek is None:
            return t
        reached = seek(t)
        self._last = None
        self.tiler.request_keyframe()
        return reached

    def restart(self):
        restart = getattr(self.source, "restart", None)
        if restart is not None:
            restart()
        self._last = None
        self.tiler.request_keyframe()

    def request_keyframe(self):
        self.tiler.request_keyframe()


def open_tiles(path: str, fmt_name=None, delta=False, log=print, dither=DEFAULT_DITHER, adaptive=True):
    """Source de tuiles d'un fichier : .numv (préparé, son format à lui) ou
    image/vidéo à convertir (fmt_name, sinon le format écrit dans le nom,
    sinon 160x120-palette). Lève VideoError, OSError."""
    if path.lower().endswith(".numv"):
        from . import numv
        return numv.NumvTiles(path)
    name = fmt_name or format_from_name(os.path.basename(path)) or DEFAULT_FORMAT
    fmt = FORMATS[name]
    return FrameTiles(FileSource(path, fmt, log, dither, adaptive), fmt, delta)


# --- Envoi ---

def start_message(fmt: Format, name: str, delta: bool, loop: bool, fps: int) -> bytes:
    raw = unicodedata.normalize("NFKD", name).encode("utf-8")[:32]
    flags = (1 if delta else 0) | (2 if loop else 0)
    return (bytes([START, fmt.code]) + fmt.width.to_bytes(2, "little") + fmt.height.to_bytes(2, "little")
            + bytes([fmt.scale, flags, min(fps, 255), len(raw)]) + raw)


def end_message(images: int, tiles: int, milliseconds: int, skipped: int = 0) -> bytes:
    return (bytes([END]) + images.to_bytes(4, "little") + tiles.to_bytes(4, "little")
            + milliseconds.to_bytes(4, "little") + skipped.to_bytes(4, "little"))


def sound_message(state: int, text: str = "") -> bytes:
    """SON : état du son de la lecture (0 sans son, 1 son sur le casque,
    2 en attente du casque) et une raison courte (≤ 40 octets, NFKD : la
    calculatrice l'affiche en petite police)."""
    import unicodedata
    raw = unicodedata.normalize("NFKD", text).encode("utf-8")[:40]
    while raw:
        try:
            raw.decode("utf-8")
            break
        except UnicodeDecodeError:
            raw = raw[:-1]
    return bytes([SOUND, state & 0xFF]) + raw


def preparation_message(percent: int, ahead_s: float) -> bytes:
    ahead = 0xFFFF if ahead_s == math.inf else min(0xFFFF, int(ahead_s * 10))
    return bytes([PREPARATION, max(0, min(100, int(percent)))]) + ahead.to_bytes(2, "little")


def _u16(value) -> bytes:
    return max(0, min(0xFFFF, int(value))).to_bytes(2, "little")


def usage_message(cpu_percent, memory_mb, cache_mb, convert_ms, ahead_s) -> bytes:
    """CONSO (§8.7) : charge de pi-sim pour la ligne de mesures et le bilan
    (mémoire inconnue : 0xFFFF)."""
    ahead = 0xFFFF if ahead_s == math.inf else ahead_s * 10
    memory = 0xFFFF if memory_mb is None else min(0xFFFE, memory_mb)
    return bytes([USAGE]) + _u16(cpu_percent * 10) + _u16(memory) + _u16(cache_mb) \
        + _u16(convert_ms * 10) + _u16(ahead)


def position_message(position_s: float, duration_s, paused: bool, skipped: int = 0) -> bytes:
    position = max(0, int(position_s * 1000))
    duration = max(0, int((duration_s or 0) * 1000))
    return (bytes([POSITION]) + position.to_bytes(4, "little") + duration.to_bytes(4, "little")
            + bytes([1 if paused else 0]) + skipped.to_bytes(4, "little"))


def parse_summary(data: bytes):
    """BILAN de la calculatrice -> dict, ou None. 53 octets ; 49 sans la
    réception par image, 45 sans le temps USB par image, 33 sans les temps, 32 avant la raison."""
    if len(data) < 32 or data[0] != SUMMARY:
        return None
    u32 = lambda o: int.from_bytes(data[o:o + 4], "little")
    u16 = lambda o: int.from_bytes(data[o:o + 2], "little")
    duration = u32(1)
    result = {
        "duration_ms": duration, "images": u32(5), "bytes": u32(9), "tiles": u32(13),
        "lost": u32(17), "min_fps": u16(21) / 10, "format": FORMAT_NAMES.get(data[23], "?"),
        "width": u16(24), "height": u16(26), "usb_busy_ms": u32(28),
        "reason": END_REASONS.get(data[32], "?") if len(data) > 32 else None,
        "skipped": u32(33) if len(data) >= 45 else None,
        "decode_ms": u32(37) / 1000 if len(data) >= 45 else None,
        "draw_ms": u32(41) / 1000 if len(data) >= 45 else None,
        "usb_ms": u32(45) / 1000 if len(data) >= 49 else None,
        "receive_ms": u32(49) / 1000 if len(data) >= 53 else None,
    }
    # Temps de la calculatrice par image : décodage + écran (+ USB)
    if result["decode_ms"] is not None:
        result["calc_ms"] = (result["decode_ms"] + result["draw_ms"] + (result["usb_ms"] or 0.0)
                             + (result["receive_ms"] or 0.0))
    else:
        result["calc_ms"] = None
    seconds = max(duration / 1000, 1e-6)
    result["fps"] = result["images"] / seconds
    result["kbps"] = result["bytes"] / 1024 / seconds
    total = result["tiles"] + result["lost"]
    result["lost_percent"] = 100 * result["lost"] / total if total else 0.0
    result["usb_percent"] = 100 * result["usb_busy_ms"] / max(duration, 1)
    return result


class Streamer:
    """Envoie une source de tuiles à la calculatrice ; compte ce qui part.
    Suit les commandes de lecture de la calculatrice (PAUSE, REPRENDRE,
    AVANCE, STOP, port 18) et lui renvoie la POSITION."""

    def __init__(self, link, session, log, fmt: Format, delta=False, fps=30):
        self.link, self.session, self.log = link, session, log
        self.fmt = fmt
        self.delta = delta
        self.fps = max(1, fps)
        self.images = self.tiles = self.bytes = 0
        self.summary = None
        self.source = None
        self.stopped = False
        self.paused = False
        self._seek = 0                  # secondes demandées, pas encore faites
        self.speed = 1.0                # VITESSE : 2.0 tant que OK est tenu
        self._position_due = False
        self._calc_palette = None       # palette de la calculatrice (None : fixe, remise par le DÉBUT)
        self.palettes = 0               # palettes envoyées
        self.on_command = None          # autres messages du catalogue (LISTE…) : fonction(données)
        self.prepare_seconds = 0.0      # temps passé à attendre la conversion (PRÉPARATION)
        self.preparations = 0
        self.meter = None               # meter.ProcessMeter de la lecture en cours
        self.usage = None               # dernières valeurs de CONSO
        self._usage_sums = [0.0, 0.0, 0]    # conversion ms, avance s, échantillons
        self._ahead_min = None
        self._source_ms = None          # payloads_at d'une source convertie en direct (ms, moyenne)
        self.stages = new_stages()      # temps par étape (s, cumulés), voir stage_report()
        self.received = deque(maxlen=64)    # (port, type) des derniers messages du canal 2 reçus
        self.end_note = None            # pourquoi le BILAN manque (voir _finish_stream)
        self.audio = None               # audio.AudioPlayer : son sur le casque Bluetooth, ou None
        self.on_volume = None           # fonction(volume, muet) : volume du casque (AVRCP)
        self.volume = None              # volume du casque au départ (%) : annoncé à la calculatrice
        self.sound_note = None          # (état, texte) SON à annoncer au départ (pas de piste, à refaire…)
        self._frame_bytes = 2048.0      # taille moyenne d'une trame (retard de la file USB)
        self._link_rate = 600_000.0     # débit de la liaison (octets/s), moyenne glissante

    def pump(self):
        self.link.poll()
        self.session.tick()
        while (message := self.session.receive_normal()) is not None:
            port, data = message
            if not data:
                continue
            self.received.append((port, data[0]))
            if port == PORT_VIDEO:
                if data[0] == KEYFRAME and self.source is not None:
                    rows = None
                    if len(data) >= 5:
                        # Une bande de l'écran (barre de lecture cachée), en pixels de l'écran
                        rows = (int.from_bytes(data[1:3], "little"), int.from_bytes(data[3:5], "little"))
                    try:
                        self.source.request_keyframe(rows=rows) if rows else self.source.request_keyframe()
                    except TypeError:           # source sans bandes : tout l'écran
                        self.source.request_keyframe()
                elif data[0] == SUMMARY:
                    self.summary = parse_summary(data)
            elif port == PORT_CATALOG:
                self._command(data)

    def _command(self, data: bytes):
        command = data[0]
        if command == PAUSE:
            self.paused = True
            self._position_due = True
        elif command == RESUME:
            self.paused = False
            self._position_due = True
        elif command == SEEK and len(data) >= 3:
            self._seek += int.from_bytes(data[1:3], "little", signed=True)
        elif command == STOP:
            self.stopped = True
        elif command == SPEED and len(data) >= 3:
            percent = int.from_bytes(data[1:3], "little")
            self.speed = min(4.0, max(0.25, percent / 100)) if percent else 1.0
            self._position_due = True
        elif command == VOLUME and len(data) >= 3:
            volume, muted = min(100, data[1]), bool(data[2])
            hardware = self.on_volume(volume, muted) if self.on_volume is not None else False
            if self.audio is not None:
                # Volume du casque réglé (AVRCP) : le son continue ; sinon
                # volume logiciel, le son repart au nouveau volume
                self.audio.set_volume(volume, muted, restart=not hardware)
        elif self.on_command is not None:
            self.on_command(data)

    def _send_normal(self, data: bytes, timeout=3.0, port=PORT_VIDEO) -> bool:
        end = time.monotonic() + timeout
        while not self.session.send_normal(port, data):
            if time.monotonic() > end or not self.session.connected:
                return False
            self.pump()
            time.sleep(0.001)
        return True

    @staticmethod
    def _skipped(source) -> int:
        return min(getattr(source, "skipped", 0), 0xFFFFFFFF)

    def wait_link(self) -> None:
        """File de la liaison pleine : on sert la session, puis on attend
        qu'un lot parte (link.wait_space) au lieu de tourner à vide (la
        boucle garderait le GIL loin des fils USB)."""
        self.pump()
        wait = getattr(self.link, "wait_space", None)
        if wait is not None:
            wait(0.002)
        else:
            time.sleep(0.0002)

    def queue_limit(self, mtu: int) -> int:
        """Trames au plus dans la file de la liaison."""
        limit = max(8, LINK_QUEUE_BYTES // max(mtu, DEFAULT_MTU))
        window = getattr(self.link, "flow_window", None)
        if isinstance(window, int) and window > 0:
            limit = min(limit, window)      # sans fil : jamais plus que les crédits du Pi
        return limit

    def send_palette(self, colors) -> bool:
        """PALETTE (§8.6) : les tuiles déjà parties sont d'abord dessinées
        avec l'ancienne (file vidée), les suivantes attendent l'accusé de
        réception, donc la nouvelle."""
        while self.link.queued_frames:
            self.wait_link()
            if not self.session.connected or self.stopped:
                return False
        for message in palette_messages(colors or fixed_palette565()):
            if not self._send_normal(message):
                return False
        end = time.monotonic() + 3.0
        while self.session.normal.pending:
            if not self.session.connected or self.stopped or time.monotonic() > end:
                return False
            self.pump()
            time.sleep(0.0005)
        self._calc_palette = colors
        self.palettes += 1
        return True

    def send_payloads(self, payloads) -> bool:
        stages = self.stages
        colors = getattr(self.source, "palette", None)
        if colors is not self._calc_palette and colors != self._calc_palette:
            began = time.perf_counter()
            ok = self.send_palette(colors)
            stages["palette"] += time.perf_counter() - began
            if not ok:
                return False
        payloads = list(payloads)
        mtu = self.session.mtu
        limit = self.queue_limit(mtu)
        for frame_payload in batch_tiles(payloads, mtu):
            if self.link.queued_frames >= limit:
                # La liaison ne suit pas : on attend qu'un lot parte
                began = time.perf_counter()
                while self.link.queued_frames >= limit:
                    self.wait_link()
                    if not self.session.connected or self.stopped:
                        return False
                stages["link"] += time.perf_counter() - began
            if not self.session.send_fast(PORT_VIDEO, frame_payload):
                return False
        self.tiles += len(payloads)
        self.bytes += sum(len(p) for p in payloads)
        self.images += 1
        return True

    def _measure(self, source, media_s) -> dict:
        """Charge de pi-sim : CPU, mémoire, cache, conversion par image,
        avance de la conversion sur la lecture."""
        cpu, memory = self.meter.sample()
        cache = getattr(source, "cache", None)
        entry = getattr(source, "entry", None)
        if entry is not None:
            convert_ms = entry.convert_ms
        else:
            convert_ms = self._source_ms or 0.0     # .numv, mire, conversion en direct
        ahead = 0.0
        if hasattr(source, "ahead"):
            ahead = source.ahead(media_s)
            if ahead == math.inf:                   # tout est converti : ce qui reste à lire
                duration = source.duration
                ahead = max(0.0, duration - media_s) if duration else 0.0
        usage = {"cpu": cpu, "memory_mb": memory / (1024 * 1024) if memory else None,
                 "cache_mb": cache.bytes / (1024 * 1024) if cache is not None else 0.0,
                 "convert_ms": convert_ms, "ahead_s": ahead}
        self.usage = usage
        sums = self._usage_sums
        sums[0] += convert_ms
        sums[1] += ahead
        sums[2] += 1
        if hasattr(source, "ahead"):
            self._ahead_min = ahead if self._ahead_min is None else min(self._ahead_min, ahead)
        return usage

    def _send_usage(self, source, media_s) -> None:
        try:
            u = self._measure(source, media_s)
        except Exception as error:      # une mesure ne fait jamais planter la lecture
            from . import meter
            meter._report("de la charge", error)
            return
        self.session.send_normal(PORT_CATALOG, usage_message(u["cpu"], u["memory_mb"], u["cache_mb"],
                                                             u["convert_ms"], u["ahead_s"]))

    def usage_summary(self) -> dict:
        if self.meter is None:
            return {}
        count = max(1, self._usage_sums[2])
        cache = self.usage["cache_mb"] if self.usage else 0.0
        return {"cpu_mean": self.meter.cpu_mean, "cpu_max": self.meter.cpu_max,
                "memory_max_mb": self.meter.memory_max / (1024 * 1024) if self.meter.memory_max else None,
                "cache_mb": cache,
                "convert_ms": self._usage_sums[0] / count, "ahead_min": self._ahead_min}

    def _wait_summary(self, timeout: float):
        end = time.monotonic() + timeout
        while self.summary is None and time.monotonic() < end and self.session.connected:
            self.pump()
            time.sleep(0.001)
        if self.summary is None:
            self.pump()                 # un BILAN arrivé juste avant le BYE reste lisible

    def _finish_stream(self, message: bytes):
        """FIN, confirmée par la calculatrice, puis son BILAN. None si le
        BILAN est arrivé, sinon l'étape qui a manqué (affichée par
        print_result à la place de « pas de bilan reçu »)."""
        received = len(self.received)
        if not self._send_normal(message):
            return "FIN pas envoyée (" + ("canal 2 plein" if self.session.connected else "liaison fermée") + ")"
        # La file du canal 2 (CONSO, POSITION, puis FIN) doit être confirmée
        end = time.monotonic() + FIN_ACK_TIMEOUT
        while self.summary is None and self.session.connected and self.session.normal.pending:
            if time.monotonic() > end:
                return (f"FIN non confirmée par la calculatrice en {FIN_ACK_TIMEOUT:.0f} s "
                        f"({self.session.normal.pending} message(s) du canal 2 en attente)")
            self.pump()
            time.sleep(0.001)
        asked = self._wait_summary_asking(SUMMARY_TIMEOUT)
        if self.summary is not None:
            if asked:
                self.log(f"  BILAN reçu après {asked} demande(s) « BILAN ? »")
            return None
        if not self.session.connected:
            return "liaison fermée après la FIN"
        after = [f"{port}:0x{kind:02x}" for port, kind in list(self.received)[received:]]
        return (f"FIN confirmée, mais pas de BILAN en {SUMMARY_TIMEOUT:.0f} s ({asked} « BILAN ? » envoyés) ; "
                "reçu depuis : " + (", ".join(after) if after else "rien")
                + " (sur la calculatrice : « Bilan envoyé à pi-sim » ?)")

    def _wait_summary_asking(self, timeout: float) -> int:
        """Attend le BILAN ; sans nouvelles après SUMMARY_ASK_AFTER, envoie
        BILAN ? chaque seconde (un firmware d'avant l'ignore). Renvoie le
        nombre de demandes envoyées."""
        end = time.monotonic() + timeout
        ask_at = time.monotonic() + SUMMARY_ASK_AFTER
        asked = 0
        while self.summary is None and time.monotonic() < end and self.session.connected:
            self.pump()
            now = time.monotonic()
            if now >= ask_at and self.summary is None:
                if self.session.send_normal(PORT_VIDEO, bytes([SUMMARY_REQUEST])):
                    asked += 1
                ask_at = now + 1.0
            time.sleep(0.001)
        if self.summary is None:
            self.pump()
        return asked

    def display_lag(self) -> float:
        """Temps (s) entre le choix d'une image et son affichage : la file de
        la liaison (trames en attente à son débit), puis réception, décodage
        et dessin sur la calculatrice (audio.VIDEO_LAG_MS)."""
        from .audio import VIDEO_LAG_MS
        queued = getattr(self.link, "queued_frames", 0) or 0
        if callable(queued):
            queued = queued()
        return VIDEO_LAG_MS / 1000 + min(0.5, queued * self._frame_bytes / max(50_000.0, self._link_rate))

    def run(self, source, name: str, duration=None, loop=False, report=True) -> dict:
        """Envoie jusqu'à la fin de la source (ou duration secondes, ou STOP) ;
        renvoie les chiffres de pi-sim et le BILAN de la calculatrice.
        source : FrameTiles, numv.NumvTiles, ou une mire/FileSource (enveloppée)."""
        if not hasattr(source, "payloads_at"):
            source = FrameTiles(source, self.fmt, self.delta)
        clock = time.perf_counter         # Windows (Python < 3.13) : monotonic avance par 15,6 ms
        self.source = source
        self.summary = None
        self.end_note = None
        self.stages = stages = new_stages()
        self._calc_palette = None
        link_stats = getattr(self.link, "stats", None)
        usb_mark = link_stats.mark() if hasattr(link_stats, "mark") else None
        if not self._send_normal(start_message(self.fmt, name, self.delta, loop, self.fps)):
            raise VideoError("DÉBUT non confirmé par la calculatrice")
        # Les tuiles attendent la confirmation du DÉBUT, qui remet à zéro les
        # comptes de la calculatrice
        end = clock() + 3.0
        while self.session.normal.pending and self.session.connected:
            if clock() > end:
                raise VideoError("DÉBUT non confirmé par la calculatrice")
            self.pump()
            time.sleep(0.001)
        self.link.always_active = True
        if self.audio is not None and self.audio.active:
            self.audio.display_lag = self.display_lag
            if self.volume is not None:
                # Volume gardé pour ce casque : la calculatrice l'affiche (Alpha + / Alpha −)
                self.session.send_normal(PORT_CATALOG, bytes([VOLUME, max(0, min(100, self.volume)), 0]))
        if self.sound_note is not None:
            self.session.send_normal(PORT_CATALOG, sound_message(*self.sound_note))
        sound_state = None
        from .meter import ProcessMeter
        from . import priority
        priority.set_thread("haute")    # l'envoi passe avant la conversion (Windows)
        cache = getattr(source, "cache", None)
        workers = cache.worker_pids if cache is not None else (lambda: [])
        # Conversion et son (ffmpeg | aplay) comptés dans la charge du Pi
        self.meter = ProcessMeter(children=lambda: list(workers()) + (
            self.audio.pids() if self.audio is not None else []))
        self._usage_sums, self._ahead_min, self._source_ms, self.usage = [0.0, 0.0, 0], None, None, None
        live = isinstance(source, FrameTiles) and not isinstance(source.source, TestPattern)
        start = clock()
        last_usage = start
        media_base, media_start = 0.0, start          # temps de la vidéo = base + (maintenant - départ)
        paused_at = None
        # Conversion à la demande (convert.MemoryTiles) : si les images ne
        # sont pas encore prêtes, la vidéo s'arrête (PRÉPARATION) au lieu de
        # sauter des images, et repart quand PREPARE_BUFFER s sont prêtes
        prepares = hasattr(source, "ready")
        preparing = False
        prepare_began = last_prepare = 0.0
        last_report, images_at_report, bytes_at_report = start, 0, 0
        last_logged = start
        rate_mark = (start, 0)
        last_position = 0.0
        period = 1.0 / self.fps
        interrupted = False
        # Temps réel : une vraie vidéo garde sa cadence ; si l'envoi d'une
        # image prend plus que sa durée, on n'envoie qu'une image sur
        # « stride », régulièrement, au lieu de ralentir ou de sauter au
        # hasard. La mire (pas de cadence propre) part au plus vite.
        regular = getattr(source, "frame_period", None) is not None
        base = period
        self.stride = 1.0
        stride_changed = start
        adaptive = regular and getattr(source, "adaptive", False)
        self.quality = self.quality_max = 0
        quality_changed = start
        if adaptive:
            source.min_change = 0
        costs = deque()                 # (instant, durée de préparation + envoi) des images de la dernière seconde
        target = None                   # instant (vidéo) de la prochaine image

        self.speed = 1.0
        speed = 1.0                     # vitesse en cours (VITESSE de la calculatrice)

        def media_time(now):
            if paused_at is not None or preparing:
                return media_base
            return media_base + (now - media_start) * speed
        try:
            while self.session.connected and not self.stopped:
                now = clock()
                if duration is not None and now - start >= duration:
                    break
                # Commandes de la calculatrice
                if self.speed != speed:
                    # Le temps de la vidéo repart d'ici au nouveau rythme
                    media_base, media_start = media_time(now), now
                    if paused_at is not None:
                        paused_at = now
                    speed = self.speed
                if self.paused and paused_at is None:
                    media_base, paused_at = media_time(now), now
                elif not self.paused and paused_at is not None:
                    paused_at, media_start = None, now
                if self._seek:
                    target = media_time(now) + self._seek
                    self._seek = 0
                    media_base = source.seek(target)
                    media_start = now
                    if paused_at is not None:
                        paused_at = now
                    target = None
                    self._position_due = True
                if self.audio is not None:
                    # Son : seulement à vitesse normale, pendant que la vidéo
                    # avance. Ensuite le son est l'horloge maître : la vidéo
                    # envoie l'image de la position qui sort du casque (plus
                    # le retard de l'image), elle attend ou saute des images
                    playing = paused_at is None and not preparing and speed == 1.0
                    self.audio.follow(now, media_time(now), playing)
                    heard = self.audio.video_position(time.monotonic()) if playing else None
                    if heard is not None:
                        media_base, media_start = heard, now
                    if self.audio.state != sound_state and self.audio.state != "attente":
                        sound_state = self.audio.state
                        state = SOUND_ON if sound_state == "actif" else SOUND_OFF
                        self.session.send_normal(PORT_CATALOG, sound_message(
                            state, "" if state == SOUND_ON else "casque muet"))
                if now - last_usage >= USAGE_PERIOD:
                    self._send_usage(source, media_time(now))
                    last_usage = now
                if self._position_due or now - last_position >= POSITION_PERIOD:
                    message = position_message(media_time(now), source.duration, paused_at is not None,
                                               self._skipped(source))
                    if self.session.send_normal(PORT_CATALOG, message):
                        self._position_due = False
                        last_position = now
                if preparing:
                    ahead = source.ahead(media_base)
                    if source.error is not None or ahead >= PREPARE_BUFFER:
                        preparing = False
                        self.prepare_seconds += now - prepare_began
                        media_start = now
                        if paused_at is not None:
                            paused_at = now
                        target = None
                        source.request_keyframe()       # l'écran de préparation est à recouvrir
                    else:
                        if now - last_prepare >= PREPARATION_PERIOD:
                            if self.session.send_normal(PORT_CATALOG, preparation_message(
                                    source.prepare_percent(media_base), ahead)):
                                last_prepare = now
                        self.pump()
                        time.sleep(0.005)
                        continue
                media_now = media_time(now)
                if regular:
                    base = max(period, source.frame_period or 0.0)    # précisée au fil de la lecture
                if target is None:
                    target = media_now
                if paused_at is not None or media_now < target:
                    self.pump()
                    time.sleep(0.001 if paused_at is None else 0.005)
                    if paused_at is None:
                        stages["idle"] += clock() - now
                    continue
                late = media_now - target
                if not regular or late > self.stride * base:
                    if regular and self.images:
                        stages["resets"] += 1   # trop de retard : des images sautées d'un coup
                    target = media_now   # mire, ou trop de retard (reprise, disque lent) : on repart d'ici
                    late = 0.0
                stages["late"] += late
                stages["late_max"] = max(stages["late_max"], late)
                if prepares and source.error is None and (
                        not source.ready(target) or (self.images == 0 and source.ahead(target) < PREPARE_BUFFER)):
                    media_base, preparing = target, True
                    prepare_began, last_prepare = now, 0.0
                    self.preparations += 1
                    continue
                began = clock()
                payloads = source.payloads_at(target)
                stages["source"] += clock() - began
                if live and payloads:
                    # Conversion en direct : décodage + conversion + tuiles
                    ms = (clock() - began) * 1000
                    self._source_ms = ms if self._source_ms is None else 0.9 * self._source_ms + 0.1 * ms
                if payloads is None:
                    if not loop:
                        break
                    source.restart()
                    media_base, media_start = 0.0, clock()
                    target = None
                    continue
                if not payloads:
                    target += base       # même image qu'avant (vidéo plus lente que --fps)
                    self.pump()
                    continue
                sending = clock()
                if not self.send_payloads(payloads):
                    break
                pumped = clock()
                stages["send"] += pumped - sending
                self.pump()
                spent = clock() - began
                stages["pump"] += clock() - pumped
                stages["images"] += 1
                costs.append((now, spent))
                while len(costs) > 4 and now - costs[0][0] > COST_WINDOW:
                    costs.popleft()
                cost = sum(c for _, c in costs) / len(costs)
                if regular:
                    # En 2x, une image de la source ne dure que base / speed
                    need = stride_for(cost * speed / base)
                    floor = max(1.0, speed / (base * ADAPT_MIN_FPS))   # une sur floor : ADAPT_MIN_FPS
                    if need > self.stride:
                        if adaptive and need > floor + 1e-9 and self.quality < len(QUALITY_STEPS) - 1:
                            # Assez d'images/s retirées : la qualité baisse d'un cran par seconde
                            self.stride = max(self.stride, stride_for(floor, margin=1.0))
                            if now - quality_changed >= 1.0:
                                self.quality += 1
                                self.quality_max = max(self.quality_max, self.quality)
                                source.min_change = QUALITY_STEPS[self.quality]
                                quality_changed = now
                        else:
                            self.stride = need
                        stride_changed = now
                    elif self.quality > 0 and cost * speed < self.stride * base * 0.6 and now - quality_changed >= 2.0:
                        # De la marge : la qualité remonte d'abord, les images/s ensuite
                        self.quality -= 1
                        source.min_change = QUALITY_STEPS[self.quality]
                        quality_changed = now
                    elif (self.quality == 0 and self.stride > 1.0
                          and now - stride_changed >= STRIDE_DOWN_PERIOD):
                        # De la marge : l'écart redescend d'un coup à ce que
                        # permet le coût moyen (pas palier par palier)
                        lower = stride_for(cost * speed / base, margin=STRIDE_DOWN_MARGIN)
                        if lower < self.stride:
                            self.stride = lower
                            stride_changed = now
                target += self.stride * base
                if now - rate_mark[0] >= 1.0:
                    # Débit de la liaison : il donne le retard de la file (son)
                    sent = self.bytes - rate_mark[1]
                    if sent > 0:
                        self._link_rate = 0.5 * self._link_rate + 0.5 * sent / (now - rate_mark[0])
                    rate_mark = (now, self.bytes)
                if report and now - last_report >= 1.0:
                    span = now - last_report
                    u = self.usage or {}
                    load = ""
                    if u:
                        load = f"  CPU {u['cpu']:3.0f} %  mém {show_mb(u['memory_mb'], 4)}"
                        if u["cache_mb"]:
                            load += f"  cache {u['cache_mb']:4.0f} Mo"
                        if u["convert_ms"]:
                            load += f"  conv {u['convert_ms']:4.1f} ms/im"
                        if hasattr(source, "ahead"):
                            load += f"  avance {u['ahead_s']:4.1f} s"
                    if self.quality:
                        load += f"  qualité -{self.quality}"
                    line = (f"  {(self.images - images_at_report) / span:5.1f} images/s  "
                            f"{(self.bytes - bytes_at_report) / 1024 / span:6.1f} Ko/s  "
                            f"{self.tiles} tuiles{load}")
                    if _interactive():
                        print(f"\r{line}   ", end="", flush=True)
                    elif self.images - images_at_report:
                        # Journal (service) : pas de \r, que journald rangeait
                        # en « [429B blob data] » ; une ligne toutes les 5 s
                        if now - last_logged >= 5:
                            print(line.strip(), flush=True)
                            last_logged = now
                    last_report, images_at_report, bytes_at_report = now, self.images, self.bytes
        except KeyboardInterrupt:
            interrupted = True
        sent_seconds = clock() - start
        if report and _interactive():
            print()
        try:
            if self.stopped:
                # STOP : la calculatrice envoie son bilan d'elle-même
                self._wait_summary(1.0)
            elif self.session.connected:
                # Ce qui attend encore part, puis la FIN et le BILAN en retour
                end = clock() + 2.0
                while self.link.queued_frames and clock() < end:
                    self.wait_link()
                if self.summary is None:
                    self.end_note = self._finish_stream(
                        end_message(self.images, self.tiles, int(sent_seconds * 1000), self._skipped(source)))
            else:
                # Application quittée : le BILAN est arrivé juste avant le BYE
                self._wait_summary(0.2)
                if self.summary is None:
                    self.end_note = "liaison fermée avant la fin de l'essai"
        except KeyboardInterrupt:
            interrupted = True
        finally:
            if self.audio is not None:
                self.audio.close()
        self.link.always_active = False
        result = {
            "format": self.fmt.name, "seconds": sent_seconds, "images": self.images,
            "tiles": self.tiles, "bytes": self.bytes,
            "fps": self.images / max(sent_seconds, 1e-6),
            "kbps": self.bytes / 1024 / max(sent_seconds, 1e-6),
            "summary": self.summary, "end_note": self.end_note, "stopped": self.stopped,
            "interrupted": interrupted,
            "palettes": self.palettes, "skipped": self._skipped(source), "stride": self.stride,
            "quality_max": getattr(self, "quality_max", 0), "held": getattr(source, "held", 0),
            "prepare_seconds": self.prepare_seconds, "preparations": self.preparations,
            "usage": self.usage_summary(), "stages": stage_report(stages),
            "audio": None if self.audio is None or not self.audio.active else
            {"starts": self.audio.starts, "shift_ms": round(self.audio.sync.shift * 1000),
             "opens": getattr(self.audio.speaker, "opens", 0), "state": self.audio.state,
             "delays_ms": list(self.audio.delays[:1] + self.audio.delays[-1:])},
            "usb_host": usb_host_report(link_stats.since(usb_mark), sent_seconds, self.images)
            if usb_mark is not None else None,
        }
        self.source = None
        return result


def usb_host_report(usb, seconds: float, images: int):
    """Où part le temps de l'écriture USB côté pi-sim (bulk) : débit, taille
    des lots, temps dans libusb, trous entre deux écritures (fil d'écriture
    sans la main) et attente de données (pi-sim trop lent)."""
    if usb is None or getattr(usb, "transport", "") != "bulk" or not usb.requests.get("write"):
        return None
    seconds = max(seconds, 1e-6)
    writes = usb.requests["write"]
    return {
        "kbps": usb.bytes_written / seconds / 1024,
        "batch_kb": usb.bytes_written / writes / 1024,
        "write_percent": 100 * usb.seconds["write"] / seconds,
        "gap_percent": 100 * usb.gap_seconds / seconds,
        "gap_ms": 1000 * usb.gap_seconds / max(usb.gaps, 1),
        "starved_percent": 100 * usb.starved_seconds / seconds,
        "write_ms_per_image": 1000 * usb.seconds["write"] / max(images, 1),
    }


def usb_host_text(report) -> str:
    if not report:
        return ""
    return (f"USB côté pi-sim : {report['kbps']:.0f} Ko/s écrits en lots de {report['batch_kb']:.0f} Ko, "
            f"libusb occupé {report['write_percent']:.0f} % du temps ({report['write_ms_per_image']:.1f} ms/image), "
            f"trous entre écritures {report['gap_percent']:.0f} % ({report['gap_ms']:.2f} ms chacun), "
            f"rien à écrire {report['starved_percent']:.0f} %")


def print_result(result: dict, log) -> None:
    skipped = result.get("skipped") or 0
    log(f"pi-sim : {result['images']} images, {result['tiles']} tuiles en {result['seconds']:.1f} s "
        f"({result['fps']:.1f} images/s, {result['kbps']:.1f} Ko/s)"
        + (f", {skipped} images sautées (une sur {stride_text(result.get('stride', 1))} à la fin)" if skipped else ""))
    if result.get("quality_max"):
        log(f"         qualité baissée pour suivre la liaison : niveau {result['quality_max']} sur "
            f"{len(QUALITY_STEPS) - 1} au plus (écart < {QUALITY_STEPS[result['quality_max']]}), "
            f"{result.get('held', 0)} tuiles laissées de côté un moment")
    u = result.get("usage")
    if u:
        parts = [f"CPU {u['cpu_mean']:.0f} % en moyenne (max {u['cpu_max']:.0f} %)"]
        parts.append(f"mémoire {show_mb(u['memory_max_mb'])}")
        if u["cache_mb"]:
            parts.append(f"cache {u['cache_mb']:.0f} Mo")
        if u["convert_ms"]:
            parts.append(f"conversion {u['convert_ms']:.1f} ms/image")
        if u["ahead_min"] is not None:
            parts.append(f"avance {u['ahead_min']:.1f} s au moins")
        if result.get("preparations"):
            parts.append(f"préparation {result['prepare_seconds']:.1f} s ({result['preparations']} fois)")
        log("         charge : " + ", ".join(parts))
    a = result.get("audio")
    if a:
        delays = a.get("delays_ms") or []
        if a.get("state") == "sans son":
            text = (f"         son : SANS SON (rien n'est sorti du casque), vidéo sur l'horloge système ; "
                    f"sortie ouverte {a.get('opens', 0)} fois")
        else:
            text = (f"         son : horloge maître, source lancée {a['starts']} fois (départ, reprise, avance) ; "
                    f"sortie Bluetooth ouverte {a.get('opens', 0)} fois")
        if delays:
            text += f" ; retard du son {delays[0]} ms au début, {delays[-1]} ms à la fin (tampons + casque)"
        text += f" ; avance sur l'image {a.get('shift_ms', 0)} ms (retard de l'image - réglage)"
        log(text)
    stages = stage_text(result.get("stages"))
    if stages:
        log(f"         par image envoyée : {stages} ; écart final {stride_text(result.get('stride', 1))}")
    usb_text = usb_host_text(result.get("usb_host"))
    if usb_text:
        log("         " + usb_text)
    s = result["summary"]
    if s is None:
        note = result.get("end_note")
        log("calculatrice : pas de bilan reçu" + (f" : {note}" if note else ""))
        return
    reason = f" ({s['reason']})" if s.get("reason") else ""
    log(f"calculatrice{reason} : {s['images']} images en {s['duration_ms'] / 1000:.1f} s, "
        f"{s['fps']:.1f} images/s en moyenne, {s['min_fps']:.1f} au minimum, {s['kbps']:.1f} Ko/s")
    log(f"               tuiles perdues {s['lost']} sur {s['tiles'] + s['lost']} ({s['lost_percent']:.1f} %), "
        f"format {s['format']} ({s['width']} x {s['height']}), service USB {s['usb_percent']:.0f} % du temps")
    if s.get("decode_ms") is not None:
        usb = f", USB {s['usb_ms']:.1f} ms" if s.get("usb_ms") is not None else ""
        if s.get("receive_ms") is not None:
            usb = f", réception {s['receive_ms']:.1f} ms" + usb
        log(f"               par image : {s['calc_ms']:.1f} ms de calculatrice (décodage {s['decode_ms']:.1f} ms, "
            f"écran {s['draw_ms']:.1f} ms{usb}) ; images sautées {s['skipped']}")


def wait_connected(link, session, log, timeout=30.0) -> bool:
    log("ouvrir l'app Vidéo sur la calculatrice…")
    end = None if timeout is None else time.monotonic() + timeout
    while not session.connected:
        if end is not None and time.monotonic() > end:
            log("pas de calculatrice (ouvrir l'app Vidéo)")
            return False
        link.poll()
        session.tick()
        time.sleep(0.002)
    remote = session.remote_hello
    describe = getattr(link, "describe", None)
    via = f", USB par {describe()}" if describe is not None else ""
    log(f"connecté à « {remote.name} », MTU {session.mtu} octets{via}")
    return True


def run_stream(link, session, log, fmt_name, delta=False, fps=30, duration=None, bench=False,
               bench_seconds=10.0) -> int:
    if not wait_connected(link, session, log):
        return 1
    if not bench:
        fmt = FORMATS[fmt_name]
        log(f"mire {fmt.name}{' (tuiles changées seulement)' if delta else ''}, {fps} images/s au plus ; Ctrl+C pour finir")
        result = Streamer(link, session, log, fmt, delta, fps).run(TestPattern(fmt), "mire", duration)
        print_result(result, log)
        return 0
    rows = []
    for name, fmt in FORMATS.items():
        log(f"banc : {name}, {bench_seconds:.0f} s, mire à {fps} images/s au plus")
        result = Streamer(link, session, log, fmt, delta, fps).run(
            TestPattern(fmt), f"banc {name}", bench_seconds, report=False)
        print_result(result, log)
        rows.append(result)
        if not session.connected or result["interrupted"]:
            break
    print_bench_table(rows, link, log)
    return 0


def print_bench_table(rows, link, log) -> None:
    """Tableau des bancs (stream --bench, library --bench), chiffres de la
    calculatrice ; « sautées » : images de la source pas envoyées (temps
    réel), « décodage », « écran » et « calc. » (décodage + écran + réception + USB) :
    ms par image reçue."""
    log("")
    describe = getattr(link, "describe", None)
    if describe is not None:
        log(f"liaison : USB par {describe()}")
    log(f"{'source':<22}{'format':<17}{'images/s':>9}{'min':>6}{'Ko/s':>8}{'sautées':>9}{'pertes':>8}"
        f"{'décodage':>10}{'écran':>7}{'calc.':>7}{'USB':>5}{'CPU Pi':>8}{'mém':>6}{'conv':>6}")

    def load(r):
        u = r.get("usage") or {}
        if not u:
            return f"{'—':>8}{'—':>6}{'—':>6}"
        return f"{u['cpu_mean']:>6.0f} %{show_mb(u['memory_max_mb'], 6, '')}{u['convert_ms']:>6.1f}"
    for r in rows:
        s = r["summary"]
        source = (r.get("source") or "mire")[:21]
        if s is None:
            log(f"{source:<22}{r['format']:<17}{r['fps']:>9.1f}{'—':>6}{r['kbps']:>8.1f}"
                f"{r.get('skipped') or 0:>9}{'—':>8}{'—':>10}{'—':>7}{'—':>7}{'—':>5}{load(r)}   (pi-sim, pas de bilan)")
            continue
        skipped = s["skipped"] if s.get("skipped") is not None else (r.get("skipped") or 0)
        decode = f"{s['decode_ms']:.1f}" if s.get("decode_ms") is not None else "—"
        draw = f"{s['draw_ms']:.1f}" if s.get("draw_ms") is not None else "—"
        calc = f"{s['calc_ms']:.1f}" if s.get("calc_ms") is not None else "—"
        log(f"{source:<22}{s['format']:<17}{s['fps']:>9.1f}{s['min_fps']:>6.1f}{s['kbps']:>8.1f}{skipped:>9}"
            f"{s['lost_percent']:>7.1f}%{decode:>10}{draw:>7}{calc:>7}{s['usb_percent']:>4.0f}%{load(r)}")
    log("calc. : ms de la calculatrice par image (décodage + écran + réception + USB) ; CPU Pi : % d'un cœur pour "
        "pi-sim (moyenne de l'essai) ; mém : Mo du processus au plus ; conv : décodage + conversion, ms par image")
    if any(r.get("stages") for r in rows):
        # Où passe le temps de pi-sim (images sautées : écart régulier ou reprises après un retard)
        log("")
        log(f"{'pi-sim, ms par image':<39}{'source':>8}{'envoi':>7}{'liaison':>9}{'palette':>9}{'service':>9}"
            f"{'libre':>7}{'retard':>8}{'max':>6}{'reprises':>10}{'écart':>7}{'prép.':>7}")
        for r in rows:
            st = r.get("stages")
            if not st or not st.get("images"):
                continue
            label = f"{(r.get('source') or 'mire')[:21]:<22}{r['format']:<17}"
            log(f"{label}{st['source']:>8.1f}{st['send']:>7.1f}{st['link']:>9.1f}{st['palette']:>9.1f}"
                f"{st['pump']:>9.1f}{st['idle']:>7.1f}{st['late']:>8.1f}{st['late_max']:>6.0f}{st['resets']:>10}"
                f"{stride_text(r.get('stride', 1)):>7}{r.get('prepare_seconds', 0.0):>6.1f}s")
        log("source : tuiles de l'image (cache, .numv ou conversion en direct) ; envoi : file de la liaison "
            "(liaison : attente de place, palette : PALETTE et son accusé) ; libre : attente de l'image suivante ; "
            "reprises : images sautées d'un coup après un retard ; écart : une image envoyée sur « écart » ; "
            "prép. : écran de préparation")


def check_file(path: str, fmt_name=None, log=print, dither=DEFAULT_DITHER) -> int:
    """video --check : le fichier est-il lisible ici, avec quel décodeur ?
    Ne cherche pas la calculatrice."""
    log(f"décodeurs : {decoders().describe()}")
    try:
        info = probe(path)
        begin = time.monotonic()
        tiles = open_tiles(path, fmt_name, log=log, dither=dither)
        payloads = tiles.payloads_at(0.0)
        first_ms = (time.monotonic() - begin) * 1000
    except (VideoError, OSError) as error:
        log(f"{path} : illisible ici ({error})")
        return 1
    duration = info.get("duration")
    images = info.get("images") or 0
    fmt = tiles.fmt
    log(f"{path} : lisible ({info['decoder']})")
    log(f"  durée {duration:.1f} s" if duration is not None else "  durée inconnue")
    if images:
        log(f"  {images} images")
    log(f"  format envoyé : {fmt.name} ; 1re image en {first_ms:.0f} ms, "
        f"{len(payloads or [])} tuiles, {sum(len(p) for p in payloads or [])} octets")
    return 0


def capture(path: str, out: str, fmt_name=None, at=0.0, dither=DEFAULT_DITHER, log=print) -> int:
    """video --check --capture : l'image de l'instant at, côte à côte, telle
    que la source la donne, avec l'ancienne conversion (palette fixe, tramage
    ordonné fort) et avec la nouvelle (palette du GIF ou adaptative, --dither),
    à l'échelle de l'écran (320 × 240). Sans calculatrice."""
    Image = _pil()
    if Image is None:
        log("Pillow manque : python -m pip install pillow")
        return 1
    from PIL import ImageDraw
    fmt = FORMATS[fmt_name or format_from_name(os.path.basename(path)) or DEFAULT_FORMAT]
    try:
        source = FileSource(path, fmt, log, raw=True).frame_at(at)
        # Formats palette : l'ancienne palette fixe ; YUV : le 16 bits de même taille
        before_fmt = fmt if fmt.bpp == 1 else FORMATS[f"{fmt.width}x{fmt.height}-16bits"]
        before = FileSource(path, before_fmt, log, adaptive=False).frame_at(at)
        after_source = FileSource(path, fmt, log, dither)
        after = after_source.frame_at(at)
    except (VideoError, OSError) as error:
        log(f"{path} : illisible ici ({error})")
        return 1
    if source is None or after is None:
        log(f"{path} : pas d'image à {at:.1f} s")
        return 1
    if fmt.scale == 2:
        source = source.resize((fmt.width * 2, fmt.height * 2), Image.NEAREST)
    panels = [("source", source),
              ("avant : palette fixe" if fmt.bpp == 1 else "16 bits (RGB565)", render(before, before_fmt))]
    label = "YUV 4:2:0" if fmt.yuv else "16 bits" if fmt.bpp == 2 else (
        "après : palette du GIF" if after_source._converter.kind == "gif" else f"après : adaptative, {dither}")
    panels.append((label, render(after, fmt, getattr(after, "palette", None))))
    band, gap = 16, 4
    sheet = Image.new("RGB", (3 * 320 + 2 * gap, 240 + band), (40, 40, 40))
    draw = ImageDraw.Draw(sheet)
    try:
        from PIL import ImageFont
        font = ImageFont.load_default(size=11)       # Pillow ≥ 10.1 : accents
    except (TypeError, OSError, ImportError):
        font = None
    for i, (text, image) in enumerate(panels):
        x = i * (320 + gap)
        sheet.paste(image, (x, band))
        draw.text((x + 4, 2), text, fill=(255, 255, 255), font=font)
    sheet.save(out)
    log(f"{out} : {fmt.name} à {at:.1f} s ; {' | '.join(text for text, _ in panels)}")
    return 0


def run_video(link, session, log, tiles, delta=False, fps=30, loop=False) -> int:
    """tiles : video.open_tiles(…), ouvert avant de chercher la calculatrice."""
    if not wait_connected(link, session, log):
        return 1
    fmt = tiles.fmt
    log(f"{tiles.name} en {fmt.name}{' en boucle' if loop else ''}, {fps} images/s au plus ; "
        "OK pause, ←/→ 5 s, Retour arrête ; Ctrl+C pour finir")
    try:
        result = Streamer(link, session, log, fmt, delta, fps).run(tiles, tiles.name, loop=loop)
    except VideoError as error:
        log(f"échec : {error}")
        return 1
    print_result(result, log)
    return 0

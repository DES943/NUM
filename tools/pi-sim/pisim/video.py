"""Vidéo vers la calculatrice (app Vidéo), canal 3, port 17 (§8.6).

pi-sim découpe chaque image en tuiles et les envoie aussi vite que la liaison
les prend (au plus --fps images par seconde) ; la calculatrice les dessine
directement à l'écran. DÉBUT et FIN passent par le canal 2 (confirmés) ; à la
FIN, la calculatrice renvoie son BILAN, affiché à côté des chiffres de
pi-sim.

Formats :
- 320x240-16bits : RGB565, tuiles de 16 × 15 (480 octets) ;
- 160x120-16bits : RGB565 agrandi ×2 par la calculatrice, tuiles de 16 × 15 ;
- 160x120-palette : palette fixe de 256 couleurs (cube 6 × 7 × 6 et 4 gris),
  agrandi ×2, tuiles de 32 × 30 compressées en LZ4 (coupées en deux tuiles de
  32 × 15 si elles ne tiennent pas).
Une tuile tient en 500 octets : 4 trames remplissent une écriture USB.

Sources :
- `stream` : mire générée (barres fixes, dégradé qui défile, compteur), sans
  aucun paquet ;
- `video FICHIER` : GIF ou dossier d'images (Pillow), vidéo (PyAV, paquet
  pip qui embarque le décodage, ou ffmpeg s'il est déjà installé).
"""

import os
import shutil
import subprocess
import time
import unicodedata

PORT_VIDEO = 17
TILE = 0x01
START = 0x10
END = 0x11
SUMMARY = 0x90
KEYFRAME = 0x91
TILE_HEADER = 12
MAX_TILE_PAYLOAD = 500
MAX_TILE_DATA = MAX_TILE_PAYLOAD - TILE_HEADER
SCALE2 = 0x40
LAST_OF_IMAGE = 0x80
RGB565, INDEXED, INDEXED_LZ4 = 0, 1, 2
UPLOAD_QUEUE = 16               # trames en attente côté pi-sim (USB : un lot bulk part pendant que le suivant se prépare)
REFRESH_SHARE = 30              # --delta : 1/30 des tuiles inchangées renvoyées à chaque image


class Format:
    def __init__(self, code, name, width, height, scale, bpp, tile, lz4):
        self.code, self.name = code, name
        self.width, self.height, self.scale = width, height, scale
        self.bpp = bpp                  # octets par pixel : 2 (RGB565) ou 1 (index)
        self.tile = tile                # (largeur, hauteur)
        self.lz4 = lz4


FORMATS = {
    "320x240-16bits": Format(0, "320x240-16bits", 320, 240, 1, 2, (16, 15), False),
    "160x120-16bits": Format(1, "160x120-16bits", 160, 120, 2, 2, (16, 15), False),
    "160x120-palette": Format(2, "160x120-palette", 160, 120, 2, 1, (32, 30), True),
}
FORMAT_NAMES = {f.code: f.name for f in FORMATS.values()}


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


def _lz4():
    try:
        import lz4.block
        return lz4.block
    except ImportError:
        return None


class Tiler:
    """Découpe des images (octets, ligne par ligne) en tuiles numérotées."""

    def __init__(self, fmt: Format, delta=False):
        self.fmt = fmt
        self.delta = delta
        self.image = 0
        self.serial = 0
        self._sent = {}                 # (x, y) -> données de la dernière tuile envoyée
        self._refresh = 0
        self._keyframe = True
        self._lz4 = _lz4() if fmt.lz4 else None

    def request_keyframe(self) -> None:
        self._keyframe = True

    def _raw(self, frame, x, y, w, h) -> bytes:
        stride, bpp = self.fmt.width * self.fmt.bpp, self.fmt.bpp
        return b"".join(frame[(y + r) * stride + x * bpp:(y + r) * stride + (x + w) * bpp]
                        for r in range(h))

    def _encode(self, x, y, w, h, raw):
        """[(x, y, w, h, codage, données)] : une tuile, ou deux moitiés."""
        scale = SCALE2 if self.fmt.scale == 2 else 0
        if self.fmt.bpp == 2:
            return [(x, y, w, h, RGB565 | scale, raw)]
        if self._lz4 is not None:
            packed = self._lz4.compress(raw, store_size=False)
            if len(packed) <= MAX_TILE_DATA and len(packed) < len(raw):
                return [(x, y, w, h, INDEXED_LZ4 | scale, packed)]
        if len(raw) <= MAX_TILE_DATA:
            return [(x, y, w, h, INDEXED | scale, raw)]
        half = h // 2
        return (self._encode(x, y, w, half, raw[:w * half])
                + self._encode(x, y + half, w, h - half, raw[w * half:]))

    def tiles(self, frame: bytes):
        """Charges utiles des tuiles d'une image (la dernière marquée)."""
        tw, th = self.fmt.tile
        chosen = []
        positions = [(x, y) for y in range(0, self.fmt.height, th)
                     for x in range(0, self.fmt.width, tw)]
        refresh_count = max(1, len(positions) // REFRESH_SHARE)
        for index, (x, y) in enumerate(positions):
            w, h = min(tw, self.fmt.width - x), min(th, self.fmt.height - y)
            raw = self._raw(frame, x, y, w, h)
            changed = self._sent.get((x, y)) != raw
            # Renouvellement tournant : répare peu à peu une tuile perdue
            rolling = (index - self._refresh) % len(positions) < refresh_count
            if not self.delta or self._keyframe or changed or rolling:
                chosen.append((x, y, w, h, raw))
                self._sent[(x, y)] = raw
        self._refresh = (self._refresh + refresh_count) % len(positions)
        self._keyframe = False
        if not chosen:                  # rien n'a changé : une tuile quand même
            x, y = positions[0]
            w, h = min(tw, self.fmt.width), min(th, self.fmt.height)
            chosen.append((x, y, w, h, self._raw(frame, x, y, w, h)))
        encoded = []
        for x, y, w, h, raw in chosen:
            encoded.extend(self._encode(x, y, w, h, raw))
        payloads = []
        for i, (x, y, w, h, coding, data) in enumerate(encoded):
            if i == len(encoded) - 1:
                coding |= LAST_OF_IMAGE
            payloads.append(tile_payload(self.image, self.serial, x, y, w, h, coding, data))
            self.serial = (self.serial + 1) & 0xFFFF
        self.image = (self.image + 1) & 0xFFFF
        return payloads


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
        if self.fmt.bpp == 2:
            return rgb565
        return lambda r, g, b: bytes([nearest_index(r, g, b)])

    def next_frame(self):
        fmt, bpp = self.fmt, self.fmt.bpp
        image = bytearray(self._bars)
        offset = (3 * self.frame_number) % self.CYCLE
        for y in range(self._bars_height, fmt.height):
            start = ((offset + y // 2) % self.CYCLE) * bpp
            image += self._long[start:start + fmt.width * bpp]
        self._draw_counter(image)
        self.frame_number += 1
        return bytes(image)

    def _draw_counter(self, image):
        fmt, bpp = self.fmt, self.fmt.bpp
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
        from PIL import Image
        return Image
    except ImportError:
        return None


class PilConverter:
    """Image Pillow -> octets au format de la calculatrice."""

    def __init__(self, fmt: Format):
        self.fmt = fmt
        self.Image = _pil()
        if self.Image is None:
            raise VideoError("Pillow manque : python -m pip install pillow")
        if fmt.bpp == 1:
            self._palette = self.Image.new("P", (1, 1))
            flat = [c for color in palette() for c in color]
            self._palette.putpalette(flat)

    def convert(self, image) -> bytes:
        Image = self.Image
        image = image.convert("RGB")
        if image.size != (self.fmt.width, self.fmt.height):
            image = _fit(image, self.fmt.width, self.fmt.height, Image)
        if self.fmt.bpp == 1:
            return image.quantize(palette=self._palette, dither=Image.Dither.FLOYDSTEINBERG).tobytes()
        from PIL import ImageChops
        r, g, b = image.split()
        high = ImageChops.add(r.point(lambda v: v & 0xF8), g.point(lambda v: v >> 5))
        low = ImageChops.add(g.point(lambda v: (v << 3) & 0xE0), b.point(lambda v: v >> 3))
        return Image.merge("LA", (low, high)).tobytes()   # petit-boutiste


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


class FileSource:
    """Images d'un fichier ou d'un dossier, au rythme de la vidéo :
    frame_at(t) renvoie l'image à afficher à l'instant t (s depuis le début),
    ou None à la fin. Les images sautées ne sont pas converties : les
    générateurs donnent (instant, fonction qui produit les octets)."""

    def __init__(self, path: str, fmt: Format, log=print):
        self.fmt = fmt
        self.name = unicodedata.normalize("NFKD", os.path.basename(path.rstrip("/\\")))[:32]
        self._converter = PilConverter(fmt) if _pil() is not None else None
        self._frames = None             # générateur de (instant, octets)
        self._path = path
        self._log = log
        self._open()

    def _open(self):
        path = self._path
        lower = path.lower()
        if os.path.isdir(path):
            self._frames = self._folder(path)
        elif lower.endswith((".gif", ".png", ".jpg", ".jpeg", ".bmp", ".webp")):
            self._frames = self._pillow(path)
        else:
            self._frames = self._video(path)
        self._current = next(self._frames, None)
        self._next = next(self._frames, None)
        self._converted = None

    def restart(self):
        self._open()

    def _need_pillow(self):
        if self._converter is None:
            raise VideoError("Pillow manque : python -m pip install pillow")

    def _folder(self, path):
        self._need_pillow()
        names = sorted(n for n in os.listdir(path)
                       if n.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")))
        if not names:
            raise VideoError(f"aucune image dans {path}")
        def load(name):
            with self._converter.Image.open(os.path.join(path, name)) as image:
                return self._converter.convert(image)
        for i, name in enumerate(names):
            yield i / 10.0, (lambda name=name: load(name))      # 10 images/s

    def _pillow(self, path):
        self._need_pillow()
        Image = self._converter.Image
        with Image.open(path) as image:
            t = 0.0
            frame = 0
            while True:
                try:
                    image.seek(frame)
                except EOFError:
                    return
                data = self._converter.convert(image)   # avant de passer à la suivante
                yield t, (lambda data=data: data)
                t += (image.info.get("duration") or 100) / 1000.0
                frame += 1

    def _video(self, path):
        try:
            import av
        except ImportError:
            av = None
        if av is not None:
            self._need_pillow()
            with av.open(path) as container:
                stream = container.streams.video[0]
                stream.thread_type = "AUTO"
                for frame in container.decode(stream):
                    if frame.time is None:
                        continue
                    yield frame.time, (lambda frame=frame: self._converter.convert(frame.to_image()))
            return
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise VideoError("pour lire une vidéo : python -m pip install av "
                             "(ou ffmpeg déjà installé) ; sinon un GIF ou un dossier d'images")
        yield from self._ffmpeg(ffmpeg, path)

    def _ffmpeg(self, ffmpeg, path):
        fmt = self.fmt
        rate = 30
        command = [ffmpeg, "-loglevel", "error", "-i", path, "-r", str(rate),
                   "-vf", f"scale={fmt.width}:{fmt.height}:force_original_aspect_ratio=decrease,"
                          f"pad={fmt.width}:{fmt.height}:(ow-iw)/2:(oh-ih)/2",
                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        size = fmt.width * fmt.height * 3
        with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
            index = 0
            while True:
                data = process.stdout.read(size)
                if len(data) < size:
                    return
                if self._converter is not None:
                    image = self._converter.Image.frombytes("RGB", (fmt.width, fmt.height), data)
                    yield index / rate, (lambda image=image: self._converter.convert(image))
                else:
                    yield index / rate, (lambda data=data: _rgb24_to_format(data, fmt))
                index += 1

    def frame_at(self, t: float):
        """Image à montrer à l'instant t (on saute celles qui sont passées) ;
        None à la fin."""
        while self._next is not None and self._next[0] <= t:
            self._current, self._next = self._next, next(self._frames, None)
        if self._current is None:
            return None
        if self._next is None and t > self._current[0] + 0.5:
            return None
        if self._converted is None or self._converted[0] is not self._current:
            self._converted = (self._current, self._current[1]())
        return self._converted[1]


def _rgb24_to_format(data: bytes, fmt: Format) -> bytes:
    out = bytearray()
    for i in range(0, len(data), 3):
        r, g, b = data[i], data[i + 1], data[i + 2]
        out += rgb565(r, g, b) if fmt.bpp == 2 else bytes([nearest_index(r, g, b)])
    return bytes(out)


# --- Envoi ---

def start_message(fmt: Format, name: str, delta: bool, loop: bool, fps: int) -> bytes:
    raw = unicodedata.normalize("NFKD", name).encode("utf-8")[:32]
    flags = (1 if delta else 0) | (2 if loop else 0)
    return (bytes([START, fmt.code]) + fmt.width.to_bytes(2, "little") + fmt.height.to_bytes(2, "little")
            + bytes([fmt.scale, flags, min(fps, 255), len(raw)]) + raw)


def end_message(images: int, tiles: int, milliseconds: int) -> bytes:
    return (bytes([END]) + images.to_bytes(4, "little") + tiles.to_bytes(4, "little")
            + milliseconds.to_bytes(4, "little"))


def parse_summary(data: bytes):
    """BILAN de la calculatrice (32 octets) -> dict, ou None."""
    if len(data) < 32 or data[0] != SUMMARY:
        return None
    u32 = lambda o: int.from_bytes(data[o:o + 4], "little")
    u16 = lambda o: int.from_bytes(data[o:o + 2], "little")
    duration = u32(1)
    result = {
        "duration_ms": duration, "images": u32(5), "bytes": u32(9), "tiles": u32(13),
        "lost": u32(17), "min_fps": u16(21) / 10, "format": FORMAT_NAMES.get(data[23], "?"),
        "width": u16(24), "height": u16(26), "usb_busy_ms": u32(28),
    }
    seconds = max(duration / 1000, 1e-6)
    result["fps"] = result["images"] / seconds
    result["kbps"] = result["bytes"] / 1024 / seconds
    total = result["tiles"] + result["lost"]
    result["lost_percent"] = 100 * result["lost"] / total if total else 0.0
    result["usb_percent"] = 100 * result["usb_busy_ms"] / max(duration, 1)
    return result


class Streamer:
    """Envoie une source à la calculatrice ; compte ce qui part."""

    def __init__(self, link, session, log, fmt: Format, delta=False, fps=30):
        self.link, self.session, self.log = link, session, log
        self.fmt = fmt
        self.tiler = Tiler(fmt, delta)
        self.delta = delta
        self.fps = max(1, fps)
        self.images = self.tiles = self.bytes = 0
        self.summary = None

    def pump(self):
        self.link.poll()
        self.session.tick()
        while (message := self.session.receive_normal()) is not None:
            port, data = message
            if port != PORT_VIDEO or not data:
                continue
            if data[0] == KEYFRAME:
                self.tiler.request_keyframe()
            elif data[0] == SUMMARY:
                self.summary = parse_summary(data)

    def _send_normal(self, data: bytes, timeout=3.0) -> bool:
        end = time.monotonic() + timeout
        while not self.session.send_normal(PORT_VIDEO, data):
            if time.monotonic() > end or not self.session.connected:
                return False
            self.pump()
            time.sleep(0.001)
        return True

    def send_image(self, frame: bytes) -> bool:
        for payload in self.tiler.tiles(frame):
            while self.link.queued_frames >= UPLOAD_QUEUE:
                self.pump()
                if not self.session.connected:
                    return False
            if not self.session.send_fast(PORT_VIDEO, payload):
                return False
            self.tiles += 1
            self.bytes += len(payload)
        self.images += 1
        return True

    def run(self, source, name: str, duration=None, loop=False, report=True) -> dict:
        """Envoie jusqu'à la fin de la source (ou duration secondes) ; renvoie
        les chiffres de pi-sim et le BILAN de la calculatrice."""
        if not self._send_normal(start_message(self.fmt, name, self.delta, loop, self.fps)):
            raise VideoError("DÉBUT non confirmé par la calculatrice")
        # Les tuiles attendent la confirmation du DÉBUT, qui remet à zéro les
        # comptes de la calculatrice
        end = time.monotonic() + 3.0
        while self.session.normal.pending and self.session.connected:
            if time.monotonic() > end:
                raise VideoError("DÉBUT non confirmé par la calculatrice")
            self.pump()
            time.sleep(0.001)
        self.link.always_active = True
        start = time.monotonic()
        last_report, images_at_report, bytes_at_report = start, 0, 0
        period = 1.0 / self.fps
        next_image = start
        last_frame = None
        try:
            while self.session.connected:
                now = time.monotonic()
                elapsed = now - start
                if duration is not None and elapsed >= duration:
                    break
                if now < next_image:
                    self.pump()
                    time.sleep(min(0.001, next_image - now))
                    continue
                next_image = max(next_image + period, now)
                if isinstance(source, TestPattern):
                    frame = source.next_frame()
                else:
                    frame = source.frame_at(elapsed)
                    if frame is None:
                        if not loop:
                            break
                        source.restart()
                        start = time.monotonic() - 0.0
                        continue
                if frame is last_frame:
                    self.pump()          # même image qu'avant (vidéo plus lente que --fps)
                    continue
                last_frame = frame
                if not self.send_image(frame):
                    break
                self.pump()
                if report and now - last_report >= 1.0:
                    span = now - last_report
                    print(f"\r  {(self.images - images_at_report) / span:5.1f} images/s  "
                          f"{(self.bytes - bytes_at_report) / 1024 / span:6.1f} Ko/s  "
                          f"{self.tiles} tuiles   ", end="", flush=True)
                    last_report, images_at_report, bytes_at_report = now, self.images, self.bytes
        except KeyboardInterrupt:
            pass
        sent_seconds = time.monotonic() - start
        if report:
            print()
        connected = self.session.connected
        if connected:
            # Ce qui attend encore part, puis la FIN et le BILAN en retour
            end = time.monotonic() + 2.0
            while self.link.queued_frames and time.monotonic() < end:
                self.pump()
            self.summary = None
            if self._send_normal(end_message(self.images, self.tiles, int(sent_seconds * 1000))):
                end = time.monotonic() + 3.0
                while self.summary is None and time.monotonic() < end and self.session.connected:
                    self.pump()
                    time.sleep(0.001)
        self.link.always_active = False
        return {
            "format": self.fmt.name, "seconds": sent_seconds, "images": self.images,
            "tiles": self.tiles, "bytes": self.bytes,
            "fps": self.images / max(sent_seconds, 1e-6),
            "kbps": self.bytes / 1024 / max(sent_seconds, 1e-6),
            "summary": self.summary,
        }


def print_result(result: dict, log) -> None:
    log(f"pi-sim : {result['images']} images, {result['tiles']} tuiles en {result['seconds']:.1f} s "
        f"({result['fps']:.1f} images/s, {result['kbps']:.1f} Ko/s)")
    s = result["summary"]
    if s is None:
        log("calculatrice : pas de bilan reçu (liaison fermée ?)")
        return
    log(f"calculatrice : {s['images']} images en {s['duration_ms'] / 1000:.1f} s, "
        f"{s['fps']:.1f} images/s en moyenne, {s['min_fps']:.1f} au minimum, {s['kbps']:.1f} Ko/s")
    log(f"               tuiles perdues {s['lost']} sur {s['tiles'] + s['lost']} ({s['lost_percent']:.1f} %), "
        f"format {s['format']} ({s['width']} x {s['height']}), service USB {s['usb_percent']:.0f} % du temps")


def wait_connected(link, session, log, timeout=30.0) -> bool:
    log("ouvrir l'app Vidéo sur la calculatrice…")
    end = time.monotonic() + timeout
    while not session.connected:
        if time.monotonic() > end:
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
        if not session.connected:
            break
    log("")
    describe = getattr(link, "describe", None)
    if describe is not None:
        log(f"liaison : USB par {describe()}")
    log(f"{'format':<17}{'images/s':>9}{'min':>6}{'Ko/s':>8}{'pertes':>9}{'USB':>6}   (calculatrice)")
    for r in rows:
        s = r["summary"]
        if s is None:
            log(f"{r['format']:<17}{r['fps']:>9.1f}{'—':>6}{r['kbps']:>8.1f}{'—':>9}{'—':>6}   (pi-sim, pas de bilan)")
        else:
            log(f"{r['format']:<17}{s['fps']:>9.1f}{s['min_fps']:>6.1f}{s['kbps']:>8.1f}"
                f"{s['lost_percent']:>8.1f}%{s['usb_percent']:>5.0f}%")
    return 0


def run_video(link, session, log, path, fmt_name, delta=False, fps=30, loop=False) -> int:
    fmt = FORMATS[fmt_name]
    try:
        source = FileSource(path, fmt, log)
    except (VideoError, OSError) as error:
        log(f"échec : {error}")
        return 1
    if not wait_connected(link, session, log):
        return 1
    log(f"{source.name} en {fmt.name}{' en boucle' if loop else ''}, {fps} images/s au plus ; Ctrl+C pour finir")
    try:
        result = Streamer(link, session, log, fmt, delta, fps).run(source, source.name, loop=loop)
    except VideoError as error:
        log(f"échec : {error}")
        return 1
    print_result(result, log)
    return 0

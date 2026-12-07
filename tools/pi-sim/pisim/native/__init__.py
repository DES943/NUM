"""Accélération optionnelle de la découpe en tuiles (pisim.video.Tiler).

Trois moteurs, du plus rapide au plus portable, qui donnent exactement la
même sortie (tests/test_native.py) :

- « natif » : numnative.c (+ LZ4 de ce dossier), compilé au premier usage
  par le compilateur C de la machine (cc, gcc ou clang : Mac, Linux, Pi) et
  chargé par ctypes, sans en-têtes Python ; gardé dans un cache
  (~/.cache/pisim ou ce dossier). Pas de compilateur (Windows, clé
  portable, Contrôle intelligent des applications) : on passe au suivant.
- « numpy » : si numpy est installé.
- « python » : Pillow seul, comme avant.

Choix : --natif oui|non|auto (variable PISIM_NATIF, héritée par les
processus de conversion). auto (défaut) : natif, sinon numpy, sinon
python ; non : numpy, sinon python ; oui : natif obligatoire (erreur
sinon). PISIM_MOTEUR=python|numpy|natif force un moteur (mesures).

Le LZ4 natif n'est pris que si un auto-test donne les mêmes octets que
python-lz4 (les versions de LZ4 peuvent différer) ; sinon python-lz4."""

import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = ("numnative.c", "lz4.c", "lz4hc.c")
HEADERS = ("lz4.h", "lz4hc.h")
ENGINES = ("natif", "numpy", "python")

_lock = threading.Lock()
_native = None          # objet _Native, False si indisponible
_native_error = ""
_numpy = None


class NativeUnavailable(RuntimeError):
    pass


def preference() -> str:
    value = os.environ.get("PISIM_NATIF", "auto").strip().lower()
    return value if value in ("oui", "non", "auto") else "auto"


def set_preference(value: str) -> None:
    """--natif : vaut pour ce processus et les processus de conversion."""
    if value not in ("oui", "non", "auto"):
        raise ValueError(value)
    os.environ["PISIM_NATIF"] = value
    if value == "oui":
        native()            # erreur tout de suite plutôt qu'au milieu d'une lecture


# --- Compilation ---

def _compiler():
    for name in (os.environ.get("CC"), "cc", "gcc", "clang"):
        if name and shutil.which(name):
            return shutil.which(name)
    return None


def _digest() -> str:
    h = hashlib.sha256()
    for name in SOURCES + HEADERS:
        with open(os.path.join(HERE, name), "rb") as f:
            h.update(f.read())
    h.update(sys.platform.encode())
    h.update((sysconfig.get_platform() or "").encode())
    return h.hexdigest()[:12]


def _cache_dirs():
    xdg = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return [os.path.join(HERE, "build"), os.path.join(xdg, "pisim")]


def _library_name() -> str:
    ext = ".dylib" if sys.platform == "darwin" else (".dll" if os.name == "nt" else ".so")
    return f"numnative-{_digest()}{ext}"


def _find_or_build() -> str:
    name = _library_name()
    for folder in _cache_dirs():
        path = os.path.join(folder, name)
        if os.path.exists(path):
            return path
    if os.name == "nt":
        raise NativeUnavailable("pas de compilation sous Windows (repli numpy ou Python)")
    cc = _compiler()
    if cc is None:
        raise NativeUnavailable("pas de compilateur C (cc, gcc, clang)")
    errors = []
    for folder in _cache_dirs():
        try:
            os.makedirs(folder, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".numnative-", suffix=".tmp", dir=folder)
            os.close(fd)
        except OSError as e:
            errors.append(f"{folder} : {e}")
            continue
        cmd = [cc, "-O3", "-fPIC", "-shared", "-o", tmp] + [os.path.join(HERE, s) for s in SOURCES]
        if sys.platform == "darwin":
            cmd.insert(1, "-dynamiclib")
        try:
            done = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.SubprocessError) as e:
            os.unlink(tmp)
            raise NativeUnavailable(f"compilation impossible : {e}")
        if done.returncode != 0:
            os.unlink(tmp)
            raise NativeUnavailable("échec de compilation : " + (done.stderr or done.stdout).strip()[:300])
        path = os.path.join(folder, name)
        os.replace(tmp, path)           # atomique : plusieurs processus peuvent compiler en même temps
        return path
    raise NativeUnavailable("aucun dossier de cache inscriptible : " + " ; ".join(errors))


# --- Moteur natif ---

_u8p = ctypes.c_char_p


class _Native:
    name = "natif"

    def __init__(self, path):
        lib = ctypes.CDLL(path)
        c_int, vp = ctypes.c_int, ctypes.c_void_p
        lib.nn_version.restype = c_int
        lib.nn_scores.argtypes = [vp, c_int, c_int, c_int, c_int, c_int, c_int, c_int, vp, vp, vp, vp]
        lib.nn_scores.restype = c_int
        lib.nn_picture.argtypes = [vp, c_int, c_int, c_int, vp, vp]
        lib.nn_picture.restype = None
        lib.nn_copy_box.argtypes = [vp, vp, c_int, c_int, c_int, c_int, c_int, c_int]
        lib.nn_copy_box.restype = None
        lib.nn_raw.argtypes = [vp, c_int, c_int, c_int, c_int, c_int, c_int, c_int, c_int, vp]
        lib.nn_raw.restype = c_int
        lib.nn_changed.argtypes = [vp, vp, vp, c_int, c_int, c_int, c_int, c_int, c_int, vp]
        lib.nn_changed.restype = None
        lib.nn_mark_sent.argtypes = [vp, vp, c_int, c_int, c_int, c_int, c_int, c_int, c_int, c_int]
        lib.nn_mark_sent.restype = None
        lib.nn_commit.argtypes = [vp, vp, vp, vp, vp, c_int, c_int, c_int, c_int, c_int, c_int, c_int,
                                  vp, c_int, vp, vp]
        lib.nn_commit.restype = c_int
        lib.nn_lz4_bound.argtypes = [c_int]
        lib.nn_lz4_bound.restype = c_int
        lib.nn_lz4.argtypes = [vp, c_int, vp, c_int, c_int]
        lib.nn_lz4.restype = c_int
        self.lib = lib
        self.path = path
        self.lz4_ok = self._cached_lz4_check()

    def _cached_lz4_check(self) -> bool:
        """Auto-test LZ4 une fois par version de python-lz4 (chaque
        processus de conversion le relirait sinon)."""
        try:
            import lz4
            marker = f"{self.path}.lz4-{lz4.library_version_string()}"
        except (ImportError, AttributeError):
            return False
        try:
            with open(marker) as f:
                return f.read().strip() == "1"
        except OSError:
            pass
        ok = self._check_lz4()
        try:
            with open(marker, "w") as f:
                f.write("1" if ok else "0")
        except OSError:
            pass
        return ok

    @staticmethod
    def _addr(buffer):
        """Adresse d'un bytes, bytearray ou memoryview (sans copie)."""
        if isinstance(buffer, bytes):
            return ctypes.cast(ctypes.c_char_p(buffer), ctypes.c_void_p)
        return ctypes.addressof(ctypes.c_char.from_buffer(buffer))

    def _check_lz4(self) -> bool:
        try:
            import lz4.block
        except ImportError:
            return False
        import random
        rng = random.Random(3)
        samples = [bytes(range(256)) * 4, b"\x00" * 960, bytes((i * 7919) % 251 for i in range(960)),
                   bytes((i // 3) % 17 for i in range(768)), b"", b"ab" * 240 + bytes(range(200, 255))]
        # Données proches des tuiles (peu de valeurs différentes) : c'est là
        # que deux versions de LZ4 divergent
        samples += [bytes(rng.randrange(k) for _ in range(rng.randrange(64, 1024))) for k in (2, 4, 8, 16, 64)
                    for _ in range(8)]
        for data in samples:
            for level in (0, 9, 12):
                expected = (lz4.block.compress(data, store_size=False, mode="high_compression", compression=level)
                            if level else lz4.block.compress(data, store_size=False))
                if self.compress(data, level) != expected:
                    return False
        return True

    def compress(self, raw: bytes, hc_level: int):
        bound = self.lib.nn_lz4_bound(len(raw))
        out = ctypes.create_string_buffer(max(1, bound))
        n = self.lib.nn_lz4(self._addr(raw), len(raw), out, bound, hc_level)
        return out.raw[:n]

    def picture(self, frame, kind, width, height, palette):
        out = bytearray(width * height * (1 if kind == 2 else 3))
        self.lib.nn_picture(self._addr(frame), kind, width, height,
                            self._addr(palette) if palette else None, self._addr(out))
        return out

    def scores(self, frame, kind, width, height, tile, block, palette, reference):
        """(image à comparer, sommes des canaux du bloc le plus différent
        par tuile) ou None si les blocs ne pavent pas l'image."""
        tw, th = tile
        cw, ch = block
        columns, lines = -(-width // tw), -(-height // th)
        picture = bytearray(len(reference))
        scores = (ctypes.c_uint32 * (columns * lines))()
        status = self.lib.nn_scores(self._addr(frame), kind, width, height, tw, th, cw, ch,
                                    self._addr(palette) if palette else None, self._addr(reference),
                                    self._addr(picture), scores)
        if status != 0:
            return None
        return picture, list(scores)

    def copy_box(self, picture, reference, width, bands, x, y, w, h):
        self.lib.nn_copy_box(self._addr(picture), self._addr(reference), width, bands, x, y, w, h)

    def changed(self, frame, sent, known, kind, bpp, width, height, tile) -> bytearray:
        """Un octet par tuile : 1 si elle diffère du dernier envoi."""
        out = bytearray(len(known))
        self.lib.nn_changed(self._addr(frame), self._addr(sent), self._addr(known), kind, bpp, width, height,
                            tile[0], tile[1], self._addr(out))
        return out

    def commit(self, frame, sent, known, picture, reference, bands, kind, bpp, width, height, tile, indices):
        """Tuiles choisies : leurs données brutes (liste de bytes), et l'état
        « envoyé » et la référence mis à jour, en un appel."""
        count = len(indices)
        if count == 0:
            return []
        idx = (ctypes.c_int32 * count)(*indices)
        lengths = (ctypes.c_int32 * count)()
        out = ctypes.create_string_buffer(len(frame) + 16)
        total = self.lib.nn_commit(self._addr(frame), self._addr(sent), self._addr(known),
                                   self._addr(picture) if picture is not None else None,
                                   self._addr(reference) if reference is not None else None, bands,
                                   kind, bpp, width, height, tile[0], tile[1], idx, count, out, lengths)
        data = out.raw[:total]
        raws, at = [], 0
        for n in lengths:
            raws.append(data[at:at + n])
            at += n
        return raws

    def mark_sent(self, frame, sent, kind, bpp, width, height, x, y, w, h) -> None:
        self.lib.nn_mark_sent(self._addr(frame), self._addr(sent), kind, bpp, width, height, x, y, w, h)

    def raw(self, frame, kind, bpp, width, height, x, y, w, h) -> bytes:
        size = w * h * bpp if kind != 2 else w * h + 2 * ((x + w) // 2 - x // 2) * (h // 2)
        out = ctypes.create_string_buffer(max(1, size))
        n = self.lib.nn_raw(self._addr(frame), kind, bpp, width, height, x, y, w, h, out)
        return out.raw[:n]


# --- Moteur numpy ---

class _Numpy:
    name = "numpy"
    lz4_ok = False

    def __init__(self, np):
        self.np = np
        self._lut565 = None

    def picture(self, frame, kind, width, height, palette):
        np = self.np
        if kind == 2:
            return bytearray(memoryview(frame)[:width * height])
        if kind == 0:
            if self._lut565 is None:
                v = np.arange(65536, dtype=np.uint32)
                lut = np.empty((65536, 3), dtype=np.uint8)
                lut[:, 0] = ((v >> 11) & 31) * 255 // 31
                lut[:, 1] = ((v >> 5) & 63) * 255 // 63
                lut[:, 2] = (v & 31) * 255 // 31
                self._lut565 = lut
            pixels = np.frombuffer(frame, dtype="<u2", count=width * height)
            return bytearray(self._lut565[pixels].tobytes())
        table = np.frombuffer(bytes(palette), dtype=np.uint8).reshape(256, 3)
        pixels = np.frombuffer(frame, dtype=np.uint8, count=width * height)
        return bytearray(table[pixels].tobytes())

    def scores(self, frame, kind, width, height, tile, block, palette, reference):
        np = self.np
        tw, th = tile
        cw, ch = block
        if width % cw or height % ch or tw % cw or th % ch:
            return None
        bands = 1 if kind == 2 else 3
        picture = self.picture(frame, kind, width, height, palette)
        a = np.frombuffer(picture, dtype=np.uint8).reshape(height, width, bands).astype(np.int16)
        b = np.frombuffer(reference, dtype=np.uint8).reshape(height, width, bands).astype(np.int16)
        diff = np.abs(a - b).astype(np.uint32)
        sums = diff.reshape(height // ch, ch, width // cw, cw, bands).sum(axis=(1, 3), dtype=np.uint64)
        n = cw * ch
        multiplier = int(float(1 << 30) * 4.0 / float((1 << 8) * n))
        cells = (((sums + n // 2) * multiplier) >> 24).sum(axis=2)          # somme des canaux
        per_x, per_y = tw // cw, th // ch
        columns, lines = -(-width // tw), -(-height // th)
        gy, gx = cells.shape
        padded = np.zeros((lines * per_y, columns * per_x), dtype=cells.dtype)
        padded[:gy, :gx] = cells
        best = padded.reshape(lines, per_y, columns, per_x).max(axis=(1, 3))
        return picture, [int(v) for v in best.ravel()]

    def copy_box(self, picture, reference, width, bands, x, y, w, h):
        stride = width * bands
        for r in range(y, y + h):
            at = r * stride + x * bands
            reference[at:at + w * bands] = picture[at:at + w * bands]

    def raw(self, frame, kind, bpp, width, height, x, y, w, h):
        return None                     # le Python fait déjà des tranches (rapide)


def native():
    """Le moteur natif (compilé si besoin) ; NativeUnavailable sinon."""
    global _native, _native_error
    with _lock:
        if _native is None:
            try:
                lib = _Native(_find_or_build())
                if lib.lib.nn_version() != 1:
                    raise NativeUnavailable("version du module natif inattendue")
                _native = lib
            except (NativeUnavailable, OSError, AttributeError) as e:
                _native, _native_error = False, str(e)
        if _native is False:
            raise NativeUnavailable(_native_error)
        return _native


def numpy_engine():
    global _numpy
    if _numpy is None:
        try:
            import numpy
            _numpy = _Numpy(numpy)
        except ImportError:
            _numpy = False
    return _numpy or None


def engine(name=None):
    """Moteur à utiliser : None = python (code Pillow d'origine)."""
    forced = name or os.environ.get("PISIM_MOTEUR", "").strip().lower()
    if forced == "python":
        return None
    if forced == "natif":
        return native()
    if forced == "numpy":
        found = numpy_engine()
        if found is None:
            raise NativeUnavailable("numpy n'est pas installé")
        return found
    choice = preference()
    if choice in ("oui", "auto"):
        try:
            return native()
        except NativeUnavailable:
            if choice == "oui":
                raise
    return numpy_engine()


def describe() -> str:
    """Une ligne pour les journaux : quel moteur, et pourquoi."""
    try:
        chosen = engine()
    except NativeUnavailable as e:
        return f"moteur : indisponible ({e})"
    if chosen is None:
        why = "" if preference() == "non" else f" (natif : {_native_error or 'non demandé'} ; numpy absent)"
        return "moteur de tuiles : python" + why
    if chosen.name == "natif":
        return "moteur de tuiles : natif" + ("" if chosen.lz4_ok else " (LZ4 : python-lz4, versions différentes)")
    return f"moteur de tuiles : numpy (natif : {_native_error or 'non demandé'})"

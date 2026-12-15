"""Interface locale du moteur. Une seule simulation par monde."""
import ctypes as c
from pathlib import Path
import threading
import zlib

ROOT = Path(__file__).resolve().parent
LIMIT = 43_000_000
lib = c.CDLL(str(ROOT / "build" / "strates.so"))
P, U, I, S = c.c_void_p, c.c_uint32, c.c_int, c.c_char_p
for name, restype, args in [
    ("create", P, [U]), ("freeplay", None, [P]), ("close", None, [P]),
    ("step", None, [P, U, U, I, U, U]),
    ("mode", I, [P, I]), ("rules", None, [P, I]), ("labels", None, [P, S]),
    ("export", I, [P, I, P, I]), ("import", I, [P, S, I]),
    ("frame", I, [P, I, I, I, I, I, P]),
    ("lobby", I, [P, I, I, I, I, S, S, P])
]:
    f = getattr(lib, "strates_" + name)
    f.restype, f.argtypes = restype, args
# Ajouté pour la reconnexion : absent d'un strates.so plus ancien
HAS_SAY = hasattr(lib, "strates_say")
if HAS_SAY:
    lib.strates_say.restype, lib.strates_say.argtypes = None, [P, I, S, I]


class Engine:
    def __init__(self, seed=71203):
        self.ptr = lib.strates_create(seed)
        self.lock = threading.Lock()
        self.world = c.create_string_buffer(600_000)
        self.video = c.create_string_buffer(48000)

    def close(self):
        with self.lock:
            if self.ptr:
                lib.strates_close(self.ptr)
                self.ptr = None

    def mode(self, view=0):
        with self.lock:
            return lib.strates_mode(self.ptr, view)

    def labels(self, names):
        with self.lock:
            lib.strates_labels(self.ptr, "|".join(names).encode("ascii"))

    def say(self, view, message, ticks=45):
        """Ligne de message du joueur view (0 hôte, 1 invité), ~ticks/30 s."""
        if HAS_SAY:
            with self.lock:
                lib.strates_say(self.ptr, view, message.encode("ascii", "replace"), ticks)

    def rules(self, difficulty):
        with self.lock:
            lib.strates_rules(self.ptr, difficulty)

    def freeplay(self):
        with self.lock:
            lib.strates_freeplay(self.ptr)

    def step(self, a, b=0, coop=False, ap=0, bp=0):
        with self.lock:
            lib.strates_step(self.ptr, a, b, coop, ap, bp)

    def snapshot(self, full=True):
        with self.lock:
            n = lib.strates_export(self.ptr, full, self.world, len(self.world))
            if n < 0:
                if -n > LIMIT:
                    raise ValueError("Monde trop volumineux")
                self.world = c.create_string_buffer(-n)
                n = lib.strates_export(self.ptr, full, self.world, len(self.world))
                if n < 0:
                    raise ValueError("Taille de sauvegarde instable")
            data = self.world[:n]
        return zlib.compress(data, 1)

    def restore(self, compressed, require_full=False):
        decoder = zlib.decompressobj()
        data = decoder.decompress(compressed, LIMIT)
        if not decoder.eof or decoder.unused_data or (require_full and data[8:12] != b"\1\0\0\0"):
            raise ValueError("État incomplet ou trop grand")
        with self.lock:
            if not lib.strates_import(self.ptr, data, len(data)):
                raise ValueError("Monde incompatible ou endommagé")

    def frame(self, view, seq, mtu, full, radius=33, lobby=None):
        with self.lock:
            if lobby is None:
                n = lib.strates_frame(self.ptr, view, seq, mtu, full, radius, self.video)
            else:
                choice, label, code = lobby
                n = lib.strates_lobby(self.ptr, seq, mtu, full, choice,
                                      label.encode(), code.encode(), self.video)
            if n < 0:
                raise ValueError("MTU NUM Link trop petit")
            return self.video[:n]


def packets(data):
    i = 0
    while i < len(data):
        size = data[i] | data[i+1] << 8
        yield data[i+2:i+2+size]
        i += size + 2

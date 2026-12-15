"""Pont C++17 et sauvegardes locales de Veillées."""

import ctypes as c
import os
import secrets
from pathlib import Path
import struct
import threading
import time
import zlib

ROOT = Path(__file__).resolve().parent
SAVES = ROOT.parents[1] / "saves" / "veillees"
lib = c.CDLL(str(ROOT / "build" / "veillees.so"))
P, I, U, S = c.c_void_p, c.c_int, c.c_uint32, c.c_char_p
for name, ret, args in [
    ("new", P, []),
    ("free", None, [P]),
    ("screen", P, []),
    ("destroy", None, [P]),
    ("join", None, [P, I, I, I, U, U]),
    ("leave", None, [P, I]),
    ("casual", None, [P, I]),
    ("key", None, [P, I, U, U]),
    ("step", None, [P, I]),
    ("notice", None, [P, S]),
    ("changed", I, [P]),
    ("action", I, [P, I]),
    ("record", I, [P, P]),
    ("load", I, [P, S, I]),
    ("summary", I, [P, P]),
    ("send", I, [P, I, P]),
    ("receive", I, [P, S, I]),
    ("draw", None, [P, P]),
    ("title", None, [P, I, I, S]),
    ("frame", I, [P, I, I, I, P]),
]:
    f = getattr(lib, "v_" + name)
    f.restype = ret
    f.argtypes = args
# Ajouté pour la reconnexion : absent d'un veillees.so plus ancien
HAS_SCREEN_NOTE = hasattr(lib, "v_screen_note")
if HAS_SCREEN_NOTE:
    lib.v_screen_note.restype, lib.v_screen_note.argtypes = None, [P, S]


class Keys:
    """Les impulsions survivent aux relâchements entre deux pas de 33 ms."""

    def __init__(self):
        self.lock = threading.Lock()
        self.held = self.press = self.at = 0

    def put(self, mask, pulses=0):
        with self.lock:
            self.press |= mask & ~self.held | pulses
            self.held, self.at = mask, time.monotonic()

    def take(self):
        with self.lock:
            if time.monotonic() - self.at > 0.38:
                self.held = self.press = 0
            data = self.held, self.press
            self.press = 0
            return data


class Display:
    def __init__(self):
        self.ptr = lib.v_screen()
        self.out = c.create_string_buffer(48000)

    def close(self):
        if self.ptr:
            lib.v_destroy(self.ptr)
            self.ptr = None

    def title(self, page, cursor, rows):
        lib.v_title(self.ptr, page, cursor, "\n".join(rows).encode())

    def draw(self, game=None, data=None, note=None):
        if data is not None and not lib.v_receive(self.ptr, data, len(data)):
            raise ValueError("État réseau invalide")
        if note and HAS_SCREEN_NOTE:
            lib.v_screen_note(self.ptr, note.encode())
        lib.v_draw(self.ptr, game.ptr if game else None)

    def encode(self, seq, mtu, full):
        n = lib.v_frame(self.ptr, seq, mtu, full, self.out)
        if n < 0:
            raise ValueError("MTU invalide")
        return self.out[:n]


class World:
    def __init__(self, job=0, color=0, easy=False, data=None):
        self.ptr = lib.v_new()
        self.buf = c.create_string_buffer(16384)
        if data is not None:
            if not lib.v_load(self.ptr, data, len(data)):
                self.close()
                raise ValueError("Version ou données invalides")
        else:
            lib.v_casual(self.ptr, easy)
            self.join(0, job, color)

    def close(self):
        if self.ptr:
            lib.v_free(self.ptr)
            self.ptr = None

    def join(self, i, job, color, identity=bytes(8)):
        lib.v_join(self.ptr, i, job, color, *struct.unpack("<II", identity))

    def leave(self, i):
        lib.v_leave(self.ptr, i)

    def step(self, keys=(0, 0), online=False):
        lib.v_key(self.ptr, 0, *keys)
        lib.v_step(self.ptr, online)
        return lib.v_action(self.ptr, 0)

    def note(self, text):
        lib.v_notice(self.ptr, text.encode())

    def state(self, i):
        return self.buf[: lib.v_send(self.ptr, i, self.buf)]

    def record(self):
        return self.buf[: lib.v_record(self.ptr, self.buf)]

    def summary(self):
        lib.v_summary(self.ptr, self.buf)
        return self.buf.value.decode()


MAGIC = b"VEILLEES\x01"


class Library:
    """Une copie précédente valide. Un fichier inconnu n'est jamais remplacé."""

    def __init__(self, path=SAVES):
        self.path = Path(path)

    def file(self, i):
        if not 0 <= i < 4:
            raise ValueError("Numéro de partie inconnu")
        return self.path / f"voyage-{i + 1}.sav"

    @staticmethod
    def read(path):
        if path.stat().st_size > 4096:
            raise ValueError("Taille de partie invalide")
        raw = path.read_bytes()
        body = raw[len(MAGIC) + 4 :]
        if not raw.startswith(MAGIC) or raw[len(MAGIC) : len(MAGIC) + 4] != struct.pack(
            "<I", zlib.crc32(body)
        ):
            raise ValueError("Partie endommagée")
        return World(data=body)

    def load(self, i):
        f = self.file(i)
        for path in (f, f.with_suffix(".bak")):
            if not path.exists():
                continue
            try:
                return self.read(path), path != f
            except ValueError:
                pass
        if f.exists() or f.with_suffix(".bak").exists():
            raise ValueError("Illisible / conservée")
        return None, False

    def identity(self):
        # Un identifiant de personnage local, sans droit de connexion.
        self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.path / "personnage.bin"
        if not path.exists():
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(secrets.token_bytes(8))
            tmp.replace(path)
        key = path.read_bytes()
        if len(key) != 8:
            raise ValueError("Identifiant de personnage invalide")
        return key

    def slots(self):
        rows = []
        for i in range(4):
            try:
                world, recovered = self.load(i)
                if world:
                    rows.append(
                        ("Secours" if recovered else world.summary().split("|")[0])
                        + "|"
                        + world.summary().split("|")[1]
                    )
                    world.close()
                else:
                    rows.append("Nouveau voyage|Libre")
            except (ValueError, OSError):
                rows.append("Fichier illisible|Conservé")
        return rows

    def archive(self, i):
        f = self.file(i)
        copy = f.with_suffix(".bak")
        if not (f.exists() or copy.exists()):
            return
        dest = self.path / "archives" / str(time.time_ns())
        dest.mkdir(parents=True)
        for path in (copy, f):
            if path.exists():
                path.rename(dest / path.name)

    def save(self, i, game):
        f = self.file(i)
        self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        body = game.record()
        raw = MAGIC + struct.pack("<I", zlib.crc32(body)) + body
        if f.exists():
            try:
                previous = self.read(f)
            except ValueError:
                # Conserver aussi le fichier défectueux si on a pu lire le secours.
                self.read(f.with_suffix(".bak")).close()
                old = f.with_suffix(f".{time.time_ns()}.invalide")
            else:
                same = previous.record() == body
                previous.close()
                if same:
                    return
                old = f.with_suffix(".bak")
        else:
            old = None
        tmp = f.with_suffix(".tmp")
        with tmp.open("wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if old:
            f.replace(old)
        tmp.replace(f)
        if os.name == "posix":
            fd = os.open(self.path, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

"""Index des mondes. Le nom du fichier identifie le monde, sans index à synchroniser."""
from dataclasses import dataclass
from pathlib import Path
import secrets
import struct
import zlib

LEVELS = ("Facile", "Normal", "Difficile")
OLD = 0x53545203
VERSION = 0x53545204


@dataclass(frozen=True)
class World:
    path: Path
    seed: int
    title: str
    valid: bool = True


def describe(path):
    try:
        # Only read the prefix, never inflate an entire save to display its title.
        with path.open("rb") as f:
            data = zlib.decompressobj().decompress(f.read(4096), 40)
        magic, _, full, _, seed, ticks, _, _, difficulty, creative = struct.unpack("<10I", data)
        if full != 1 or magic not in (OLD, VERSION):
            raise ValueError()
        if magic == OLD:
            mode = "Ancien"
        else:
            mode = "Creatif" if creative else LEVELS[difficulty]
        return World(path, seed, f"Monde {seed}|{mode}  J{1+ticks//14400}")
    except (OSError, ValueError, IndexError, struct.error, zlib.error):
        return World(path, 0, path.stem[:21]+"|Illisible", False)


def worlds(folder):
    files = sorted(folder.glob("monde-*.strates"), key=lambda f: f.stat().st_mtime_ns, reverse=True)
    return [describe(f) for f in files]


def new_seed(folder):
    while True:
        seed = 100000 + secrets.randbelow(900000)
        if not (folder / f"monde-{seed}.strates").exists():
            return seed

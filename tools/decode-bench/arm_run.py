"""Exécute arm_bench.cpp (compilé pour Cortex-M7) dans unicorn et compte
les instructions par image, et les appels à memcpy.

    python arm_run.py IMAGE.bin ADRESSE_decode_all ADRESSE_memcpy TUILES IMAGES

unicorn n'est pas une dépendance de pi-sim : un venv à part suffit
(pip install unicorn)."""

import struct
import sys

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

BASE = 0x10000
BLOB = 0x400000
STACK = 0x7F0000
DONE = 0x7FFF00


def main():
    image, entry, memcpy_at, tiles_path, images = sys.argv[1], int(sys.argv[2], 16), int(sys.argv[3], 16), \
        sys.argv[4], int(sys.argv[5])
    code = open(image, "rb").read()
    data = open(tiles_path, "rb").read()
    count = struct.unpack_from("<I", data)[0]
    blob = data[4:]
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0, 0x800000)
    uc.mem_write(BASE, code)
    uc.mem_write(BLOB, blob)
    uc.mem_write(DONE, b"\x00\xbf\x00\xbf")          # nop ; nop
    counts = {"instructions": 0, "memcpy": 0}

    def on_code(uc_, address, size, user):
        counts["instructions"] += 1
        if address == memcpy_at:
            counts["memcpy"] += 1
    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.reg_write(UC_ARM_REG_R0, BLOB)
    uc.reg_write(UC_ARM_REG_R1, count)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, DONE | 1)
    uc.emu_start(entry | 1, DONE)
    result = uc.reg_read(UC_ARM_REG_R0)
    print(f"{counts['instructions'] / images / 1e6:.3f} M instructions par image, "
          f"{counts['memcpy'] / images:.0f} appels à memcpy par image (contrôle {result})")


if __name__ == "__main__":
    main()

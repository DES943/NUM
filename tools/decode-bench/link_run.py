"""Exécute link_bench.cpp (Cortex-M7) dans unicorn et répartit les
instructions par fonction (symboles de l'ELF).

    python link_run.py BANC.elf BANC.bin FLUX IMAGES [PAQUETS_PAR_SERVICE]
"""

import bisect
import struct
import subprocess
import sys
from collections import Counter

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP

BASE = 0x10000
BLOB = 0x400000
STACK = 0x7F0000
DONE = 0x7FFF00


def symbols(elf):
    out = subprocess.run(["arm-none-eabi-nm", "-C", "-S", elf], capture_output=True, text=True).stdout
    table = []
    for line in out.splitlines():
        parts = line.split(" ", 3)
        if len(parts) == 4 and parts[2] in "tTwW":
            table.append((int(parts[0], 16) & ~1, int(parts[1], 16), parts[3]))
    table.sort()
    return table


def main():
    elf, image, stream_path, images = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    per_service = int(sys.argv[5]) if len(sys.argv) > 5 else 36
    table = symbols(elf)
    starts = [t[0] for t in table]
    entry = next(a for a, _, n in table if n == "link_all")
    code = open(image, "rb").read()
    data = open(stream_path, "rb").read()
    length = struct.unpack_from("<I", data)[0]
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0, 0x1000000)
    uc.mem_write(BASE, code)
    uc.mem_write(BLOB, data[4:])
    uc.mem_write(DONE, b"\x00\xbf\x00\xbf")
    counts = Counter()

    def on_code(uc_, address, size, user):
        i = bisect.bisect_right(starts, address) - 1
        name = table[i][2] if i >= 0 and address < table[i][0] + table[i][1] else "?"
        counts[name] += 1
    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.reg_write(UC_ARM_REG_R0, BLOB)
    uc.reg_write(UC_ARM_REG_R1, length)
    uc.reg_write(UC_ARM_REG_R2, per_service)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, DONE | 1)
    uc.emu_start(entry | 1, DONE)
    frames = uc.reg_read(UC_ARM_REG_R0)
    total = sum(counts.values())
    print(f"{length / images / 1024:.1f} Ko par image, {frames} trames, "
          f"{total / images / 1e6:.3f} M instructions par image ({total / length:.1f} par octet)")
    for name, n in counts.most_common(12):
        print(f"  {n / images / 1e6:7.3f} M  {100 * n / total:5.1f} %  {name}")


if __name__ == "__main__":
    main()

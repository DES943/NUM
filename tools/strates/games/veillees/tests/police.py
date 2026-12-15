"""Reproduire l'extrait latin de la police 6 × 10 du système NUM."""

from pathlib import Path

src = Path(__file__).resolve().parents[5] / "kandinsky/fonts/TinyFont.bdf"
data = {}
for part in src.read_text().split("STARTCHAR ")[1:]:
    number = int(part.split("ENCODING ")[1].splitlines()[0])
    rows = part.split("BITMAP\n")[1].split("ENDCHAR")[0].split()
    if not 32 <= number < 256:
        continue
    assert len(rows) == 10
    data[number] = [int(x, 16) for x in rows]
out = Path(__file__).resolve().parents[1] / "src/police.inc"
with out.open("w") as f:
    print("// X11 misc-fixed 6x10, domaine public. Généré par tests/police.py.", file=f)
    for i in range(32, 256):
        print("{" + ",".join(str(x) for x in data.get(i, data[63])) + "},", file=f)

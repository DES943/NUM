"""Mise à jour de NUM par le module (pisim/flash.py, pisim/maj.py) : image,
mode examen, garde-fous de « num flash » contre un faux dfu-util, service
du port 25 contre un faux Labo."""
import json
import os
import stat
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from pisim import flash, maj

REPO = Path(__file__).resolve().parents[3]
REAL_IMAGE = REPO / "builds" / "device" / "slotA" / "epsilon.A.bin"


def make_image(size=0x12000, name=b"NUM 1.2.3", patch=b"abc1234", start=0x90068791, stack=0x2003FFF8):
    data = bytearray(b"\xff" * 8 + bytes(size - 8))
    data[0x08:0x0C] = flash.KERNEL_MAGIC.to_bytes(4, "little")
    data[0x0C:0x14] = b"15.5.0\0\0"
    data[0x14:0x1C] = patch.ljust(8, b"\0")
    data[0x1C:0x20] = flash.KERNEL_MAGIC.to_bytes(4, "little")
    data[0x20:0x24] = stack.to_bytes(4, "little")
    data[0x24:0x28] = start.to_bytes(4, "little")
    data[0x10000:0x10004] = flash.USERLAND_MAGIC.to_bytes(4, "little")
    data[0x10050:0x10054] = flash.UPSILON_MAGIC.to_bytes(4, "little")
    data[0x10054:0x10064] = name.ljust(16, b"\0")
    for i in range(0x10100, size):
        data[i] = (i * 7) & 0xFF
    return bytes(data)


# ---------- Image ----------

def test_real_image_is_accepted():
    if not REAL_IMAGE.exists():
        pytest.skip("pas d'image construite")
    info = flash.inspect_image(REAL_IMAGE.read_bytes())
    assert info.name.startswith("NUM ") and info.kernel == "15.5.0"
    assert len(info.patch) == 7 and info.size <= flash.SLOT_SIZE


def test_image_header_is_read():
    info = flash.inspect_image(make_image())
    assert (info.name, info.version, info.patch, info.kernel) == ("NUM 1.2.3", "1.2.3", "abc1234", "15.5.0")
    assert info.label() == "NUM 1.2.3 (abc1234)"


@pytest.mark.parametrize("data, word", [
    (bytes(flash.SLOT_SIZE + 1), "trop grande"),
    (b"\0" * 100, "trop petit"),
    (bytes(0x12000), "binpack"),                                   # pas d'en-tête de slot
    (make_image(start=0x90468791), "slot B"),
    (make_image(start=0x08000201), "point d'entrée"),
    (make_image(start=0x90068790), "point d'entrée"),              # sans bit Thumb
    (make_image(stack=0x90001000), "pile"),
    (make_image(name=b"Upsilon 1.1.2"), "NUM x.y.z"),
    (make_image(name=b"NUM "), "NUM x.y.z"),
])
def test_bad_images_are_refused(data, word):
    with pytest.raises(flash.ImageError) as error:
        flash.inspect_image(data)
    assert word in str(error.value)


def test_image_without_upsilon_header_is_refused():
    data = bytearray(make_image())
    data[0x10050:0x10054] = b"\0\0\0\0"
    with pytest.raises(flash.ImageError):
        flash.inspect_image(bytes(data))


def test_list_images_sorts_and_flags(tmp_path):
    (tmp_path / "ancienne.bin").write_bytes(make_image(patch=b"1111111"))
    os.utime(tmp_path / "ancienne.bin", (1_700_000_000, 1_700_000_000))
    (tmp_path / "recente.bin").write_bytes(make_image(patch=b"2222222"))
    (tmp_path / "autre.bin").write_bytes(b"pas une image")
    os.utime(tmp_path / "autre.bin", (1_600_000_000, 1_600_000_000))
    (tmp_path / "notes.txt").write_text("ignoré")
    entries = flash.list_images(tmp_path)
    assert [e.name for e in entries] == ["recente.bin", "ancienne.bin", "autre.bin"]
    assert entries[0].info.patch == "2222222" and entries[2].info is None and entries[2].problem
    assert flash.list_images(tmp_path / "absent") == []


# ---------- Mode examen : mêmes vecteurs que apps/labo/test/update.cpp ----------

def test_exam_decoders():
    area = bytearray(b"\xff" * 64)
    assert flash.fetch15(area) == 0
    area[0] = 0x7F
    assert flash.fetch15(area) == 1
    area[0] = 0x3F
    assert flash.fetch15(area) == 2
    area[0:3] = b"\x00\x00\x1f"
    assert flash.fetch15(area) == 3
    area[2] = 0x0F
    assert flash.fetch15(area) == 0
    assert flash.fetch15(bytes(64)) == 0

    area = bytearray(b"\xff" * 64)
    assert flash.fetch16(area) == 0 and flash.fetch1718(area) == 0
    area[0:2] = b"\x00\x01"
    assert flash.fetch16(area) == 1
    area[2] = 0x00
    assert flash.fetch1718(area) == 1

    area = bytearray(b"\xff" * 64)
    assert flash.fetch19(area) == 0
    area[10:12] = b"\x00\x00"
    assert flash.fetch19(area) == 0
    area[12:14] = b"\x01\x00"
    assert flash.fetch19(area) == 1
    area[14:16] = b"\x00\x03"
    assert flash.fetch19(area) == 3
    area[16:18] = b"\x00\x00"
    assert flash.fetch19(area) == 0


def test_exam_areas():
    assert flash.exam_area("15.5.0") == (0x1000, 0x3000, flash.fetch15)
    assert flash.exam_area("16.3.0") == (0x3F0000, 0x400000, flash.fetch16)
    assert flash.exam_area("18.2.0") == (0x3F0000, 0x400000, flash.fetch1718)
    assert flash.exam_area("21.3.0") == (0x3F0000, 0x400000, flash.fetch19)
    assert flash.exam_area("26.4.1") == (0x3F0400, 0x400000, flash.fetch19)


# ---------- Faux dfu-util ----------

FAKE_TOOL = r'''#!{python}
import os, sys
memory = os.environ["FAKE_DFU_MEMORY"]
args = sys.argv[1:]
open(memory + ".log", "a").write(" ".join(args) + "\n")
spec = args[args.index("-s") + 1].split(":")
address = int(spec[0], 16)
data = bytearray(open(memory, "rb").read())
BASE = 0x90000000
if "-U" in args:
    length = int(spec[1])
    if BASE <= address < BASE + len(data):
        chunk = bytes(data[address - BASE:address - BASE + length])
    elif address == 0x40023C14:
        chunk = (0xC0FFAAFD).to_bytes(4, "little") + (0x00400080).to_bytes(4, "little")
    else:
        chunk = bytes((address + i) & 0xFF for i in range(length))
    open(args[args.index("-U") + 1], "wb").write(chunk)
elif "-D" in args:
    source = open(args[args.index("-D") + 1], "rb").read()
    data[address - BASE:address - BASE + len(source)] = source
    counter = memory + ".corrupt"
    left = int(open(counter).read()) if os.path.exists(counter) else 0
    if left > 0:
        data[address - BASE + 0x11000] ^= 0x01
        open(counter, "w").write(str(left - 1))
    open(memory, "wb").write(data)
    if os.environ.get("FAKE_DFU_FAIL"):
        sys.exit(74)
'''


class FakeCalculator:
    """Flash externe dans un fichier, lue et écrite par le faux dfu-util."""

    def __init__(self, folder, monkeypatch, slot_b_exam=False):
        self.memory = folder / "flash.bin"
        data = bytearray(b"\xff" * (2 * flash.SLOT_SIZE))
        old = make_image(patch=b"0000000", name=b"NUM 0.9.0")
        data[:len(old)] = old
        b = flash.SLOT_SIZE
        data[b + 0x08:b + 0x0C] = flash.KERNEL_MAGIC.to_bytes(4, "little")
        data[b + 0x0C:b + 0x14] = b"26.4.1\0\0"
        data[b + 0x14:b + 0x1C] = b"e5a1b2c\0"
        data[b + 0x1C:b + 0x20] = flash.KERNEL_MAGIC.to_bytes(4, "little")
        if slot_b_exam:
            data[b + 0x3F0410:b + 0x3F0412] = b"\x01\x00"
        self.slot_b = bytes(data[b:])
        self.memory.write_bytes(data)
        tool = folder / "dfu-util"
        tool.write_text(FAKE_TOOL.replace("{python}", sys.executable))
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setenv("PISIM_DFU_UTIL", str(tool))
        monkeypatch.setenv("FAKE_DFU_MEMORY", str(self.memory))

    def slot_a(self, size):
        return self.memory.read_bytes()[:size]

    def slot_b_now(self):
        return self.memory.read_bytes()[flash.SLOT_SIZE:]

    def commands(self):
        log = Path(str(self.memory) + ".log")
        return log.read_text().splitlines() if log.exists() else []

    def corrupt_next_writes(self, count):
        Path(str(self.memory) + ".corrupt").write_text(str(count))


class FakeDfu(flash.Dfu):
    """Le vrai Dfu (dfu-util lancé pour de bon), sans pyusb."""

    def __init__(self, kind="num", present=True):
        super().__init__(log=lambda text: None)
        self.kind, self.is_present, self.left = kind, present, []

    def present(self):
        return self.is_present

    def link_present(self):
        return False

    def rom_present(self):
        return False

    def identify(self):
        return self.kind

    def leave(self, address):
        self.left.append(address)
        self.is_present = False
        return True


class FakeService:
    """Réponses du service num-link (maj.request)."""

    def __init__(self, version="1.2.3", commit="abc1234", prepare=None):
        self.calls = []
        self.version, self.commit = version, commit
        self.prepare = prepare or {"ok": True, "version": "0.9.0", "commit": "0000000", "examen": False}

    def __call__(self, op, **args):
        self.calls.append((op, args))
        if op == "preparer":
            return self.prepare
        if op == "attendre":
            same = (self.version, self.commit) == (args["version"], args["commit"])
            return {"ok": same, "version": self.version, "commit": self.commit, "examen": False, "apres_maj": True}
        return {"ok": True}


def run_flash(tmp_path, image, dfu, service, **options):
    lines = []
    path = tmp_path / "image.bin"
    path.write_bytes(image)
    journal = flash.Journal(tmp_path / "journal")
    code = flash.flash_image(path, lines.append, assume_yes=True, dfu=dfu, journal=journal, ask=service,
                             sleep=lambda s: None, **options)
    records = [json.loads(line) for line in journal.path.read_text().splitlines()] if journal.path.exists() else []
    return code, lines, records


needs_posix = pytest.mark.skipif(os.name == "nt", reason="faux dfu-util : script exécutable")


@needs_posix
def test_flash_writes_slot_a_verifies_and_restarts(tmp_path, monkeypatch):
    calc = FakeCalculator(tmp_path, monkeypatch)
    image = make_image()
    dfu, service = FakeDfu(), FakeService()
    code, lines, records = run_flash(tmp_path, image, dfu, service)
    assert code == 0, lines
    assert calc.slot_a(len(image)) == image
    assert calc.slot_b_now() == calc.slot_b                     # slot B intact
    assert dfu.left == [flash.SLOT_A]                           # redémarrage direct sur le slot A
    # Une seule écriture, à l'adresse du slot A
    writes = [c for c in calc.commands() if " -D " in c]
    assert len(writes) == 1 and "-s 0x90000000 -D" in writes[0]
    assert any("version vérifiée" in line for line in lines)
    assert [r["etape"] for r in records] == ["début", "fin"]
    assert records[1]["resultat"] == "ok" and records[1]["commit"] == "abc1234"
    assert records[0]["avant"]["nom"] == "NUM 0.9.0" and records[0]["slot_b"]["version"] == "26.4.1"
    assert ("attendre", {"timeout": flash.WAIT_NUM_S + 10, "version": "1.2.3", "commit": "abc1234",
                         "delai": flash.WAIT_NUM_S}) in service.calls


@needs_posix
def test_flash_refuses_exam_mode_before_writing(tmp_path, monkeypatch):
    calc = FakeCalculator(tmp_path, monkeypatch, slot_b_exam=True)
    before = calc.memory.read_bytes()
    dfu = FakeDfu()
    code, lines, records = run_flash(tmp_path, make_image(), dfu, FakeService())
    assert code == 1
    assert any("Mode examen" in line for line in lines)
    assert calc.memory.read_bytes() == before                   # rien d'écrit
    assert not [c for c in calc.commands() if " -D " in c]
    assert dfu.left == [flash.SLOT_A]                           # NUM repart tel quel
    assert records[-1]["resultat"].startswith("échec")


@needs_posix
def test_flash_refused_by_the_calculator_exam_flag(tmp_path, monkeypatch):
    calc = FakeCalculator(tmp_path, monkeypatch)
    dfu = FakeDfu(present=False)
    service = FakeService(prepare={"erreur": "examen", "examen": True, "version": "0.9.0", "commit": "0"})
    code, lines, _ = run_flash(tmp_path, make_image(), dfu, service)
    assert code == 1 and any("Mode examen" in line for line in lines)
    assert not calc.commands()                                  # dfu-util jamais lancé


@needs_posix
def test_flash_retries_once_when_readback_differs(tmp_path, monkeypatch):
    calc = FakeCalculator(tmp_path, monkeypatch)
    calc.corrupt_next_writes(1)
    image = make_image()
    code, lines, records = run_flash(tmp_path, image, FakeDfu(), FakeService())
    assert code == 0 and calc.slot_a(len(image)) == image
    assert len([c for c in calc.commands() if " -D " in c]) == 2
    assert any("nouvel essai" in line for line in lines)


@needs_posix
def test_flash_stops_when_readback_keeps_differing(tmp_path, monkeypatch):
    calc = FakeCalculator(tmp_path, monkeypatch)
    calc.corrupt_next_writes(5)
    dfu, service = FakeDfu(), FakeService()
    code, lines, records = run_flash(tmp_path, make_image(), dfu, service)
    assert code == 1
    assert dfu.left == []                                       # pas de redémarrage sur une image fausse
    assert any("reste en mode mise à jour" in line for line in lines)
    assert records[-1]["resultat"].startswith("échec")
    assert service.calls[-1][0] == "resultat"


@needs_posix
def test_flash_with_an_older_dfu_resets_instead_of_jumping(tmp_path, monkeypatch):
    FakeCalculator(tmp_path, monkeypatch)
    dfu = FakeDfu(kind=None)
    code, lines, records = run_flash(tmp_path, make_image(), dfu, FakeService())
    assert code == 0
    assert dfu.left == [flash.INTERNAL_FLASH]
    assert any("choisis le slot A (touche 1)" in line for line in lines)
    assert records[0]["dfu"] == "ancien"


@needs_posix
def test_flash_reports_an_unexpected_version(tmp_path, monkeypatch):
    FakeCalculator(tmp_path, monkeypatch)
    code, lines, records = run_flash(tmp_path, make_image(), FakeDfu(), FakeService(commit="fffffff"))
    assert code == 1
    assert "version inattendue" in records[-1]["resultat"]


def test_flash_refuses_a_bad_image_without_touching_usb(tmp_path, monkeypatch):
    monkeypatch.setenv("PISIM_DFU_UTIL", str(tmp_path / "absent"))
    dfu = FakeDfu()
    code, lines, records = run_flash(tmp_path, bytes(0x12000), dfu, FakeService())
    assert code == 1 and "Image refusée" in lines[0]
    assert records[0]["etape"] == "refus"


def test_flash_needs_dfu_util(tmp_path, monkeypatch):
    monkeypatch.setenv("PISIM_DFU_UTIL", str(tmp_path / "absent"))
    code, lines, _ = run_flash(tmp_path, make_image(), None, FakeService())
    assert code == 1 and any("dfu-util manque" in line for line in lines)


def test_flash_asks_before_writing(tmp_path, monkeypatch):
    monkeypatch.setenv("PISIM_DFU_UTIL", sys.executable)
    lines = []
    path = tmp_path / "image.bin"
    path.write_bytes(make_image())
    dfu = FakeDfu()
    code = flash.flash_image(path, lines.append, dfu=dfu, journal=flash.Journal(tmp_path), ask=FakeService(),
                             confirm=lambda prompt: "n")
    assert code == 1 and any("Abandon" in line for line in lines)


def test_write_function_has_no_address_parameter():
    """Garde-fou : l'adresse d'écriture est la constante du slot A."""
    import inspect
    assert list(inspect.signature(flash.Dfu.write_slot_a).parameters) == ["self", "path"]
    assert flash.SLOT_A == 0x90000000
    source = inspect.getsource(flash)
    assert source.count('"-D"') == 1                            # un seul endroit écrit


@needs_posix
def test_state_report_reads_only(tmp_path, monkeypatch):
    calc = FakeCalculator(tmp_path, monkeypatch)
    monkeypatch.setenv("PISIM_FIRMWARE_DIR", str(tmp_path / "fw"))
    before = calc.memory.read_bytes()
    lines = []
    assert flash.show_state(lines.append, save_bootloader=True, dfu=FakeDfu()) == 0
    text = "\n".join(lines)
    assert "slot B : Epsilon 26.4.1" in text and "pas de mode examen" in text
    assert "BOOT_ADD1 0x0040" in text and "vrai chemin de secours" in text
    assert "sans la marque de NUM" in text
    saved = list((tmp_path / "fw" / "sauvegardes").glob("bootloader-*.bin"))
    assert len(saved) == 1 and saved[0].stat().st_size == flash.INTERNAL_SIZE
    assert calc.memory.read_bytes() == before
    assert not [c for c in calc.commands() if " -D " in c]


def test_option_bytes_text_warns_when_not_factory():
    assert any("PAS la valeur d'usine" in line for line in flash.optcr_text(0xC0FFAAFD, 0x00800080))


# ---------- Service du port 25 ----------

class FakeLaboSession:
    def __init__(self, name="NUM Labo"):
        self.connected = True
        self.remote_hello = SimpleNamespace(name=name)
        self.port_handlers = {}
        self.sent = []

    def send_normal(self, port, data):
        self.sent.append((port, bytes(data)))
        return True

    def from_calculator(self, data):
        self.port_handlers[maj.PORT](maj.PORT, bytes(data))


def make_service(tmp_path, session=None, tool=True):
    session = session or FakeLaboSession()
    spawned = []
    service = maj.UpdateService(session, lambda text: None, folder=tmp_path, spawn=spawned.append,
                                tool=lambda: tool)
    return service, session, spawned


def test_service_lists_images_most_recent_first(tmp_path):
    for i in range(10):
        path = tmp_path / f"image{i}.bin"
        path.write_bytes(make_image(patch=f"{i}{i}{i}{i}{i}{i}{i}".encode()))
        os.utime(path, (1_700_000_000 + i, 1_700_000_000 + i))
    service, session, _ = make_service(tmp_path)
    session.from_calculator(bytes([maj.LIST]))
    service.service()
    messages = [data for port, data in session.sent if port == maj.PORT]
    assert [m[0] for m in messages] == [maj.IMAGE] * maj.MAX_IMAGES + [maj.END_OF_LIST]
    first = messages[0]
    assert first[1] == 0 and first[2] == 10 and first[3] == maj.IMAGE_VALID
    assert int.from_bytes(first[4:8], "little") == 0x12000
    strings = first[8:].split(b"\0")
    assert strings[0] == b"1.2.3" and strings[1] == b"9999999" and strings[3] == b"image9.bin"
    assert len(strings[2]) == 16                                # « 14/11/2023 22:13 »
    assert messages[-1] == bytes([maj.END_OF_LIST, 10, maj.LIST_TOOL | maj.LIST_NOTES])


def test_service_install_checks_then_asks_for_dfu(tmp_path):
    (tmp_path / "bonne.bin").write_bytes(make_image())
    (tmp_path / "fausse.bin").write_bytes(b"x" * 100)
    service, session, spawned = make_service(tmp_path)

    session.from_calculator(bytes([maj.INSTALL]) + b"absente.bin\0")
    session.from_calculator(bytes([maj.INSTALL]) + b"fausse.bin\0")
    session.from_calculator(bytes([maj.INSTALL]) + b"../bonne.bin\0")
    service.service()
    assert [data[:2] for _, data in session.sent] == [bytes([maj.RESULT, maj.R_IMAGE])] * 3
    assert not spawned
    session.sent.clear()

    session.from_calculator(bytes([maj.INSTALL]) + b"bonne.bin\0")
    service.service()
    assert session.sent == [(maj.PORT, maj.flash_message(0x12000))]
    assert not spawned                                          # pas avant PRÊT
    session.from_calculator(bytes([maj.READY, maj.READY_DFU]))
    assert len(spawned) == 1 and spawned[0].name == "bonne.bin"
    # Un second PRÊT ne relance rien
    session.from_calculator(bytes([maj.READY, maj.READY_DFU]))
    assert len(spawned) == 1


def test_service_does_not_flash_when_calculator_refuses(tmp_path):
    (tmp_path / "bonne.bin").write_bytes(make_image())
    service, session, spawned = make_service(tmp_path)
    session.from_calculator(bytes([maj.INSTALL]) + b"bonne.bin\0")
    session.from_calculator(bytes([maj.READY, maj.READY_EXAM]))
    assert not spawned


def test_service_without_dfu_util_refuses(tmp_path):
    (tmp_path / "bonne.bin").write_bytes(make_image())
    service, session, spawned = make_service(tmp_path, tool=False)
    session.from_calculator(bytes([maj.INSTALL]) + b"bonne.bin\0")
    service.service()
    assert session.sent[0][1][:2] == bytes([maj.RESULT, maj.R_TOOL])


def test_service_sends_nothing_outside_the_labo(tmp_path):
    session = FakeLaboSession("NUM Pong")
    service, session, _ = make_service(tmp_path, session)
    session.from_calculator(bytes([maj.LIST]))
    service.service()
    assert session.sent == []
    assert service.control({"op": "preparer", "taille": 10}) == {"erreur": "labo"}
    assert service.control({"op": "etat"})["labo"] is False


def test_parse_state():
    state = maj.parse_state(bytes([maj.STATE, 0x02]) + b"1.0.0\0" + b"5692c7b\0")
    assert state == {"examen": False, "apres_maj": True, "version": "1.0.0", "commit": "5692c7b"}
    assert maj.parse_state(bytes([maj.STATE, 1]) + b"1.0.0\0x\0")["examen"] is True
    assert maj.parse_state(bytes([maj.STATE, 0]) + b"1.0.0") is None
    assert maj.parse_state(b"") is None


def _pump(service, session, answers, stop):
    """Boucle de service + faux Labo : répond aux messages du module."""
    seen = 0
    while not stop.is_set():
        service.service()
        while seen < len(session.sent):
            data = session.sent[seen][1]
            seen += 1
            reply = answers(data)
            if reply is not None:
                session.from_calculator(reply)
        time.sleep(0.005)


def test_control_prepare_and_wait(tmp_path):
    service, session, _ = make_service(tmp_path)
    state = bytes([maj.STATE, 0]) + b"0.9.0\0" + b"0000000\0"

    def answers(data):
        if data[0] == maj.STATE_REQUEST:
            return state
        if data[0] == maj.FLASH:
            return bytes([maj.READY, maj.READY_DFU])
        return None

    stop = threading.Event()
    thread = threading.Thread(target=_pump, args=(service, session, answers, stop), daemon=True)
    thread.start()
    try:
        assert service.control({"op": "etat"}) == {"labo": True, "examen": False, "apres_maj": False,
                                                   "version": "0.9.0", "commit": "0000000"}
        answer = service.control({"op": "preparer", "taille": 1234})
        assert answer["ok"] is True and answer["version"] == "0.9.0"
        assert (maj.PORT, maj.flash_message(1234)) in session.sent
        # Après le flash : le nouveau NUM répond avec sa version
        state = bytes([maj.STATE, maj.STATE_AFTER_UPDATE]) + b"1.2.3\0" + b"abc1234\0"
        answer = service.control({"op": "attendre", "version": "1.2.3", "commit": "abc1234", "delai": 5})
        assert answer["ok"] is True and answer["apres_maj"] is True
        time.sleep(0.05)
        assert session.sent[-1][1] == maj.result_message(maj.R_OK)
        answer = service.control({"op": "attendre", "version": "1.2.4", "commit": "abc1234", "delai": 5})
        assert answer["ok"] is False
        time.sleep(0.05)
        assert session.sent[-1][1][:2] == bytes([maj.RESULT, maj.R_VERSION])
    finally:
        stop.set()
        thread.join(1)


def test_control_prepare_refused_in_exam_mode(tmp_path):
    service, session, _ = make_service(tmp_path)
    stop = threading.Event()
    answers = lambda data: bytes([maj.STATE, maj.STATE_EXAM]) + b"0.9.0\0" + b"0\0" if data[0] == maj.STATE_REQUEST else None
    thread = threading.Thread(target=_pump, args=(service, session, answers, stop), daemon=True)
    thread.start()
    try:
        answer = service.control({"op": "preparer", "taille": 1234})
        assert answer["erreur"] == "examen"
        assert not [d for _, d in session.sent if d[0] == maj.FLASH]   # FLASH jamais envoyé
    finally:
        stop.set()
        thread.join(1)


@pytest.mark.skipif(not hasattr(__import__("socket"), "AF_UNIX"), reason="socket Unix")
def test_control_socket_round_trip(tmp_path, monkeypatch):
    # Chemin court : la longueur d'un socket Unix est limitée
    import tempfile
    folder = tempfile.mkdtemp(prefix="maj")
    monkeypatch.setenv("PISIM_MAJ_SOCKET", os.path.join(folder, "m.sock"))
    session = FakeLaboSession("NUM Pong")
    service, session, _ = make_service(tmp_path, session)
    assert maj.request("etat") is None                          # service pas encore à l'écoute
    service.listen()
    try:
        assert maj.request("etat") == {"labo": False, "session": True, "app": "NUM Pong"}
        assert maj.request("inconnue")["erreur"].startswith("demande inconnue")
    finally:
        service.close()
        os.rmdir(folder)


def test_messages_match_the_calculator_layout():
    """Mêmes octets que apps/labo/test/update.cpp (ImageMessage)."""
    entry = flash.Entry(Path("epsilon.A.bin"), "epsilon.A.bin", 1260860, 0,
                        flash.ImageInfo(1260860, "15.5.0", "5692c7b", "NUM 1.0.0", "1.0.0", 0, 0, ""), "")
    message = maj.image_message(0, 2, entry)
    assert message[:8] == bytes([0x81, 0, 2, 1]) + (1260860).to_bytes(4, "little")
    assert message[8:].split(b"\0")[:2] == [b"1.0.0", b"5692c7b"]
    assert message.endswith(b"epsilon.A.bin\0" + bytes([0]) + b"\0")     # sans notes : statut 0, note vide
    noted = flash.Entry(entry.path, entry.name, entry.size, 0, entry.info, "", "bug", "écran figé")
    assert maj.image_message(0, 2, noted).endswith(b"epsilon.A.bin\0" + bytes([3]) + "écran figé".encode() + b"\0")
    assert maj.flash_message(0x133D3C) == bytes([0x91, 0x3C, 0x3D, 0x13, 0x00])
    assert maj.result_message(3, "dfu-util") == bytes([0x83, 3]) + b"dfu-util\0"
    # Texte long : coupé sans casser un caractère
    long = maj.result_message(4, "é" * 200)
    assert len(long) <= 2 + maj.TEXT_MAX + 1 and long.endswith(b"\0")
    long[2:-1].decode("utf-8")


# ---------- Notes des images ----------

def _images(tmp_path, specs):
    """specs : (nom, commit, âge en secondes, statut ou None)."""
    now = 1_800_000_000
    for name, patch, age, status in specs:
        path = tmp_path / name
        path.write_bytes(make_image(patch=patch.encode()))
        os.utime(path, (now - age, now - age))
        if status:
            flash.write_notes(path, status, f"note {name}")


def test_notes_round_trip(tmp_path):
    image = tmp_path / "epsilon.A-abc1234.bin"
    image.write_bytes(make_image())
    assert flash.read_notes(image) == {}
    record = flash.write_notes(image, "obsolète", "  vieille   version  ", "abc1234")
    assert record["statut"] == "obsolete" and record["note"] == "vieille version"
    data = json.loads((tmp_path / "epsilon.A-abc1234.json").read_text(encoding="utf-8"))
    assert data["statut"] == "obsolete" and data["commit"] == "abc1234" and len(data["date"]) == 16
    flash.write_notes(image, "Stable")                          # note gardée
    assert flash.read_notes(image)["note"] == "vieille version"
    with pytest.raises(ValueError):
        flash.write_notes(image, "testé")
    with pytest.raises(ValueError):
        flash.write_notes(image, "test", "x" * 61)
    flash.write_notes(image, "test", "é" * 60)                  # 60 caractères, accents compris
    (tmp_path / "epsilon.A-abc1234.json").write_text("pas du json")
    assert flash.read_notes(image) == {}
    assert not list(tmp_path.glob(".*.part"))


def test_labo_order_puts_stables_first_and_obsoletes_last(tmp_path):
    _images(tmp_path, [("a.bin", "aaaaaaa", 10, None), ("b.bin", "bbbbbbb", 20, "stable"),
                       ("c.bin", "ccccccc", 5, "obsolete"), ("d.bin", "ddddddd", 30, "stable"),
                       ("e.bin", "eeeeeee", 1, "bug")])
    order = [e.name for e in flash.labo_order(flash.list_images(tmp_path))]
    assert order == ["b.bin", "d.bin", "e.bin", "a.bin", "c.bin"]
    entry = flash.list_images(tmp_path)[0]
    assert entry.name == "e.bin" and entry.status == "bug" and entry.note == "note e.bin"


def test_cleanup_keeps_installed_stables_and_five_most_recent(tmp_path):
    specs = [(f"r{i}.bin", f"{i}{i}{i}{i}{i}{i}{i}", 100 + i, None) for i in range(9)]
    specs[7] = ("r7.bin", "7777777", 107, "stable")
    _images(tmp_path, specs)
    flash.record_installed("1.2.3", "8888888", folder=tmp_path)
    keep, drop = flash.cleanup_plan(flash.list_images(tmp_path), flash.read_installed(tmp_path))
    assert sorted(e.name for e in keep) == ["r0.bin", "r1.bin", "r2.bin", "r3.bin", "r4.bin", "r7.bin", "r8.bin"]
    assert sorted(e.name for e in drop) == ["r5.bin", "r6.bin"]


def test_clean_asks_then_deletes_images_and_notes(tmp_path):
    _images(tmp_path, [(f"r{i}.bin", f"{i}{i}{i}{i}{i}{i}{i}", 100 + i, "test") for i in range(7)])
    lines = []
    assert flash.clean_images(lines.append, confirm=lambda q: "n", folder=tmp_path) == 1
    assert len(list(tmp_path.glob("*.bin"))) == 7
    asked = []
    assert flash.clean_images(lines.append, confirm=lambda q: asked.append(q) or "o", folder=tmp_path) == 0
    assert asked and sorted(p.name for p in tmp_path.glob("*.bin")) == [f"r{i}.bin" for i in range(5)]
    assert not (tmp_path / "r6.json").exists() and (tmp_path / "r0.json").exists()
    assert flash.clean_images(lines.append, confirm=lambda q: pytest.fail("rien à demander"), folder=tmp_path) == 0


def test_note_command_and_listing(tmp_path, monkeypatch):
    monkeypatch.setenv("PISIM_FIRMWARE_DIR", str(tmp_path))
    _images(tmp_path, [("epsilon.A-abc1234.bin", "abc1234", 10, None), ("old.bin", "0000000", 50, None)])
    lines = []
    assert flash.note_image("epsilon.A-abc1234.bin", "bug", "écran noir au réveil", lines.append) == 0
    assert flash.note_image("absente.bin", "test", None, lines.append) == 1
    assert flash.note_image("old.bin", "pas-un-statut", None, lines.append) == 1
    flash.record_installed("1.2.3", "abc1234")
    lines.clear()
    flash.show_images(lines.append)
    text = "\n".join(lines)
    assert "* epsilon.A-abc1234.bin" in text and "bug" in text and "écran noir au réveil" in text
    assert "installée : NUM 1.2.3 (abc1234)" in text


def test_cli_note_options(tmp_path, monkeypatch):
    import base64
    from pisim.__main__ import main
    monkeypatch.setenv("PISIM_FIRMWARE_DIR", str(tmp_path))
    _images(tmp_path, [("epsilon.A-abc1234.bin", "abc1234", 10, None)])
    note = "l'essai « ok »"
    encoded = base64.b64encode(note.encode()).decode()
    assert main(["flash", "--noter", "epsilon.A-abc1234.bin", "--statut", "stable", "--note-base64", encoded]) == 0
    assert flash.read_notes(tmp_path / "epsilon.A-abc1234.bin")["note"] == note
    assert main(["flash", "--noter", "epsilon.A-abc1234.bin"]) == 2
    assert main(["flash", "--statut", "test"]) == 2


def test_service_sends_status_note_and_learns_installed(tmp_path):
    _images(tmp_path, [("a.bin", "aaaaaaa", 10, None), ("b.bin", "bbbbbbb", 20, "stable")])
    service, session, _ = make_service(tmp_path)
    session.from_calculator(bytes([maj.LIST]) + b"1.2.3\0aaaaaaa\0")
    service.service()
    assert flash.read_installed(tmp_path) == ("1.2.3", "aaaaaaa")
    images = [data for port, data in session.sent if data[0] == maj.IMAGE]
    assert images[0][8:].split(b"\0")[3] == b"b.bin"                       # la stable d'abord
    assert images[0].endswith(bytes([1]) + b"note b.bin\0")
    assert images[1].endswith(b"a.bin\0" + bytes([0]) + b"\0")
    # Un Labo plus ancien envoie LISTE sans rien : liste quand même, rien d'appris
    flash.record_installed("0", "x", folder=tmp_path)
    session.from_calculator(bytes([maj.LIST]))
    assert flash.read_installed(tmp_path) == ("0", "x")


def test_service_note_from_the_labo(tmp_path):
    _images(tmp_path, [("a.bin", "aaaaaaa", 10, None)])
    service, session, _ = make_service(tmp_path)
    session.from_calculator(bytes([maj.NOTE]) + b"a.bin\0" + bytes([3]) + "plante au réveil".encode() + b"\0")
    service.service()
    assert flash.read_notes(tmp_path / "a.bin")["statut"] == "bug"
    assert [d[0] for p, d in session.sent] == [maj.IMAGE, maj.END_OF_LIST]   # liste renvoyée
    session.sent.clear()
    session.from_calculator(bytes([maj.NOTE]) + b"absente.bin\0" + bytes([1]) + b"\0")
    session.from_calculator(bytes([maj.NOTE]) + b"a.bin\0" + bytes([9]) + b"\0")
    service.service()
    assert [d[:2] for p, d in session.sent] == [bytes([maj.RESULT, maj.R_IMAGE])] * 2
    assert flash.read_notes(tmp_path / "a.bin")["statut"] == "bug"


class _FakeDfuDevice:
    """Automate DFU de la calculatrice pour la fin du DFU, tel qu'il est dans
    ion/src/device/shared/usb/dfu_interface.cpp : un DNLOAD sans données pose
    MANIFEST-SYNC, puis, si wValue vaut 0 (calculatrices d'avant le correctif),
    le paquet SETUP resté dans le tampon est lu comme une commande DfuSe."""

    def __init__(self, fixed=False):
        self.state, self.pointer, self.pending, self.left, self.fixed = 2, 0, None, None, fixed

    def ctrl_transfer(self, request_type, request, value, index, data=None, timeout=None):
        if request_type == 0xA1 and request == 3:               # GETSTATUS
            if self.state == 3:                                 # DNLOAD-SYNC
                self.pointer, self.state = self.pending, 5
            elif self.state == 6:                               # MANIFEST-SYNC
                self.left, self.state = self.pointer, 7
            return bytes([0, 0, 0, 0, self.state, 0])
        assert request_type == 0x21 and request == 1            # DNLOAD
        if data:
            assert value == 0 and data[0] == 0x21
            self.pending, self.state = int.from_bytes(bytes(data[1:5]), "little"), 3
            return len(data)
        self.state = 6
        if value == 0 and not self.fixed:
            setup = bytes([request_type, request]) + value.to_bytes(2, "little") + index.to_bytes(2, "little")
            self.pending, self.state = int.from_bytes(setup[1:5], "little"), 3
        return 0


@pytest.mark.parametrize("fixed", [False, True])
def test_leave_really_ends_the_dfu(fixed):
    device = _FakeDfuDevice(fixed)

    class OneDevice(flash.Dfu):
        _find = staticmethod(lambda ids: device)
        _release = staticmethod(lambda found: None)

    assert OneDevice(log=lambda text: None, tool="dfu-util").leave(flash.SLOT_A) is True
    assert device.left == flash.SLOT_A

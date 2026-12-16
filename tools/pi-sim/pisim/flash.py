"""Mise à jour de NUM depuis le module : « num flash IMAGE » (pisim flash).

La calculatrice passe en DFU (0483:a291) : à la demande du module si le Labo
est ouvert (service Mise à jour, maj.py), sinon à la main (Labo > Outils >
Flash, ou le menu du bootloader). L'image est écrite avec dfu-util, relue et
comparée, puis NUM redémarre et le module vérifie sa version.

Garde-fous, sans option pour les lever :
- l'adresse d'écriture est une constante, 0x90000000 (slot A) : rien n'écrit
  ailleurs, ni dans la flash interne (bootloader), ni dans le slot B ;
- l'image doit être un slot A de NUM (mots magiques, « NUM x.y.z », pile et
  point d'entrée dans le slot A) et tenir dans les 4 Mo du slot ;
- refus si un slot est en mode examen (lu comme le lit le bootloader) ;
- relecture complète et comparaison après l'écriture ;
- une ligne de journal au début et à la fin de chaque flash.

Voir docs/demarrage.md et docs/pi.md §12.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

SLOT_A = 0x90000000          # seule adresse où cette commande écrit
SLOT_B = 0x90400000
SLOT_SIZE = 0x400000
INTERNAL_FLASH = 0x08000000  # bootloader : lu (--etat), jamais écrit
BOOT_MARK_OFFSET = 0xFFC8    # mot « NUM1 » du bootloader de NUM (slot_a_request.h), petit-boutiste
BOOT_MARK = (0x4E554D31).to_bytes(4, "little")
INTERNAL_SIZE = 0x10000
OPTION_BYTES = 0x1FFF0000
FLASH_OPTCR = 0x40023C14     # OPTCR puis OPTCR1 (8 octets)
RAM_START = 0x20000000
RAM_END = 0x20040000

DFU_ID = (0x0483, 0xA291)    # calculatrice en DFU (NUM ou bootloader)
LINK_ID = (0x0483, 0xC4A7)   # NUM Link
ROM_ID = (0x0483, 0xDF11)    # ROM de ST (6 + reset) : ne connaît pas la flash externe

KERNEL_MAGIC = 0xDEC00DF0
USERLAND_MAGIC = 0xDEC0EDFE
UPSILON_MAGIC = 0x55707369
USERLAND_HEADER = 0x10000
UPSILON_HEADER = 0x10050     # mot magique, puis 16 octets : « NUM 1.0.0 »

WAIT_DFU_S = 120             # attente du mode DFU (action à la main)
WAIT_NUM_S = 120             # attente du nouveau NUM
WRITE_TIMEOUT_S = 600
READ_TIMEOUT_S = 300


def firmware_dir() -> Path:
    forced = os.environ.get("PISIM_FIRMWARE_DIR")
    return Path(forced) if forced else Path.home() / "NUM-firmware"


def dfu_util():
    """Chemin de dfu-util, ou None. PISIM_DFU_UTIL pour les tests."""
    forced = os.environ.get("PISIM_DFU_UTIL")
    if forced:
        return forced if os.path.exists(forced) else None
    return shutil.which("dfu-util")


# ---------- Image ----------

class ImageError(ValueError):
    """Image refusée ; le message dit pourquoi."""


@dataclass(frozen=True)
class ImageInfo:
    size: int
    kernel: str      # version du noyau (15.5.0)
    patch: str       # commit court
    name: str        # « NUM 1.0.0 »
    version: str     # « 1.0.0 »
    stack: int
    start: int
    sha256: str

    def label(self) -> str:
        return f"{self.name} ({self.patch})" if self.patch else self.name


def _word(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset:offset + 4], "little")


def _cstring(data: bytes) -> str:
    return data.split(b"\0")[0].decode("ascii", "replace")


def inspect_image(data: bytes) -> ImageInfo:
    """Vérifie que data est une image du slot A de NUM. Lève ImageError."""
    size = len(data)
    if size > SLOT_SIZE:
        raise ImageError(f"Image trop grande pour le slot A ({size} octets, 4 Mo au plus).")
    if size < UPSILON_HEADER + 20:
        raise ImageError("Fichier trop petit pour une image de NUM.")
    if _word(data, 0x08) != KERNEL_MAGIC or _word(data, 0x1C) != KERNEL_MAGIC:
        raise ImageError("Pas une image de slot (en-tête absent) : un binpack ou un bootloader ne se flashe pas ici.")
    stack, start = _word(data, 0x20), _word(data, 0x24)
    if not (RAM_START < stack <= RAM_END and stack % 4 == 0):
        raise ImageError("En-tête incohérent (pile hors de la RAM).")
    if SLOT_B <= start < SLOT_B + SLOT_SIZE:
        raise ImageError("Image construite pour le slot B : NUM va dans le slot A.")
    if not (SLOT_A + 0x28 <= start < SLOT_A + SLOT_SIZE and start & 1):
        raise ImageError("En-tête incohérent (point d'entrée hors du slot A).")
    if _word(data, USERLAND_HEADER) != USERLAND_MAGIC or _word(data, UPSILON_HEADER) != UPSILON_MAGIC:
        raise ImageError("Pas une image de NUM (en-tête Upsilon absent).")
    name = _cstring(data[UPSILON_HEADER + 4:UPSILON_HEADER + 20])
    if not name.startswith("NUM ") or len(name) < 5:
        raise ImageError(f"Pas une image de NUM (en-tête « {name} » au lieu de « NUM x.y.z »).")
    return ImageInfo(size=size, kernel=_cstring(data[0x0C:0x14]), patch=_cstring(data[0x14:0x1C]),
                     name=name, version=name[4:].strip(), stack=stack, start=start,
                     sha256=hashlib.sha256(data).hexdigest())


# ---------- Notes des images (même nom, .json) ----------
# {"statut": "stable|test|bug|obsolete", "note": "≤ 60 caractères",
#  "date": "AAAA-MM-JJ HH:MM", "commit": "2fd7319"}

STATUSES = ("stable", "test", "bug", "obsolete")
STATUS_LABELS = {"stable": "stable", "test": "test", "bug": "bug", "obsolete": "obsolète", "": "—"}
STATUS_CODES = {"": 0, "stable": 1, "test": 2, "bug": 3, "obsolete": 4}   # octet du protocole (§8.9)
NOTE_MAX = 60               # caractères
KEEP_RECENT = 5             # --nettoyer garde les 5 plus récentes
INSTALLED_FILE = "installee.json"


def normalize_status(text: str) -> str:
    """« obsolète », « Stable »… → identifiant ; ValueError sinon."""
    value = (text or "").strip().lower().replace("è", "e").replace("é", "e")
    if value not in STATUSES:
        raise ValueError(f"statut inconnu : « {text} » (stable, test, bug ou obsolète)")
    return value


def clean_note(text: str) -> str:
    """Une ligne, espaces resserrés ; ValueError au-delà de NOTE_MAX caractères."""
    note = " ".join((text or "").split())
    if len(note) > NOTE_MAX:
        raise ValueError(f"note trop longue ({len(note)} caractères, {NOTE_MAX} au plus)")
    return note


def notes_path(image) -> Path:
    return Path(image).with_suffix(".json")


def read_notes(image) -> dict:
    """Notes de l'image ({} sans fichier ou s'il est illisible)."""
    try:
        data = json.loads(notes_path(image).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    status = data.get("statut", "")
    try:
        status = normalize_status(status) if status else ""
    except ValueError:
        status = ""
    note = data.get("note", "")
    return {"statut": status, "note": note if isinstance(note, str) else "",
            "date": str(data.get("date", "")), "commit": str(data.get("commit", ""))}


def write_notes(image, status: str, note=None, commit: str = "") -> dict:
    """Écrit (en remplaçant d'un coup) les notes d'une image. note=None garde
    l'ancienne. Lève ValueError (statut, note)."""
    status = normalize_status(status)
    old = read_notes(image)
    note = clean_note(old.get("note", "") if note is None else note)
    record = {"statut": status, "note": note, "date": time.strftime("%Y-%m-%d %H:%M"),
              "commit": commit or old.get("commit", "")}
    target = notes_path(image)
    temporary = target.with_name("." + target.name + ".part")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(temporary, target)
    return record


def read_installed(folder=None):
    """(version, commit) de NUM sur la calculatrice, tel que le module l'a
    appris en dernier (Labo, ou flash vérifié) ; None s'il ne sait pas."""
    path = (Path(folder) if folder else firmware_dir()) / INSTALLED_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return str(data["version"]), str(data["commit"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def record_installed(version: str, commit: str, folder=None) -> None:
    if not commit:
        return
    folder = Path(folder) if folder else firmware_dir()
    if read_installed(folder) == (version, commit):
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        temporary = folder / ("." + INSTALLED_FILE + ".part")
        temporary.write_text(json.dumps({"version": version, "commit": commit,
                                         "date": time.strftime("%Y-%m-%d %H:%M")}) + "\n", encoding="utf-8")
        os.replace(temporary, folder / INSTALLED_FILE)
    except OSError:
        pass


@dataclass(frozen=True)
class Entry:
    """Une image du dossier NUM-firmware, telle que la montre le Labo."""
    path: Path
    name: str
    size: int
    mtime: float
    info: object      # ImageInfo, ou None si l'image est refusée
    problem: str
    status: str = ""  # STATUSES, ou "" sans notes
    note: str = ""

    @property
    def date(self) -> str:
        return time.strftime("%d/%m/%Y %H:%M", time.localtime(self.mtime))

    def is_installed(self, installed) -> bool:
        return bool(installed and self.info is not None and self.info.patch
                    and (self.info.version, self.info.patch) == tuple(installed))


def list_images(folder=None):
    """Fichiers .bin du dossier, les plus récents d'abord."""
    folder = Path(folder) if folder else firmware_dir()
    entries = []
    try:
        paths = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".bin"]
    except OSError:
        return entries
    for path in paths:
        try:
            stat = path.stat()
            if stat.st_size > SLOT_SIZE:
                raise ImageError("Image trop grande pour le slot A.")
            info, problem = inspect_image(path.read_bytes()), ""
        except ImageError as error:
            info, problem = None, str(error)
        except OSError as error:
            info, problem, stat = None, f"Illisible : {error}", None
        if stat is not None:
            notes = read_notes(path)
            entries.append(Entry(path, path.name, stat.st_size, stat.st_mtime, info, problem,
                                 notes.get("statut", ""), notes.get("note", "")))
    entries.sort(key=lambda e: e.mtime, reverse=True)
    return entries


def labo_order(entries):
    """Ordre du Labo : les stables (la plus récente d'abord), puis les autres
    par date, les obsolètes en dernier."""
    rank = {"stable": 0, "obsolete": 2}
    return sorted(entries, key=lambda e: (rank.get(e.status, 1), -e.mtime))


def find_image(name: str, folder=None):
    """Chemin d'une image : chemin donné, ou nom cherché dans le dossier."""
    folder = Path(folder) if folder else firmware_dir()
    path = Path(name)
    if not path.exists() and os.sep not in name and (folder / name).exists():
        path = folder / name
    return path


def cleanup_plan(entries, installed):
    """(gardées, à supprimer) pour --nettoyer : l'image installée, toutes les
    stables et les KEEP_RECENT plus récentes restent."""
    recent = {e.path for e in sorted(entries, key=lambda e: e.mtime, reverse=True)[:KEEP_RECENT]}
    keep, drop = [], []
    for entry in entries:
        if entry.path in recent or entry.status == "stable" or entry.is_installed(installed):
            keep.append(entry)
        else:
            drop.append(entry)
    return keep, drop


# ---------- Mode examen (comme le bootloader 1.1.4) ----------
# Même lecture que apps/labo/exam_probe.h, mêmes vecteurs de test.

def fetch15(area: bytes) -> int:
    i = 0
    while i < len(area) and area[i] == 0:
        i += 1
    if i == len(area) or (i + 1 == len(area) and area[i] == 1):
        return 0                    # secteur usé : le bootloader l'efface
    leading = 0
    for bit in range(7, -1, -1):
        if (area[i] >> bit) & 1:
            break
        leading += 1
    return leading % 4


def fetch16(area: bytes) -> int:
    i = 0
    while i < len(area) and area[i] != 0xFF:
        i += 1
    return area[i - 1] if i > 0 else 0


def fetch1718(area: bytes) -> int:
    i = 0
    while i < len(area) and area[i] != 0xFF:
        i += 1
    return area[i - 2] if i >= 2 else 0


def fetch19(area: bytes) -> int:
    i = len(area) - 4
    while i > 0:
        if area[i] != 0xFF or area[i + 1] != 0xFF:
            return max(area[i], area[i + 1])
        i -= 2
    return 0


def exam_area(version: str):
    """(début, fin, décodeur) de la zone du mode examen, depuis le début du slot."""
    v = version + "\0\0"
    start, end = 0x3F0400, 0x400000
    before16 = v[0] < "1" or (v[0] == "1" and v[1] < "6")
    before22 = (v[0] == "2" and v[1] < "2") or v[0] == "1"
    if before16:
        start, end = 0x1000, 0x3000
    elif before22:
        start = 0x3F0000
    if "15.9.0" >= version:
        return start, end, fetch15
    if "16.9.0" > version:
        return start, end, fetch16
    if "19.0.0" > version:
        return start, end, fetch1718
    return start, end, fetch19


def slot_header(header: bytes):
    """En-tête d'un slot (ses 64 premiers octets) : None s'il est vide."""
    if len(header) < 0x28 or _word(header, 0x08) != KERNEL_MAGIC or _word(header, 0x1C) != KERNEL_MAGIC:
        return None
    return {"version": _cstring(header[0x0C:0x14]), "commit": _cstring(header[0x14:0x1C])}


# ---------- DFU ----------

class FlashError(RuntimeError):
    """Échec ou refus ; le message est pour l'utilisateur."""


class Dfu:
    """La calculatrice en DFU. Lecture et écriture par dfu-util ; l'adresse
    d'écriture n'est pas un paramètre. pyusb sert à reconnaître le DFU de NUM
    et à demander le redémarrage."""

    def __init__(self, log=print, tool=None):
        self.log = log
        self.tool = tool or dfu_util()

    # --- pyusb ---

    @staticmethod
    def _find(ids):
        try:
            import usb.core
            from .link_usb import _backend
            return usb.core.find(idVendor=ids[0], idProduct=ids[1], backend=_backend())
        except Exception:
            return None

    def present(self) -> bool:
        return self._find(DFU_ID) is not None

    def link_present(self) -> bool:
        return self._find(LINK_ID) is not None

    def rom_present(self) -> bool:
        return self._find(ROM_ID) is not None

    def identify(self):
        """« num » : DFU de NUM avec garde-fous (écrit le slot A seulement,
        relance NUM lui-même). None : NUM d'avant, ou bootloader."""
        device = self._find(DFU_ID)
        if device is None:
            return None
        try:
            answer = bytes(device.ctrl_transfer(0xC0, 0x4E, 0, 0x4E55, 8, timeout=500))
        except Exception:
            return None
        finally:
            self._release(device)
        return "num" if answer[:4] == b"NUMD" else None

    @staticmethod
    def _release(device) -> None:
        try:
            import usb.util
            usb.util.dispose_resources(device)
        except Exception:
            pass

    def leave(self, address: int) -> bool:
        """Fin du DFU (DfuSe : adresse, puis DNLOAD vide). address = SLOT_A :
        le DFU de NUM relance le slot A ; INTERNAL_FLASH : reset (menu)."""
        device = self._find(DFU_ID)
        if device is None:
            return False
        try:
            def status():
                data = bytes(device.ctrl_transfer(0xA1, 3, 0, 0, 6, timeout=2000))
                return data[4]
            state = status()
            if state == 10:                                     # dfuERROR
                device.ctrl_transfer(0x21, 4, 0, 0, None, timeout=2000)
            elif state not in (2, 5):                           # ni IDLE ni DNLOAD-IDLE
                device.ctrl_transfer(0x21, 6, 0, 0, None, timeout=2000)
            device.ctrl_transfer(0x21, 1, 0, 0, bytes([0x21]) + address.to_bytes(4, "little"), timeout=2000)
            status()
            status()
            # wValue = 2, comme dfu-util : avec wValue = 0, la calculatrice lit
            # une commande DfuSe dans un tampon qui porte encore le paquet
            # SETUP (0x21 = « adresse ») et ne part jamais (16 décembre 2026)
            device.ctrl_transfer(0x21, 1, 2, 0, None, timeout=2000)
            try:
                status()                                        # la calculatrice part ici
            except Exception:
                pass
            return True
        except Exception as error:
            self.log(f"  redémarrage par USB refusé ({error})")
            return False
        finally:
            self._release(device)

    # --- dfu-util ---

    def _run(self, arguments, timeout, show=False):
        command = [self.tool, "-d", f"{DFU_ID[0]:04x}:{DFU_ID[1]:04x}", "-a", "0"] + arguments
        try:
            done = subprocess.run(command, stdout=None if show else subprocess.PIPE,
                                  stderr=None if show else subprocess.STDOUT, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise FlashError(f"dfu-util ne répond plus (plus de {timeout} s).")
        except OSError as error:
            raise FlashError(f"dfu-util n'a pas pu être lancé : {error}")
        output = (done.stdout or b"").decode("utf-8", "replace")
        return done.returncode, output

    def read(self, address: int, length: int, force: bool = False) -> bytes:
        with tempfile.TemporaryDirectory(prefix="num-flash-") as folder:
            path = os.path.join(folder, "lu.bin")
            spec = f"0x{address:08x}:{length}" + (":force" if force else "")
            code, output = self._run(["-s", spec, "-U", path], READ_TIMEOUT_S)
            try:
                data = Path(path).read_bytes()
            except OSError:
                data = b""
        if len(data) != length:
            tail = " ".join(output.strip().splitlines()[-2:])
            raise FlashError(f"Lecture de 0x{address:08x} incomplète ({len(data)} octets sur {length}). {tail}")
        return data

    def write_slot_a(self, path) -> None:
        """Écrit le fichier au début du slot A. Pas d'adresse en paramètre."""
        code, _ = self._run(["-s", f"0x{SLOT_A:08x}", "-D", str(path)], WRITE_TIMEOUT_S, show=True)
        if code != 0:
            raise FlashError(f"dfu-util a échoué pendant l'écriture (code {code}).")


# ---------- Journal ----------

class Journal:
    """~/NUM-firmware/journal.jsonl : une ligne JSON par étape (début, fin)."""

    def __init__(self, folder=None):
        self.path = (Path(folder) if folder else firmware_dir()) / "journal.jsonl"

    def write(self, **fields) -> None:
        record = {"date": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **fields}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as out:
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as error:
            print(f"journal non écrit ({error})", file=sys.stderr)


# ---------- Commande ----------

def describe_slots(dfu: Dfu):
    """En-têtes et mode examen des deux slots, lus en DFU."""
    slots = {}
    for name, base in (("A", SLOT_A), ("B", SLOT_B)):
        header = slot_header(dfu.read(base, 64))
        if header is None:
            slots[name] = None
            continue
        start, end, decoder = exam_area(header["version"])
        header["examen"] = decoder(dfu.read(base + start, end - start))
        if name == "A":
            upsilon = dfu.read(SLOT_A + UPSILON_HEADER, 20)
            if _word(upsilon, 0) == UPSILON_MAGIC:
                header["nom"] = _cstring(upsilon[4:])
        slots[name] = header
    return slots


def slot_text(name: str, slot) -> str:
    if slot is None:
        return f"slot {name} : vide"
    label = slot.get("nom") or ("Epsilon " + slot["version"] if name == "B" else "noyau " + slot["version"])
    exam = "MODE EXAMEN ACTIF" if slot["examen"] else "pas de mode examen"
    return f"slot {name} : {label} ({slot['commit']}), {exam}"


def _kb(size: int) -> str:
    return f"{(size + 1023) // 1024} Ko"


MANUAL_HELP = """La calculatrice n'est pas en mode mise à jour. Au choix :
  - ouvre le Labo (son menu) : la mise à jour démarre toute seule ;
  - ou Labo > Outils > Flash ;
  - si NUM ne démarre plus : tenir 4 et appuyer sur reset (menu du bootloader), puis 4 et 1.
(6 + reset ne convient pas ici : la ROM de ST ne sait pas écrire le slot A.)"""


def wait_for_dfu(dfu: Dfu, size: int, log, from_labo: bool, timeout: float = WAIT_DFU_S,
                 ask=None, sleep=time.sleep):
    """Attend la calculatrice en DFU ; demande le passage au Labo s'il est
    ouvert. Renvoie l'ÉTAT donné par le Labo (ou {})."""
    from . import maj
    ask = ask or maj.request
    state = {}
    end = time.monotonic() + (20 if from_labo else timeout)
    told = False
    prepared = from_labo
    while time.monotonic() < end:
        if dfu.present():
            return state
        if not prepared:
            answer = ask("preparer", taille=size)
            error = (answer or {}).get("erreur")
            if answer and answer.get("ok"):
                state, prepared = answer, True
                log(f"calculatrice : NUM {answer['version']} ({answer['commit']}), passage en mode mise à jour")
                end = time.monotonic() + 20
                continue
            if error == "examen":
                raise FlashError("Mode examen actif sur la calculatrice (slot B) : mise à jour refusée.")
            if not told:
                told = True
                if error == "ancien":
                    log("Le NUM installé ne connaît pas encore la mise à jour par le module.")
                log(MANUAL_HELP)
                log(f"J'attends le mode mise à jour ({int(timeout)} s au plus)…")
        sleep(0.5)
    if dfu.rom_present():
        raise FlashError("La calculatrice est dans la ROM de ST (6 + reset) : elle ne sait pas écrire le slot A. "
                         "Tenir 4 et appuyer sur reset (menu du bootloader), puis 4 et 1.")
    raise FlashError("La calculatrice n'est pas passée en mode mise à jour.")


def flash_image(path, log=print, assume_yes=False, from_labo=False, dfu=None, journal=None,
                ask=None, confirm=input, sleep=time.sleep) -> int:
    """« num flash IMAGE ». 0 : NUM mis à jour et vérifié ; 1 : échec ou
    refus ; 3 : écrit et relu, mais la nouvelle version n'a pas pu être
    vérifiée."""
    from . import maj
    ask = ask or maj.request
    journal = journal or Journal()
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as error:
        log(f"Image illisible : {error}")
        return 1
    try:
        info = inspect_image(data)
    except ImageError as error:
        log(f"Image refusée : {error}")
        journal.write(etape="refus", image=path.name, raison=str(error))
        return 1
    log(f"image : {info.label()}, {_kb(info.size)}, sha256 {info.sha256[:16]}…")
    notes = read_notes(path)
    if notes.get("statut") == "bug":
        log("ATTENTION : cette image est marquée « bug »" + (f" ({notes['note']})" if notes.get("note") else "") + ".")
    dfu = dfu or Dfu(log)
    if dfu.tool is None:
        log("dfu-util manque sur ce module : sudo apt install dfu-util (ou relancer l'installation).")
        return 1
    record = {"image": path.name, "taille": info.size, "sha256": info.sha256,
              "version": info.version, "commit": info.patch, "origine": "labo" if from_labo else "commande"}
    started = time.monotonic()
    result, written = "échec", False
    try:
        if not assume_yes:
            answer = confirm(f"Écrire {info.label()} dans le slot A de la calculatrice ? [o/N] ")
            if answer.strip().lower() not in ("o", "oui", "y", "yes"):
                result = "abandon"
                log("Abandon : rien n'a été écrit.")
                return 1
        wait_for_dfu(dfu, info.size, log, from_labo, ask=ask, sleep=sleep)
        kind = dfu.identify()
        record["dfu"] = kind or "ancien"
        log("mode mise à jour : " + ("DFU de NUM (écriture limitée au slot A)" if kind == "num"
                                     else "DFU d'un NUM d'avant, ou du bootloader"))
        slots = describe_slots(dfu)
        for name in ("A", "B"):
            log(slot_text(name, slots[name]))
        record["avant"] = slots["A"]
        record["slot_b"] = slots["B"]
        if any(slot and slot["examen"] for slot in slots.values()):
            raise FlashError("Mode examen actif : mise à jour refusée. Rien n'a été écrit.")
        journal.write(etape="début", **record)

        for attempt in (1, 2):
            log(f"écriture à 0x{SLOT_A:08x} ({_kb(info.size)})…")
            written = True
            dfu.write_slot_a(path)
            log("relecture et comparaison…")
            if dfu.read(SLOT_A, info.size) == data:
                log(f"relecture identique ({info.size} octets)")
                break
            if attempt == 2:
                raise FlashError("La relecture diffère de l'image, deux fois de suite.")
            log("la relecture diffère de l'image : nouvel essai")

        if kind == "num":
            log("redémarrage sur le slot A…")
            left = dfu.leave(SLOT_A)
        else:
            # Ce DFU sauterait à 0x90000000 comme à une table de vecteurs (écran figé)
            log("redémarrage (reset)…")
            left = dfu.leave(INTERNAL_FLASH)
            log("Menu du bootloader : choisis le slot A (touche 1), puis ouvre le Labo. "
                "Si Epsilon a démarré (bootloader de NUM) : tenir 4, reset, puis 1.")
        if not left:
            log("Tiens 4 et appuie sur le bouton reset de la calculatrice (menu du bootloader), "
                "choisis le slot A (touche 1), puis ouvre le Labo.")
        log(f"j'attends NUM ({WAIT_NUM_S} s au plus)…")
        answer = ask("attendre", timeout=WAIT_NUM_S + 10, version=info.version, commit=info.patch, delai=WAIT_NUM_S)
        if answer is None:
            # Pas de service num-link : on sait seulement si NUM répond en USB
            end = time.monotonic() + WAIT_NUM_S
            while time.monotonic() < end and not dfu.link_present():
                sleep(1)
            seen = dfu.link_present()
            result = "écrit, version non vérifiée"
            log("NUM répond en USB, mais le service num-link ne tourne pas : version non vérifiée." if seen
                else "Image écrite et relue, mais NUM n'a pas répondu en USB (ouvre le Labo).")
            return 3
        if answer.get("ok"):
            result = "ok"
            record_installed(answer["version"], answer["commit"])
            log(f"NUM {answer['version']} ({answer['commit']}) répond : version vérifiée.")
            return 0
        if "version" in answer:
            result = f"version inattendue : {answer['version']} ({answer['commit']})"
            log(f"NUM répond, mais en version {answer['version']} ({answer['commit']}) au lieu de "
                f"{info.version} ({info.patch}).")
            return 1
        result = "écrit, version non vérifiée"
        log("Image écrite et relue, mais NUM n'a pas répondu (choisis le slot A, puis ouvre le Labo).")
        return 3
    except FlashError as error:
        result = f"échec : {error}"
        log(str(error))
        if written:
            log("La calculatrice reste en mode mise à jour : relance la même commande. "
                "Secours : docs/pi.md §12 (4 + reset, puis 4 et 1, puis webDFU ou num flash).")
            ask("resultat", code=4, texte=str(error))
        elif dfu.present() and dfu.identify() == "num":
            dfu.leave(SLOT_A)       # rien d'écrit : NUM repart tel quel
        return 1
    except KeyboardInterrupt:
        result = "interrompu"
        log("\nInterrompu." + (" La calculatrice reste en mode mise à jour : relance la commande." if written else ""))
        return 1
    finally:
        journal.write(etape="fin", resultat=result, duree_s=round(time.monotonic() - started, 1), **record)
        log(f"journal : {journal.path}")


def optcr_text(optcr: int, optcr1: int):
    """Lecture des octets d'option (docs/demarrage.md §6)."""
    boot_add0, boot_add1 = optcr1 & 0xFFFF, optcr1 >> 16
    rdp = (optcr >> 8) & 0xFF
    nwrp = (optcr >> 16) & 0xFF
    lines = [f"FLASH_OPTCR  = 0x{optcr:08X} (RDP 0x{rdp:02X} : "
             f"{'niveau 0, lecture libre' if rdp == 0xAA else 'niveau 2, définitif' if rdp == 0xCC else 'niveau 1'} ; "
             f"nWRP 0x{nwrp:02X} : {'aucun secteur protégé' if nwrp == 0xFF else 'secteurs protégés en écriture pour cette session'})",
             f"FLASH_OPTCR1 = 0x{optcr1:08X} (BOOT_ADD0 0x{boot_add0:04X} → 0x{boot_add0 << 14:08X}, "
             f"BOOT_ADD1 0x{boot_add1:04X} → 0x{boot_add1 << 14:08X})"]
    if nwrp != 0xFF:
        lines.append("nWRP : valeur du registre, posée par le bootloader au démarrage du slot sans être "
                     "programmée (pas d'OPTSTRT) ; la valeur permanente se lit par la ROM (6 + reset).")
    if boot_add1 == 0x0040:
        lines.append("BOOT_ADD1 d'usine : 6 + reset démarre la ROM de ST sans exécuter le bootloader "
                     "(vrai chemin de secours).")
    else:
        lines.append("BOOT_ADD1 n'est PAS la valeur d'usine (0x0040) : 6 + reset ne mène pas à la ROM de ST "
                     "par le matériel. Ne pas toucher au bootloader.")
    return lines


def show_state(log=print, save_bootloader=False, dfu=None) -> int:
    """« num flash --etat » : lecture seule de la calculatrice en DFU."""
    dfu = dfu or Dfu(log)
    if dfu.tool is None:
        log("dfu-util manque sur ce module : sudo apt install dfu-util.")
        return 1
    if not dfu.present():
        log("La calculatrice n'est pas en mode mise à jour : Labo > Outils > Flash, puis relance la commande.")
        return 1
    try:
        kind = dfu.identify()
        log("mode mise à jour : " + ("DFU de NUM (écriture limitée au slot A)" if kind == "num"
                                     else "DFU d'un NUM d'avant, ou du bootloader"))
        slots = describe_slots(dfu)
        for name in ("A", "B"):
            log(slot_text(name, slots[name]))
        registers = dfu.read(FLASH_OPTCR, 8, force=True)
        for line in optcr_text(_word(registers, 0), _word(registers, 4)):
            log(line)
        bootloader = dfu.read(INTERNAL_FLASH, INTERNAL_SIZE, force=True)
        digest = hashlib.sha256(bootloader).hexdigest()
        log(f"bootloader (flash interne, 64 Ko) : sha256 {digest}")
        log("bootloader de NUM (reset seul : Epsilon ; 4 + reset : menu ; NUM revient seul après une mise à jour)"
            if bootloader[BOOT_MARK_OFFSET:BOOT_MARK_OFFSET + 4] == BOOT_MARK
            else "bootloader sans la marque de NUM (officiel : tout reset mène au menu)")
        if save_bootloader:
            folder = firmware_dir() / "sauvegardes"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"bootloader-{time.strftime('%Y%m%d-%H%M%S')}-{digest[:12]}.bin"
            target.write_bytes(bootloader)
            Path(str(target) + ".sha256").write_text(f"{digest}  {target.name}\n")
            log(f"bootloader sauvegardé : {target}")
        log("Rien n'a été écrit. Retour sur la calculatrice pour quitter le mode mise à jour.")
        return 0
    except FlashError as error:
        log(str(error))
        return 1


def show_images(log=print, folder=None) -> int:
    """« num flash --liste » : dans l'ordre du Labo, statut et note."""
    entries = labo_order(list_images(folder))
    if not entries:
        log(f"aucune image dans {folder or firmware_dir()}")
        return 0
    installed = read_installed(folder)
    for entry in entries:
        what = entry.info.label() if entry.info else f"refusée : {entry.problem}"
        mark = "*" if entry.is_installed(installed) else " "
        log(f"{mark} {entry.name:<28} {entry.date}  {_kb(entry.size):>8}  "
            f"{STATUS_LABELS.get(entry.status, entry.status):<8}  {what}")
        if entry.note:
            log(f"    {entry.note}")
    if installed:
        log(f"* installée : NUM {installed[0]} ({installed[1]})")
    return 0


def note_image(name: str, status: str, note=None, log=print, folder=None) -> int:
    """« num flash --noter IMAGE --statut S [--note TEXTE] »."""
    path = find_image(name, folder)
    if not path.is_file():
        log(f"image introuvable : {name}")
        return 1
    try:
        info = inspect_image(path.read_bytes())
    except (OSError, ImageError) as error:
        log(f"image refusée : {error}")
        return 1
    try:
        record = write_notes(path, status, note, info.patch)
    except (ValueError, OSError) as error:
        log(str(error))
        return 1
    log(f"{path.name} : {STATUS_LABELS[record['statut']]}" + (f", « {record['note']} »" if record["note"] else ""))
    return 0


def clean_images(log=print, assume_yes=False, confirm=input, folder=None) -> int:
    """« num flash --nettoyer » : garde l'image installée, toutes les stables
    et les 5 plus récentes ; demande confirmation avant de supprimer."""
    entries = list_images(folder)
    installed = read_installed(folder)
    keep, drop = cleanup_plan(entries, installed)
    if installed is None:
        log("image installée inconnue du module (ouvre Labo > Outils > Mise à jour une fois) : "
            "seules les stables et les 5 plus récentes sont sûres d'être gardées.")
    if not drop:
        log(f"rien à supprimer ({len(keep)} image(s) gardée(s)).")
        return 0
    log(f"gardées ({len(keep)}) :")
    for entry in keep:
        log(f"  {entry.name}  {STATUS_LABELS.get(entry.status, entry.status)}"
            + ("  installée" if entry.is_installed(installed) else ""))
    log(f"à supprimer ({len(drop)}) :")
    for entry in drop:
        log(f"  {entry.name}  {entry.date}  {STATUS_LABELS.get(entry.status, entry.status)}"
            + (f"  « {entry.note} »" if entry.note else ""))
    if not assume_yes:
        answer = confirm(f"Supprimer ces {len(drop)} image(s) et leurs notes ? [o/N] ")
        if answer.strip().lower() not in ("o", "oui", "y", "yes"):
            log("Abandon : rien n'a été supprimé.")
            return 1
    for entry in drop:
        for victim in (entry.path, notes_path(entry.path)):
            try:
                victim.unlink()
            except FileNotFoundError:
                pass
            except OSError as error:
                log(f"  {victim.name} non supprimé : {error}")
    log(f"{len(drop)} image(s) supprimée(s).")
    return 0

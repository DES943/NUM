"""Service « Mise à jour » (port 25, canal 2, docs/protocole.md §8.9) : NUM
installé par le module.

Côté calculatrice : Labo > Outils > Mise à jour (apps/labo/update.h). Le Labo
tient la session « NUM Labo » ; il demande la liste des images de
~/NUM-firmware, puis l'installation de l'une d'elles. Le module vérifie
l'image, demande le mode DFU (FLASH), et lance « pisim flash » (flash.py), qui
écrit le slot A avec dfu-util, relit, redémarre NUM et vérifie la version.

« num flash IMAGE » (la même commande, lancée à la main) passe par le socket
de contrôle de ce service pour demander le mode DFU à la calculatrice, puis
pour attendre le nouveau NUM.

Les messages ne partent que de la boucle de service (service()) : le fil du
socket ne fait que poser des demandes et attendre leurs réponses.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

from . import flash

PORT = 25
LABO_HELLO = "NUM Labo"

# Calculatrice → Pi
LIST = 0x01
INSTALL = 0x02
STATE = 0x03
READY = 0x04
NOTE = 0x05                 # NOTER : nom\0, statut u8, note\0
# Pi → calculatrice
IMAGE = 0x81
END_OF_LIST = 0x82
RESULT = 0x83
STATE_REQUEST = 0x90
FLASH = 0x91

READY_DFU = 0
READY_EXAM = 1
READY_BUSY = 2

STATE_EXAM = 1 << 0
STATE_AFTER_UPDATE = 1 << 1
IMAGE_VALID = 1 << 0
LIST_TOOL = 1 << 0          # dfu-util est installé sur le module
LIST_NOTES = 1 << 1         # le module garde statut et note (NOTER accepté)

# Codes de RÉSULTAT
R_OK = 0
R_IMAGE = 1                 # image refusée (introuvable, pas un slot A de NUM, trop grande)
R_EXAM = 2
R_TOOL = 3                  # dfu-util absent
R_FLASH = 4                 # écriture ou relecture en échec
R_VERSION = 5               # NUM a redémarré, mais pas dans la version attendue
R_BUSY = 6

MAX_IMAGES = 8              # k_maxImages : stables d'abord (flash.labo_order)
NAME_MAX = 39               # k_nameSize - 1
TEXT_MAX = 90               # k_messageSize, avec la marge des accents
NOTE_BYTES = 96             # k_noteSize - 1 : 60 caractères, accents compris
STATUS_BY_CODE = {code: name for name, code in flash.STATUS_CODES.items()}


def socket_path() -> str:
    forced = os.environ.get("PISIM_MAJ_SOCKET")
    if forced:
        return forced
    run = Path("/run/num-link")
    if run.is_dir() and os.access(run, os.W_OK):
        return str(run / "maj.sock")
    uid = os.getuid() if hasattr(os, "getuid") else 0
    return os.path.join(tempfile.gettempdir(), f"num-maj-{uid}.sock")


def _text(text: str, limit: int) -> bytes:
    """UTF-8 coupé à limit octets sans casser un caractère, terminé par 0."""
    data = text.encode("utf-8")[:limit]
    return data.decode("utf-8", "ignore").encode("utf-8") + b"\0"


def image_message(index: int, total: int, entry: "flash.Entry") -> bytes:
    """IMAGE ; statut u8 et note\0 à la fin (un Labo plus ancien les ignore)."""
    info = entry.info
    flags = IMAGE_VALID if info is not None else 0
    return (bytes([IMAGE, index, min(total, 255), flags]) + entry.size.to_bytes(4, "little")
            + _text(info.version if info else "", 15) + _text(info.patch if info else "", 8)
            + _text(entry.date, 16) + _text(entry.name, NAME_MAX)
            + bytes([flash.STATUS_CODES.get(entry.status, 0)]) + _text(entry.note, NOTE_BYTES))


def end_message(total: int, tool: bool) -> bytes:
    return bytes([END_OF_LIST, min(total, 255), (LIST_TOOL if tool else 0) | LIST_NOTES])


def parse_list(data: bytes):
    """LISTE : (version, commit) installés, ou None (Labo d'avant les notes)."""
    parts = data[1:].split(b"\0")
    if len(parts) < 3 or not parts[1]:
        return None
    try:
        return parts[0].decode("utf-8"), parts[1].decode("utf-8")
    except UnicodeDecodeError:
        return None


def parse_note(data: bytes):
    """NOTER : (nom, statut, note) ; None si mal formé."""
    if len(data) < 4 or data[0] != NOTE:
        return None
    end = data.find(b"\0", 1)
    if end < 0 or end + 1 >= len(data):
        return None
    code = data[end + 1]
    if code not in STATUS_BY_CODE or code == 0:
        return None
    try:
        name = data[1:end].decode("utf-8")
        note = data[end + 2:].split(b"\0")[0].decode("utf-8")
    except UnicodeDecodeError:
        return None
    return name, STATUS_BY_CODE[code], note


def result_message(code: int, text: str = "") -> bytes:
    return bytes([RESULT, code]) + _text(text, TEXT_MAX)


def flash_message(size: int) -> bytes:
    return bytes([FLASH]) + size.to_bytes(4, "little")


def parse_state(data: bytes):
    """ÉTAT : drapeaux, version\\0, commit\\0. None si le message est mal formé."""
    if len(data) < 4 or data[0] != STATE:
        return None
    parts = data[2:].split(b"\0")
    if len(parts) < 3:
        return None
    try:
        return {"examen": bool(data[1] & STATE_EXAM), "apres_maj": bool(data[1] & STATE_AFTER_UPDATE),
                "version": parts[0].decode("utf-8"), "commit": parts[1].decode("utf-8")}
    except UnicodeDecodeError:
        return None


class UpdateService:
    """Répond au Labo et au socket de contrôle. service() est appelé par la
    boucle de la bibliothèque (library.Server._service)."""

    def __init__(self, session, log, folder=None, spawn=None, tool=None):
        self.session, self.log = session, log
        self.folder = Path(folder) if folder else flash.firmware_dir()
        self.simulated = os.environ.get("PISIM_FLASH") == "simule"
        self._spawn = spawn or self._spawn_flash
        self._tool = tool or (lambda: self.simulated or flash.dfu_util() is not None)
        self._outbox = deque()          # messages à envoyer, depuis la boucle de service
        self._lock = threading.Condition()
        self._state = None              # dernier ÉTAT reçu, et quand
        self._state_at = 0.0
        self._ready = None              # dernier PRÊT reçu (code)
        self._pending = None            # image dont le Labo a demandé l'installation
        self._busy_until = 0.0          # un flash vient d'être lancé
        self._listener = None
        self._path = None
        handlers = getattr(session, "port_handlers", None)
        if handlers is not None:
            handlers[PORT] = self._on_message

    # ---------- Boucle de service (fil principal) ----------

    def labo_open(self) -> bool:
        remote = getattr(self.session, "remote_hello", None)
        return bool(self.session.connected and remote is not None and remote.name == LABO_HELLO)

    def service(self) -> None:
        with self._lock:
            if not self._outbox:
                return
            if not self.labo_open():
                self._outbox.clear()
                return
            while self._outbox:
                if not self.session.send_normal(PORT, self._outbox[0]):
                    return          # file du canal 2 pleine : au tour suivant
                self._outbox.popleft()

    def _post(self, message: bytes) -> None:
        with self._lock:
            self._outbox.append(message)

    def _on_message(self, port: int, data: bytes) -> None:
        if not data:
            return
        kind = data[0]
        if kind == LIST:
            installed = parse_list(data)
            if installed is not None:
                flash.record_installed(*installed, folder=self.folder)
            self._send_list()
        elif kind == NOTE:
            self._note(data)
        elif kind == INSTALL:
            self._install(data[1:].split(b"\0")[0].decode("utf-8", "replace"))
        elif kind == STATE:
            state = parse_state(data)
            if state is not None:
                flash.record_installed(state["version"], state["commit"], folder=self.folder)
                with self._lock:
                    self._state, self._state_at = state, time.monotonic()
                    self._lock.notify_all()
        elif kind == READY and len(data) >= 2:
            with self._lock:
                self._ready = data[1]
                self._lock.notify_all()
                pending, self._pending = self._pending, None
            if pending is not None and data[1] == READY_DFU:
                self.log(f"mise à jour : la calculatrice passe en DFU, installation de {pending.name}")
                self._busy_until = time.monotonic() + 30
                self._spawn(pending)

    def _note(self, data: bytes) -> None:
        """NOTER : statut et note changés depuis la calculatrice, puis la liste à nouveau."""
        parsed = parse_note(data)
        entry = None
        if parsed is not None:
            entry = next((e for e in flash.list_images(self.folder) if e.name == parsed[0]), None)
        if entry is None or entry.info is None:
            self._post(result_message(R_IMAGE, "Image introuvable sur le module."))
            return
        try:
            flash.write_notes(entry.path, parsed[1], parsed[2], entry.info.patch)
        except (ValueError, OSError) as error:
            self._post(result_message(R_IMAGE, str(error)))
            return
        self.log(f"mise à jour : {entry.name} noté {flash.STATUS_LABELS[parsed[1]]} depuis le Labo")
        self._send_list()

    def _send_list(self) -> None:
        entries = flash.labo_order(flash.list_images(self.folder))
        shown = entries[:MAX_IMAGES]
        self.log(f"mise à jour : {len(entries)} image(s) dans {self.folder}")
        for index, entry in enumerate(shown):
            self._post(image_message(index, len(entries), entry))
        self._post(end_message(len(entries), self._tool()))

    def _install(self, name: str) -> None:
        """INSTALLER : l'image est vérifiée avant de demander le mode DFU."""
        entry = next((e for e in flash.list_images(self.folder) if e.name == name), None)
        if entry is None:
            self._post(result_message(R_IMAGE, "Image introuvable sur le module."))
            return
        if entry.info is None:
            self._post(result_message(R_IMAGE, entry.problem or "Image refusée."))
            return
        if not self._tool():
            self._post(result_message(R_TOOL, "dfu-util manque sur le module : relancez son installation."))
            return
        if time.monotonic() < self._busy_until:
            self._post(result_message(R_BUSY, "Une mise à jour est déjà en cours."))
            return
        with self._lock:
            self._pending = entry
            self._ready = None
        self.log(f"mise à jour : {entry.name} ({entry.info.label()}) demandée depuis le Labo")
        self._post(flash_message(entry.size))

    def _spawn_flash(self, entry) -> None:
        if self.simulated:
            self.log("mise à jour simulée (PISIM_FLASH=simule) : rien n'est écrit")
            return
        log_path = self.folder / "dernier-flash.log"
        command = [sys.executable, "-m", "pisim", "flash", str(entry.path), "--oui", "--depuis-labo"]
        try:
            with open(log_path, "ab") as out:
                subprocess.Popen(command, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 cwd=str(Path(__file__).resolve().parent.parent), start_new_session=True)
            self.log(f"mise à jour : pisim flash lancé, sortie dans {log_path}")
        except OSError as error:
            self.log(f"mise à jour : pisim flash n'a pas pu être lancé ({error})")

    # ---------- Socket de contrôle (fil à part) ----------

    def listen(self) -> None:
        """Ouvre le socket de contrôle (service num-link seulement)."""
        if not hasattr(socket, "AF_UNIX") or self._listener is not None:
            return
        path = socket_path()
        try:
            os.unlink(path)
        except OSError:
            pass
        try:
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(path)
            os.chmod(path, 0o600)
            listener.listen(2)
        except OSError as error:
            self.log(f"mise à jour : pas de socket de contrôle ({error})")
            return
        self._listener, self._path = listener, path
        threading.Thread(target=self._accept_loop, name="maj-controle", daemon=True).start()

    def close(self) -> None:
        if self._listener is not None:
            try:
                self._listener.close()
                os.unlink(self._path)
            except OSError:
                pass
            self._listener = None

    def _accept_loop(self) -> None:
        while self._listener is not None:
            try:
                client, _ = self._listener.accept()
            except OSError:
                return
            try:
                self._answer(client)
            except (OSError, ValueError) as error:
                self.log(f"mise à jour : demande de contrôle abandonnée ({error})")

    def _answer(self, client) -> None:
        with client:
            client.settimeout(5)
            data = b""
            while not data.endswith(b"\n"):
                chunk = client.recv(65536)
                if not chunk:
                    return
                data += chunk
            request = json.loads(data)
            answer = self.control(request)
            client.settimeout(None)
            client.sendall(json.dumps(answer, ensure_ascii=False).encode() + b"\n")

    def _ask_state(self, timeout: float):
        """ÉTAT ? puis attente de l'ÉTAT ; None sans réponse."""
        asked = time.monotonic()
        end = asked + timeout
        last = 0.0
        with self._lock:
            while time.monotonic() < end:
                if self._state is not None and self._state_at >= asked:
                    return self._state
                now = time.monotonic()
                if self.labo_open() and now - last >= 1.0:
                    self._outbox.append(bytes([STATE_REQUEST]))
                    last = now
                self._lock.wait(0.1)
        return None

    def control(self, request: dict) -> dict:
        """Une demande de « pisim flash ». Appelé dans le fil du socket."""
        op = request.get("op")
        if op == "etat":
            if not self.labo_open():
                remote = getattr(self.session, "remote_hello", None)
                return {"labo": False, "session": bool(self.session.connected),
                        "app": remote.name if self.session.connected and remote else ""}
            state = self._ask_state(2.0)
            if state is None:
                return {"labo": True, "erreur": "le Labo ne répond pas au service Mise à jour "
                                                "(NUM d'avant cette fonction ?)"}
            return {"labo": True, **state}
        if op == "preparer":
            if not self.labo_open():
                return {"erreur": "labo"}
            state = self._ask_state(2.0)
            if state is None:
                return {"erreur": "ancien"}
            if state["examen"]:
                return {"erreur": "examen", **state}
            with self._lock:
                self._ready = None
                self._pending = None
                self._outbox.append(flash_message(int(request.get("taille", 0))))
                end = time.monotonic() + 5
                while self._ready is None and time.monotonic() < end:
                    self._lock.wait(0.1)
                ready = self._ready
            if ready is None:
                return {"erreur": "muet", **state}
            if ready == READY_EXAM:
                return {"erreur": "examen", **state}
            if ready != READY_DFU:
                return {"erreur": "occupe", **state}
            self.log("mise à jour : la calculatrice passe en DFU (num flash)")
            return {"ok": True, **state}
        if op == "attendre":
            # Le nouveau NUM rouvre le Labo tout seul après le flash
            state = self._ask_state(float(request.get("delai", 120)))
            if state is None:
                return {"erreur": "absent"}
            expected = (request.get("version"), request.get("commit"))
            same = (state["version"], state["commit"]) == expected
            if same:
                self._post(result_message(R_OK))
                self.log(f"mise à jour : NUM {state['version']} ({state['commit']}) vérifié")
            else:
                self._post(result_message(R_VERSION, f"Le module attendait NUM {expected[0]} ({expected[1]})."))
                self.log(f"mise à jour : NUM {state['version']} ({state['commit']}) au lieu de "
                         f"{expected[0]} ({expected[1]})")
            return {"ok": same, **state}
        if op == "resultat":
            self._post(result_message(int(request.get("code", R_FLASH)), str(request.get("texte", ""))))
            return {"ok": True}
        return {"erreur": f"demande inconnue : {op}"}


def request(op: str, timeout: float = 10.0, **args):
    """Demande au service num-link ; None s'il ne tourne pas (ou sans socket)."""
    if not hasattr(socket, "AF_UNIX"):
        return None
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(socket_path())
    except OSError:
        return None
    try:
        with sock:
            sock.sendall(json.dumps({"op": op, **args}).encode() + b"\n")
            data = b""
            while not data.endswith(b"\n"):
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        return json.loads(data) if data else None
    except (OSError, ValueError):
        return None

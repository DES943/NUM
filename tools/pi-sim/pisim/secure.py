"""Canal sûr entre le Pi et un pair sans fil (docs/sans-fil.md, §2 et §4).

Bibliothèque standard seulement (rien à compiler sur le Pi ni dans la
version portable) :
- Diffie-Hellman MODP 2048 bits (RFC 3526, groupe 14) par pow() ;
- appairage par code à 4 chiffres : 14 tours d'engagements HMAC-SHA256
  croisés, bit par bit (comme l'appairage Bluetooth par code) : un attaquant
  au milieu doit deviner chaque bit avant de le voir ;
- connexions suivantes : chaque côté prouve qu'il a la clé d'appairage ;
- enregistrements : flux BLAKE2b en mode compteur, puis étiquette BLAKE2b
  avec clé sur (numéro d'ordre, en-tête, données chiffrées).

Tout passe par une « prise » qui a sendall(bytes) et recv_exact(n) (voir
SocketPipe), pour que les tests puissent la remplacer.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import select
import socket
import struct
import threading
import time

MAGIC = b"NUMW"
VERSION = 1

MODE_CONNECT = 0
MODE_PAIR = 1

STATUS_OK = 0
STATUS_UNKNOWN = 1          # pair inconnu (pas appairé)
STATUS_REFUSED = 2          # appairage refusé (fenêtre fermée)
STATUS_LOCKED = 3           # trop de codes faux : attendre

STATUS_TEXT = {
    STATUS_UNKNOWN: "pair inconnu : appairer d'abord (pisim pair)",
    STATUS_REFUSED: "appairage refusé par le Pi",
    STATUS_LOCKED: "trop de codes faux : appairage bloqué quelques minutes",
}

# Types d'enregistrement (après la poignée de main)
REC_DATA = 0                # octets NUM Link
REC_PING = 1
REC_CALC_UP = 2             # calculatrice présente (le pair envoie son HELLO)
REC_CALC_DOWN = 3           # calculatrice absente
REC_BYE = 4
# Contrôle de flux du canal 3 à travers le relais (P2). Un pair d'avant
# ignore ces enregistrements : sans REC_FLOW, le Mac envoie comme avant.
REC_FLOW = 5                # crédits actifs : fenêtre u16 (trames du canal 3) [+ tranche u16 : fenêtre en tranches d'octets]
REC_CREDIT = 6              # Pi -> pair : u16 trames du canal 3 parties vers l'USB (ou jetées)
REC_UDP = 7                 # chaque sens : « je sais faire UDP » (sur le port TCP de la liaison)
REC_WIFI = 8                # Mac -> Pi : demande vide ; Pi -> Mac : JSON {borne, fixee, bascules} (banc)
# Lot 2 : pont invité -> Pi hôte : NOTIFY à montrer à la calculatrice de l'hôte
# quand sa Discussion (ou Pong) est fermée : genre u8 + texte UTF-8. Un Pi
# d'avant l'ignore (enregistrement inconnu).
REC_NOTICE = 9
# Pont -> Pi hôte : n° u32, op u8 (1 message de Discussion, 2 script : nom u8 +
# nom + octets), pour sa calculatrice hors de Discussion (réception en
# arrière-plan) ; réponse REC_INBOX_ACK : n° u32 + état u8 (0 remis, 1 pas
# maintenant, 2 refusé). Un Pi d'avant ignore les deux.
REC_INBOX = 10
REC_INBOX_ACK = 11

MAX_RECORD = 16384
DMAGIC = b"NWD1"            # datagramme UDP (DatagramCipher)
DATAGRAM_OVERHEAD = 4 + 8 + 8 + 16
TAG_SIZE = 16
CODE_BITS = 14              # 0000 à 9999 < 2^14
ID_SIZE = 16
NONCE_SIZE = 16
HANDSHAKE_TIMEOUT = 15.0    # s (appairage : le temps de taper le code)

# RFC 3526, groupe 14 (2048 bits), générateur 2
P = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
    "83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
    "15728E5A8AACAA68FFFFFFFFFFFFFFFF", 16)
G = 2
DH_SIZE = 256


# Nom de module unique (/etc/num-link/nom, --nom-module) : NUM-5B12…
_MODULE_NAME = re.compile(r"NUM-\S+")

class SecureError(Exception):
    """Poignée de main ratée, code faux, enregistrement altéré, pair refusé."""


class WrongCode(SecureError):
    pass


# --- Primitives ---

def hkdf(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    """HKDF-SHA256 (RFC 5869)."""
    prk = hmac.new(salt or bytes(32), ikm, hashlib.sha256).digest()
    out, block, counter = b"", b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        out += block
        counter += 1
    return out[:length]


def dh_keypair():
    private = secrets.randbits(320) | (1 << 319)
    return private, pow(G, private, P).to_bytes(DH_SIZE, "big")


def dh_shared(private: int, peer_public: bytes) -> bytes:
    value = int.from_bytes(peer_public, "big")
    if not 2 <= value <= P - 2:
        raise SecureError("clé Diffie-Hellman invalide")
    return pow(value, private, P).to_bytes(DH_SIZE, "big")


def _mac(key: bytes, *parts: bytes) -> bytes:
    return hmac.new(key, b"".join(parts), hashlib.sha256).digest()


class RecordCipher:
    """Chiffre et authentifie les enregistrements d'un sens (numéro d'ordre
    implicite : rejouer, retirer ou déplacer un enregistrement le rend
    invalide)."""

    def __init__(self, enc_key: bytes, mac_key: bytes):
        self.enc_key, self.mac_key = enc_key, mac_key
        self.seq = 0

    def _stream(self, length: int) -> bytes:
        prefix = self.seq.to_bytes(8, "little")
        blocks = [hashlib.blake2b(prefix + i.to_bytes(4, "little"), key=self.enc_key, digest_size=64).digest()
                  for i in range((length + 63) // 64)]
        return b"".join(blocks)[:length]

    def _xor(self, data: bytes) -> bytes:
        if not data:
            return b""
        stream = self._stream(len(data))
        return (int.from_bytes(data, "little") ^ int.from_bytes(stream, "little")).to_bytes(len(data), "little")

    def _tag(self, header: bytes, body: bytes) -> bytes:
        return hashlib.blake2b(self.seq.to_bytes(8, "little") + header + body, key=self.mac_key,
                               digest_size=TAG_SIZE).digest()

    def seal(self, kind: int, payload: bytes) -> bytes:
        if len(payload) > MAX_RECORD:
            raise ValueError("enregistrement trop gros")
        header = struct.pack("<BH", kind, len(payload))
        body = self._xor(payload)
        record = header + body + self._tag(header, body)
        self.seq += 1
        return record

    def open(self, header: bytes, body: bytes, tag: bytes):
        if not hmac.compare_digest(self._tag(header, body), tag):
            raise SecureError("enregistrement altéré ou hors d'ordre")
        payload = self._xor(body)
        self.seq += 1
        return header[0], payload


class DatagramCipher:
    """Datagrammes UDP d'un sens (canal 3 en Wi-Fi) : mêmes clés de session
    que les enregistrements, dérivées à part. Chaque datagramme porte son
    numéro (ils peuvent se perdre ou se croiser) : DMAGIC, session u64,
    numéro u64, données chiffrées, étiquette de 16 octets sur le tout. Un
    numéro déjà vu ou plus ancien que le dernier accepté est rejeté (rejeu ;
    le canal 3 ne garde de toute façon que le plus récent)."""

    def __init__(self, enc_key: bytes, mac_key: bytes, session_id: bytes):
        self.enc_key, self.mac_key, self.session_id = enc_key, mac_key, session_id
        self.counter = 0
        self.last = -1
        self._lock = threading.Lock()

    def _stream(self, counter: int, length: int) -> bytes:
        prefix = b"D" + counter.to_bytes(8, "little")
        blocks = [hashlib.blake2b(prefix + i.to_bytes(4, "little"), key=self.enc_key, digest_size=64).digest()
                  for i in range((length + 63) // 64)]
        return b"".join(blocks)[:length]

    def _xor(self, counter: int, data: bytes) -> bytes:
        if not data:
            return b""
        stream = self._stream(counter, len(data))
        return (int.from_bytes(data, "little") ^ int.from_bytes(stream, "little")).to_bytes(len(data), "little")

    def _tag(self, head: bytes, body: bytes) -> bytes:
        return hashlib.blake2b(head + body, key=self.mac_key, digest_size=TAG_SIZE).digest()

    def seal(self, payload: bytes) -> bytes:
        with self._lock:
            counter = self.counter
            self.counter += 1
        head = DMAGIC + self.session_id + counter.to_bytes(8, "little")
        body = self._xor(counter, payload)
        return head + body + self._tag(head, body)

    @staticmethod
    def session_of(datagram: bytes):
        if len(datagram) < DATAGRAM_OVERHEAD or datagram[:len(DMAGIC)] != DMAGIC:
            return None
        return datagram[len(DMAGIC):len(DMAGIC) + 8]

    def open(self, datagram: bytes):
        """Les données, ou None (étranger, altéré, rejoué ou en retard)."""
        if self.session_of(datagram) != self.session_id:
            return None
        head_size = len(DMAGIC) + 16
        head, body, tag = datagram[:head_size], datagram[head_size:-TAG_SIZE], datagram[-TAG_SIZE:]
        if not hmac.compare_digest(self._tag(head, body), tag):
            return None
        counter = int.from_bytes(head[-8:], "little")
        with self._lock:
            if counter <= self.last:
                return None
            self.last = counter
        return self._xor(counter, body)


# --- Prise ---

class SocketPipe:
    """sendall / recv_exact sur une socket bloquante (avec délai). close()
    débloque toujours un recv_exact en cours dans un autre fil : sous
    macOS, shutdown() ne réveille pas un fil qui attend une socket à délai
    (refus d'un appairage sur la calculatrice, point 8) ; l'attente se fait
    donc par tranches de WAKE_S qui regardent si la liaison a été fermée."""

    WAKE_S = 0.2

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.closed = False
        self._timeout = sock.gettimeout()

    def sendall(self, data: bytes) -> None:
        self.sock.sendall(data)

    def settimeout(self, seconds) -> None:
        self._timeout = seconds
        self.sock.settimeout(seconds)

    def close(self) -> None:
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()

    def _wait_readable(self) -> None:
        deadline = None if self._timeout is None else time.monotonic() + self._timeout
        while True:
            if self.closed:
                raise ConnectionError("liaison fermée")
            wait = self.WAKE_S if deadline is None else min(self.WAKE_S, deadline - time.monotonic())
            if wait <= 0:
                raise TimeoutError("timed out")
            try:
                readable, _, _ = select.select([self.sock], [], [], wait)
            except (OSError, ValueError):
                raise ConnectionError("liaison fermée") from None
            if readable:
                return

    def recv_exact(self, count: int) -> bytes:
        chunks = []
        while count:
            self._wait_readable()
            chunk = self.sock.recv(count)
            if not chunk:
                raise ConnectionError("liaison fermée")
            chunks.append(chunk)
            count -= len(chunk)
        return b"".join(chunks)


def _send_message(pipe, data: bytes) -> None:
    pipe.sendall(struct.pack("<H", len(data)) + data)


def _recv_message(pipe) -> bytes:
    (length,) = struct.unpack("<H", pipe.recv_exact(2))
    return pipe.recv_exact(length)


# --- Poignée de main ---

class Hello:
    def __init__(self, mode_or_status, ident: bytes, public: bytes, nonce: bytes, name: str):
        self.code, self.ident, self.public, self.nonce, self.name = mode_or_status, ident, public, nonce, name

    def encode(self) -> bytes:
        name = self.name.encode("utf-8")[:32]
        return MAGIC + bytes([VERSION, self.code]) + self.ident + self.public + self.nonce + name

    @staticmethod
    def decode(data: bytes) -> "Hello":
        fixed = 6 + ID_SIZE + DH_SIZE + NONCE_SIZE
        if len(data) < fixed or data[:4] != MAGIC:
            raise SecureError("pas un pair NUM Link sans fil")
        if data[4] != VERSION:
            raise SecureError(f"version {data[4]} non gérée")
        o = 6
        ident = data[o:o + ID_SIZE]
        public = data[o + ID_SIZE:o + ID_SIZE + DH_SIZE]
        nonce = data[o + ID_SIZE + DH_SIZE:fixed]
        return Hello(data[5], ident, public, nonce, data[fixed:].decode("utf-8", errors="replace"))


class Channel:
    """Liaison établie : enregistrements chiffrés dans les deux sens."""

    def __init__(self, pipe, send: RecordCipher, receive: RecordCipher, peer_id: bytes, peer_name: str,
                 paired_now=False, datagrams=None):
        self.pipe, self._send, self._receive = pipe, send, receive
        self.peer_id, self.peer_name = peer_id, peer_name
        self.paired_now = paired_now
        # (DatagramCipher d'envoi, de réception) : canal 3 en UDP
        self.datagram_send, self.datagram_receive = datagrams or (None, None)

    def send(self, kind: int, payload: bytes = b"") -> None:
        for start in range(0, max(1, len(payload)), MAX_RECORD):
            self.pipe.sendall(self._send.seal(kind, payload[start:start + MAX_RECORD]))

    def receive(self):
        """(type, données) ; bloque jusqu'au prochain enregistrement."""
        header = self.pipe.recv_exact(3)
        length = struct.unpack("<H", header[1:3])[0]
        if length > MAX_RECORD:
            raise SecureError("enregistrement trop long")
        body = self.pipe.recv_exact(length)
        tag = self.pipe.recv_exact(TAG_SIZE)
        return self._receive.open(header, body, tag)


def _transcript(client: Hello, server: Hello) -> bytes:
    return hashlib.sha256(client.encode() + server.encode()).digest()


def _session(shared: bytes, key: bytes, transcript: bytes, is_client: bool):
    keys = hkdf(shared + key, transcript, b"numw cles de session", 128)
    c2s = RecordCipher(keys[0:32], keys[32:64])
    s2c = RecordCipher(keys[64:96], keys[96:128])
    return (c2s, s2c) if is_client else (s2c, c2s)


def _datagrams(shared: bytes, key: bytes, transcript: bytes, is_client: bool):
    """Clés des datagrammes UDP, à part de celles des enregistrements (un
    même flux de clé ne sert jamais aux deux)."""
    keys = hkdf(shared + key, transcript, b"numw datagrammes", 136)
    session_id = keys[128:136]
    c2s = DatagramCipher(keys[0:32], keys[32:64], session_id)
    s2c = DatagramCipher(keys[64:96], keys[96:128], session_id)
    return (c2s, s2c) if is_client else (s2c, c2s)


def _prove(pipe, shared, key, transcript, mine: bytes, theirs: bytes) -> None:
    """Chaque côté prouve qu'il a la clé d'appairage (le client d'abord)."""
    auth = hkdf(shared + key, transcript, b"numw authentification")
    if mine == b"client":
        _send_message(pipe, _mac(auth, mine))
        try:
            proof = _recv_message(pipe)
        except (ConnectionError, OSError) as error:
            raise SecureError("le Pi a refusé la clé d'appairage (appairage oublié de son côté ?)") from error
        if not hmac.compare_digest(proof, _mac(auth, theirs)):
            raise SecureError("le Pi n'a pas la clé d'appairage (autre Pi, ou appairage oublié)")
    else:
        if not hmac.compare_digest(_recv_message(pipe), _mac(auth, theirs)):
            raise SecureError("le pair n'a pas la clé d'appairage")
        _send_message(pipe, _mac(auth, mine))


def _pair_rounds(pipe, base: bytes, code: int, is_client: bool) -> bytes:
    """14 tours : dans chaque tour, le client s'engage, le Pi s'engage, le
    client révèle, le Pi vérifie puis révèle, le client vérifie. Rend le
    hachage de tous les aléas (entre dans la clé d'appairage)."""
    me, them = (b"c", b"s") if is_client else (b"s", b"c")
    history = hashlib.sha256()
    for i in range(CODE_BITS):
        bit = bytes([(code >> i) & 1])
        index = bytes([i])
        nonce = secrets.token_bytes(NONCE_SIZE)
        commit = _mac(base, me, index, nonce, bit)
        if is_client:
            _send_message(pipe, commit)
            their_commit = _recv_message(pipe)
            _send_message(pipe, nonce)
            their_nonce = _recv_message(pipe)
        else:
            their_commit = _recv_message(pipe)
            _send_message(pipe, commit)
            their_nonce = _recv_message(pipe)
            if not hmac.compare_digest(_mac(base, them, index, their_nonce, bit), their_commit):
                raise WrongCode("code faux")
            _send_message(pipe, nonce)
        if is_client and not hmac.compare_digest(_mac(base, them, index, their_nonce, bit), their_commit):
            raise WrongCode("code faux")
        history.update(nonce + their_nonce if is_client else their_nonce + nonce)
    return history.digest()


def client_handshake(pipe, store: "PairStore", pair_code=None, expect_id: bytes = None) -> Channel:
    """Côté Mac (ou autre Pi). pair_code : None pour une connexion normale
    (clé d'appairage déjà connue), sinon une fonction qui rend le code tapé
    (appelée quand le Pi l'a affiché)."""
    private, public = dh_keypair()
    mode = MODE_PAIR if pair_code is not None else MODE_CONNECT
    mine = Hello(mode, store.ident, public, secrets.token_bytes(NONCE_SIZE), store.name)
    _send_message(pipe, mine.encode())
    theirs = Hello.decode(_recv_message(pipe))
    if theirs.code != STATUS_OK:
        raise SecureError(STATUS_TEXT.get(theirs.code, f"refusé ({theirs.code})"))
    if expect_id is not None and theirs.ident != expect_id:
        raise SecureError("ce n'est pas le Pi attendu")
    shared = dh_shared(private, theirs.public)
    transcript = _transcript(mine, theirs)
    if mode == MODE_PAIR:
        code = pair_code()
        if code is None or not 0 <= int(code) <= 9999:
            raise SecureError("code à 4 chiffres attendu")
        base = hkdf(shared, transcript, b"numw appairage")
        try:
            history = _pair_rounds(pipe, base, int(code), True)
        except (ConnectionError, OSError) as error:
            # Le Pi coupe sans révéler son aléa quand le code ne va pas
            raise WrongCode("code refusé par le Pi") from error
        key = hkdf(shared, transcript + history, b"numw cle d'appairage")
        store.remember(theirs.ident, theirs.name, key)
    else:
        key = store.key_for(theirs.ident)
        if key is None:
            raise SecureError(f"{theirs.name} n'est pas appairé : pisim pair")
    _prove(pipe, shared, key, transcript, b"client", b"server")
    send, receive = _session(shared, key, transcript, True)
    return Channel(pipe, send, receive, theirs.ident, theirs.name, paired_now=mode == MODE_PAIR,
                   datagrams=_datagrams(shared, key, transcript, True))


class PairingGuard:
    """Côté Pi : code à usage unique, 3 codes faux à la suite = appairage
    refusé pendant LOCK_S."""

    MAX_FAILURES = 3
    LOCK_S = 300.0

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.failures = 0
        self.locked_until = 0.0

    @property
    def locked(self) -> bool:
        return self.clock() < self.locked_until

    def new_code(self) -> int:
        return secrets.randbelow(10000)

    def failed(self) -> None:
        self.failures += 1
        if self.failures >= self.MAX_FAILURES:
            self.failures = 0
            self.locked_until = self.clock() + self.LOCK_S

    def succeeded(self) -> None:
        self.failures = 0


def server_handshake(pipe, store: "PairStore", guard: PairingGuard, show_code=None, allow_pairing=True) -> Channel:
    """Côté Pi. show_code(code) affiche le code (calculatrice, journal)."""
    theirs = Hello.decode(_recv_message(pipe))
    private, public = dh_keypair()
    status = STATUS_OK
    key = None
    if theirs.code == MODE_PAIR:
        if guard.locked:
            status = STATUS_LOCKED
        elif not allow_pairing:
            status = STATUS_REFUSED
    else:
        key = store.key_for(theirs.ident)
        if key is None:
            status = STATUS_UNKNOWN
    mine = Hello(status, store.ident, public, secrets.token_bytes(NONCE_SIZE), store.name)
    _send_message(pipe, mine.encode())
    if status != STATUS_OK:
        raise SecureError(f"{theirs.name or 'pair'} : {STATUS_TEXT[status]}")
    shared = dh_shared(private, theirs.public)
    transcript = _transcript(theirs, mine)
    if theirs.code == MODE_PAIR:
        code = guard.new_code()
        if show_code is not None:
            show_code(code, theirs.name)
        base = hkdf(shared, transcript, b"numw appairage")
        try:
            history = _pair_rounds(pipe, base, code, False)
        except WrongCode:
            guard.failed()
            raise
        guard.succeeded()
        key = hkdf(shared, transcript + history, b"numw cle d'appairage")
        store.remember(theirs.ident, theirs.name, key)
    _prove(pipe, shared, key, transcript, b"server", b"client")
    send, receive = _session(shared, key, transcript, False)
    return Channel(pipe, send, receive, theirs.ident, theirs.name, paired_now=theirs.code == MODE_PAIR,
                   datagrams=_datagrams(shared, key, transcript, False))


# --- Clés d'appairage, hors git ---

def default_config_path(app: str) -> str:
    """~/.config/<app>/sans-fil.json (PISIM_SANS_FIL_FICHIER pour les essais).
    Pas PISIM_SANS_FIL : le service num-link y met ses options
    (« --sans-fil --bluetooth »), qui devenaient le nom du fichier."""
    override = os.environ.get("PISIM_SANS_FIL_FICHIER")
    if override:
        return override
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, app, "sans-fil.json")


_SAVE_LOCK = threading.RLock()     # PairStore._save

class PairStore:
    """Identité de cette machine et clés d'appairage de ses pairs, dans un
    fichier JSON en mode 600 (dossier 700), hors du dépôt."""

    def __init__(self, path: str, default_name: str, default_ident: bytes = None):
        """default_ident : identifiant d'une identité créée ici (le Pi le tire
        de son numéro de série : le même après une réinstallation ou un
        renommage) ; sinon tiré au hasard."""
        self.path = path
        self.data = {"moi": None, "pairs": {}}
        try:
            with open(path, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self.data.update(loaded)
        except (OSError, ValueError):
            pass
        if not self.data.get("moi"):
            ident = default_ident.hex() if default_ident and len(default_ident) == ID_SIZE \
                else secrets.token_hex(ID_SIZE)
            self.data["moi"] = {"id": ident, "nom": default_name}
            self._save()
        # Une fiche qui pointe vers soi (même identifiant, ou même nom de
        # module) ferait relier le module à lui-même : retirée au démarrage
        self.dropped_self = self.drop_self()

    def is_self(self, ident: bytes = None, name: str = None) -> bool:
        """Cet identifiant ou ce nom de module est-il celui de cette machine ?"""
        if ident is not None and bytes(ident) == self.ident:
            return True
        # Par le nom seulement pour un nom de module unique (NUM-xxxx) : un nom
        # générique (« Strates » sur chaque Pi) désigne aussi les autres
        return bool(name) and name == self.name and _MODULE_NAME.fullmatch(name) is not None

    def drop_self(self) -> list:
        """Retire les fiches d'appairage qui pointent vers soi -> [nom]."""
        gone = [(ident, entry.get("nom")) for ident, entry in self.data["pairs"].items()
                if self.is_self(bytes.fromhex(ident), entry.get("nom"))]
        for ident, _ in gone:
            del self.data["pairs"][ident]
        if gone:
            self._save()
        return [name or ident for ident, name in gone]

    @property
    def ident(self) -> bytes:
        return bytes.fromhex(self.data["moi"]["id"])

    @property
    def name(self) -> str:
        return self.data["moi"].get("nom") or "NUM"

    def rename(self, name: str) -> None:
        if name and self.data["moi"].get("nom") != name:
            self.data["moi"]["nom"] = name
            self._save()

    def key_for(self, ident: bytes):
        entry = self.data["pairs"].get(ident.hex())
        return bytes.fromhex(entry["cle"]) if entry else None

    def remember(self, ident: bytes, name: str, key: bytes, **extra) -> None:
        if self.is_self(ident, name):
            return                      # jamais d'appairage avec soi-même
        entry = self.data["pairs"].get(ident.hex(), {})
        entry.update({"nom": name, "cle": key.hex(), "depuis": entry.get("depuis") or time.strftime("%Y-%m-%d %H:%M")})
        entry.update(extra)
        self.data["pairs"][ident.hex()] = entry
        self._save()

    def note(self, ident: bytes, **extra) -> None:
        """Garde une information non secrète (dernière adresse vue)."""
        entry = self.data["pairs"].get(ident.hex())
        if entry is not None and any(entry.get(k) != v for k, v in extra.items()):
            entry.update(extra)
            self._save()

    def seen(self, ident: bytes, name: str):
        """Le pair s'est présenté (poignée de main réussie) : son nom actuel
        remplace l'ancien, l'identifiant (stable) reste la clé. -> ancien nom
        s'il a changé, sinon None."""
        entry = self.data["pairs"].get(ident.hex())
        if entry is None:
            return None
        old = entry.get("nom")
        entry["vu"] = time.strftime("%Y-%m-%d %H:%M")
        if name:
            entry["nom"] = name
        self._save()
        return old if name and old != name else None

    @staticmethod
    def _recent(entry) -> str:
        return entry.get("vu") or entry.get("depuis") or ""

    def tidy(self, stale_days: float = None, now: float = None, modules_only: bool = False) -> list:
        """Oublie les pairs qui ne servent plus -> [(identifiant hex, nom)] :
        plusieurs pairs du même nom (appairé à nouveau après une
        réinstallation) : le plus récent est gardé ; avec stale_days, aussi
        un pair pas vu depuis stale_days jours quand un autre a été vu
        depuis (un Pi qui a changé d'identifiant, NUM-2423 à côté de
        NUM-5B12, ou qui n'existe plus). Le pair vu en dernier reste
        toujours. modules_only : seulement les doublons des modules (noms
        NUM-…, uniques : tirés du numéro de série) ; deux Mac peuvent porter
        le même nom."""
        best = {}
        ordered = sorted(self.data["pairs"].items(), key=lambda item: self._recent(item[1]), reverse=True)
        for ident, entry in ordered:
            best.setdefault(entry.get("nom"), ident)
        gone = [(ident, entry.get("nom")) for ident, entry in self.data["pairs"].items()
                if best.get(entry.get("nom")) != ident
                and (not modules_only or str(entry.get("nom", "")).startswith("NUM-"))]
        if stale_days is not None and ordered:
            newest = self._recent(ordered[0][1])
            limit = time.strftime("%Y-%m-%d %H:%M", time.localtime((now or time.time()) - stale_days * 86400))
            gone += [(ident, entry.get("nom")) for ident, entry in ordered[1:]
                     if (ident, entry.get("nom")) not in gone
                     and self._recent(entry) < limit and self._recent(entry) < newest]
        for ident, _ in gone:
            del self.data["pairs"][ident]
        if gone:
            self._save()
        return gone

    def forget(self, name_or_id: str) -> list:
        gone = [ident for ident, entry in self.data["pairs"].items()
                if ident == name_or_id or entry.get("nom") == name_or_id]
        for ident in gone:
            del self.data["pairs"][ident]
        if gone:
            self._save()
        return gone

    def pairs(self):
        """[(identifiant, nom, entrée)], le pair vu le plus récemment d'abord
        (c'est lui que le Mac cherche en premier)."""
        ordered = sorted(self.data["pairs"].items(), key=lambda item: self._recent(item[1]), reverse=True)
        return [(bytes.fromhex(i), e.get("nom", "?"), e) for i, e in ordered
                if not self.is_self(bytes.fromhex(i), e.get("nom"))]

    def _save(self) -> None:
        # Un fil à la fois : la poignée de main du serveur et celle du pont
        # (deux ponts croisés) écrivaient le même .tmp, l'une perdait son os.replace
        with _SAVE_LOCK:
            folder = os.path.dirname(self.path)
            if folder:
                os.makedirs(folder, mode=0o700, exist_ok=True)
            tmp = self.path + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1)
            os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

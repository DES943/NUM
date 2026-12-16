"""Deux modules NUM reliés : calculatrice A ↔ Pi A ↔ Pi B ↔ calculatrice B
(docs/sans-fil.md §8).

Le Pi qui propose la session (B, « invité ») se connecte au Pi A comme le
ferait le Mac (WifiClientLink, même appairage par code) : quand la
calculatrice A ouvre Discussion, Fichiers ou Pong, le relais de A la lui
confie. B confie de la même façon sa propre calculatrice à un pair local
(LocalPeer, sans réseau) au lieu d'un Mac. Le pont tient donc deux sessions
NUM Link côté Pi, une par calculatrice, et fait passer :

- la Discussion (canal 2, port 1) d'une calculatrice à l'autre ;
- les fichiers : « /envoyer NOM.py » tapé dans Discussion copie le script
  de cette calculatrice vers l'autre (service fichiers, canal 1) ;
- Pong (canal 3, port 16) : la première calculatrice qui envoie un ÉTAT
  mène la partie, l'autre le reçoit, passe en invitée et répond par sa
  RAQUETTE, comme pi-sim (§8.4).

La vidéo reste locale à chaque Pi (la bibliothèque n'est pas relayée).
Le Pi A n'a rien de nouveau à faire : c'est son relais habituel.
"""

import time
from collections import deque

from . import files, secure
from .pong import PADDLE, PORT_GAME, STATE, STATE_SIZE
from .session import (CAP_CHAT, CAP_FILES, CAP_INBOX_CHAT, CAP_RELAY, PORT_CHAT, WIRELESS_WINDOW, Hello,
                      Session)

INVITE_EVERY_S = 60.0      # invitation à Pong : au plus une par minute
HOST_TIMEOUT = 3.0         # s sans ÉTAT de l'hôte de Pong : l'autre peut mener
SEND_COMMAND = "/envoyer"
HELP_COMMAND = "/aide"
CHAT_MAX = 255


OUTBOX_SIZE = 256          # messages en attente par calculatrice (Discussion fermée, file pleine)
DISCUSSION_NAME = "NUM"    # HELLO de Discussion (wireless.DISCUSSION_NAME)
PONG_NAME = "NUM Pong"     # HELLO de Pong

class LocalPeer:
    """Pair « sans réseau » : ce que RelayLink attend d'une PeerConnection,
    branché sur des files en mémoire. L'autre bout est LocalClientLink."""

    transport = "local"
    address = None

    def __init__(self, name: str, ident: bytes, target_ident: bytes = None, target_name: str = None):
        self.name, self.ident = name, ident
        # Module visé par le pont : le relais reconnaît un pont croisé (wireless.CROSSED_REASON)
        self.target_ident, self.target_name = target_ident, target_name
        self.wake = None             # relance la connexion du pont (WifiClientLink.retry_now)
        self.closed = False
        self.reason = None
        self.bytes_in = self.bytes_out = 0
        self.to_relay = deque()      # (genre, données) vers RelayLink
        self.to_client = deque()     # (genre, données) vers LocalClientLink

    # Côté RelayLink
    def events(self, limit=64):
        for _ in range(limit):
            if not self.to_relay:
                return
            yield self.to_relay.popleft()

    def send(self, kind: int, payload: bytes = b"") -> bool:
        if self.closed:
            return False
        self.to_client.append((kind, bytes(payload)))
        return True

    def tick(self) -> bool:
        return not self.closed

    def close(self, reason="fermée", bye=False) -> None:
        if self.closed:
            return
        self.closed = True
        self.reason = reason
        self.to_client.append((None, reason))


class LocalClientLink:
    """Liaison d'une session pi-sim vers la calculatrice de ce Pi, à travers
    son relais (LocalPeer) : la même chose que WifiClientLink, sans réseau."""

    def __init__(self, session: Session, peer: LocalPeer, log=print):
        self.session, self.peer, self._log = session, peer, log
        self.calc_up = False
        self.flow_window = None
        self.flow_unit = 0
        self.fast_outstanding = 0
        self.always_active = False
        session.fast_ready = self.fast_ready

    def send(self, data: bytes) -> None:
        if self.calc_up and not self.peer.closed:
            if self.flow_window is not None and data[:2] == b"NM" and len(data) > 3 and data[3] == 3:
                from .wireless import flow_weight
                self.fast_outstanding += flow_weight(len(data), self.flow_unit)
            self.peer.to_relay.append((secure.REC_DATA, bytes(data)))

    def fast_ready(self) -> bool:
        return self.flow_window is None or self.fast_outstanding < self.flow_window

    @property
    def queued_frames(self) -> int:
        return self.fast_outstanding

    def close_client(self) -> None:
        pass                    # la calculatrice reste là : nouveau HELLO à sa prochaine app

    def close(self) -> None:
        if not self.peer.closed:
            self.peer.to_relay.append((secure.REC_BYE, b""))
            self.peer.close("pont fermé")

    def describe(self) -> str:
        return "calculatrice locale (relais)"

    def poll(self) -> None:
        while self.peer.to_client:
            kind, data = self.peer.to_client.popleft()
            if kind == secure.REC_DATA:
                if self.calc_up:
                    self.session.feed(data)
            elif kind == secure.REC_CALC_UP:
                self.calc_up = True
                self.session.link_opened()
            elif kind == secure.REC_CALC_DOWN:
                if self.calc_up:
                    self.calc_up = False
                    self.session.link_closed()
            elif kind == secure.REC_FLOW and len(data) >= 2:
                from .wireless import parse_flow
                self.flow_window, self.flow_unit = parse_flow(data)
            elif kind == secure.REC_CREDIT and len(data) >= 2:
                self.fast_outstanding = max(0, self.fast_outstanding - int.from_bytes(data[:2], "little"))
            elif kind is None:
                if self.calc_up:
                    self.calc_up = False
                    self.session.link_closed()


class Side:
    """Une des deux calculatrices du pont."""

    def __init__(self, label: str, session: Session, link):
        self.label, self.session, self.link = label, session, link
        self.last_state = 0.0       # dernier ÉTAT de Pong envoyé par cette calculatrice
        session.set_fast_latest_only(PORT_GAME)

    @property
    def ready(self) -> bool:
        return self.session.connected


class Bridge:
    """Pont entre la calculatrice de ce Pi (via relay, son RelayLink) et
    celle d'un autre module (target, want_id ; pair_code : fonction qui rend
    le code à 4 chiffres affiché chez l'autre, pour un premier appairage)."""

    def __init__(self, relay, store: secure.PairStore, target=None, want_id: bytes = None, pair_code=None,
                 transport="wifi", log=print, ble_connect=None, discover_timeout=3.0, retry_s=None,
                 clock=time.monotonic, ble_name=None, target_name=None):
        from . import wireless
        self.relay, self.store, self._log, self._clock = relay, store, log, clock
        self.closed = False
        self.transfers = 0
        self.forwarded = {"chat": 0, "pong": 0}
        self._busy = False
        # Tests (tout dans un fil) : fait aussi avancer l'autre Pi pendant un transfert
        self.extra_pump = None
        hello = Hello(name=f"{store.name} (module)"[:32], window=WIRELESS_WINDOW,
                      capabilities=CAP_CHAT | CAP_FILES | CAP_RELAY)
        remote_session = Session(send_bytes=lambda data: self.remote_link.send(data),
                                 close_link=lambda: self.remote_link.close_client(), log=self._log_remote,
                                 hello=hello, clock=clock)
        options = {} if retry_s is None else {"retry_s": retry_s}
        # Personne en face : les essais s'espacent (2, 4, 8… 60 s)
        options["retry_max_s"] = wireless.BRIDGE_RETRY_MAX_S
        self.remote_link = wireless.WifiClientLink(
            remote_session, store, log=self._log_remote, target=target, want_id=want_id, pair_code=pair_code,
            discover_timeout=discover_timeout, transport=transport, ble_connect=ble_connect, ble_name=ble_name,
            **options)
        # Nom du module visé (jamais celui de ce module : « pont vers NUM-5B12 »
        # sur NUM-5B12 faisait croire à un pont vers soi)
        self.target_name = target_name or ble_name
        self.peer = LocalPeer(f"pont vers {self.target_name or 'un autre module'}", store.ident,
                              target_ident=want_id, target_name=self.target_name)
        self.peer.wake = self.remote_link.retry_now
        local_session = Session(send_bytes=lambda data: self.local_link.send(data),
                                close_link=lambda: None, log=self._log_local,
                                hello=Hello(name=f"{store.name} (module)"[:32], window=WIRELESS_WINDOW,
                                            capabilities=CAP_CHAT | CAP_FILES | CAP_RELAY), clock=clock)
        self.local_link = LocalClientLink(local_session, self.peer, log=log)
        self.remote = Side("l'autre calculatrice", remote_session, self.remote_link)
        self.local = Side("cette calculatrice", local_session, self.local_link)
        self.pong_host = None
        self._invited_at = -INVITE_EVERY_S
        self._remote_invited_at = -INVITE_EVERY_S
        # Lot 2 : fichiers « /envoyer » gardés jusqu'à ce que l'autre
        # calculatrice ouvre Discussion ou Fichiers : (cible, nom, octets)
        self.pending_files = deque()
        # Messages en attente pour chaque calculatrice, dans l'ordre : remis
        # dès que Discussion y est ouverte et que la file du canal 2 a de la
        # place ; annoncés par une notification sinon. Rien n'est jeté.
        self.outbox = {id(self.local): deque(), id(self.remote): deque()}
        # Notifications pour l'autre calculatrice (à travers son Pi)
        # Point 8 : réception en arrière-plan chez l'autre module (REC_INBOX)
        self._inbox_seq = 0
        self._inbox_wait = None          # (n°, envoyé à, genre, objet) en attente d'accusé
        self._inbox_retry_at = 0.0
        self._inbox_silent = 0           # essais de suite sans aucune réponse
        self._inbox_mute = None          # liaison dont le Pi ignore REC_INBOX (Pi d'avant)
        from .presence import Notifier
        self.remote_notifier = Notifier(clock=clock)
        remote_session.on_notify_ack = self.remote_notifier.acked
        relay.server.ready.put(self.peer)       # le relais confie la calculatrice au pont
        self._log("pont : en route vers l'autre module")

    def _log_remote(self, message):
        self._log(f"pont, autre module : {message}")

    def _log_local(self, message):
        self._log(f"pont, calculatrice locale : {message}")

    # --- État ---

    @property
    def peer_name(self):
        return self.remote_link.peer_name

    @property
    def peer_ident(self):
        """Identifiant de l'autre module (liaison établie), sinon celui visé."""
        conn = self.remote_link.conn
        return conn.ident if conn is not None else self.remote_link.want_id

    @property
    def connected(self) -> bool:
        """Échange réellement établi : liaison chiffrée ouverte ET session
        (HELLO) ouverte avec l'autre module."""
        return self.remote_link.conn is not None and self.remote.session.connected

    @property
    def verified(self) -> bool:
        """Lot 1 : établi ET un aller-retour chiffré récent avec l'autre module."""
        return self.connected and self.remote_link.verified()

    @property
    def error(self):
        return self.remote_link.error

    @property
    def stood_down(self) -> bool:
        """Pont croisé : le pont de l'autre module tient la liaison, celui-ci
        s'est retiré (le module reste « relié »)."""
        from .wireless import CROSSED_REASON
        return self.peer.closed and self.peer.reason == CROSSED_REASON

    def describe(self) -> str:
        if self.error:
            return f"pont : {self.error}"
        if not self.connected:
            return "pont : connexion à l'autre module…"
        sides = ", ".join(f"{side.label} {'prête' if side.ready else 'absente'}" for side in (self.local, self.remote))
        return f"pont avec « {self.peer_name} » ({sides})"

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.remote_link.close()
        self.local_link.close()
        self._log("pont fermé")

    # --- Boucle ---

    def _pump_links(self) -> None:
        self.remote_link.poll()
        self.local_link.poll()
        self.remote.session.tick()
        self.local.session.tick()

    def poll(self) -> None:
        if self.closed or self._busy:
            return
        if self.stood_down:
            self.close()
            return
        self._pump_links()
        for side, other in ((self.local, self.remote), (self.remote, self.local)):
            self._forward_normal(side, other)
            self._forward_fast(side, other)
        self._deliver_mailbox()

    def _pong_open(self) -> bool:
        hello = getattr(self.relay, "_calc_hello", None)
        return self.local.ready and hello is not None and hello.name == PONG_NAME

    def _invite_to_pong(self, now: float) -> None:
        """L'autre calculatrice joue à Pong et celle-ci n'y est pas : une
        invitation (Maj + OK ouvre Pong), au plus une par minute."""
        if self._pong_open() or now - self._invited_at < INVITE_EVERY_S:
            return
        notify = getattr(self.relay, "notify", None)
        if notify is None:
            return
        from .presence import N_PONG_INVITE
        self._invited_at = now
        notify(N_PONG_INVITE, f"{self.peer_name or 'Module'} vous invite à Pong")

    def _invite_remote_to_pong(self, now: float) -> None:
        """Lot 2 : cette calculatrice joue, l'autre n'est pas dans Pong : son
        Pi la prévient (au plus une fois par minute)."""
        hello = self.remote.session.remote_hello if self.remote.ready else None
        if (hello is not None and hello.name == PONG_NAME) or now - self._remote_invited_at < INVITE_EVERY_S:
            return
        from .presence import N_PONG_INVITE
        self._remote_invited_at = now
        self.remote_notifier.add(N_PONG_INVITE, f"{self.store.name} vous invite à Pong")

    @property
    def mailbox(self):
        """Messages en attente pour cette calculatrice."""
        return self.outbox[id(self.local)]

    def _discussion_open(self, side=None) -> bool:
        """Discussion est l'app ouverte sur la calculatrice de ce côté (pas
        Fichiers ni Pong, qui ne lisent pas le chat). Ici : HELLO vu par le
        relais ; en face : HELLO de l'autre calculatrice dans sa session."""
        side = side or self.local
        if side is self.local:
            hello = getattr(self.relay, "_calc_hello", None)
        else:
            hello = side.session.remote_hello
        return side.ready and (hello is None or hello.name == DISCUSSION_NAME)

    def _takes_chat(self, side) -> bool:
        """La calculatrice de ce côté lit le chat maintenant : Discussion, ou
        une app relayée avec la boîte de réception (Fichiers, Pong ;
        inbox.h côté calculatrice)."""
        if self._discussion_open(side):
            return True
        if not side.ready:
            return False
        hello = getattr(self.relay, "_calc_hello", None) if side is self.local else side.session.remote_hello
        return hello is not None and bool(hello.capabilities & CAP_INBOX_CHAT)

    @property
    def inbox_mute(self) -> bool:
        """Le Pi de l'autre module ignore REC_INBOX (Pi d'avant)."""
        return self._inbox_mute is not None and self._inbox_mute is self.remote_link.conn

    def _deliver_mailbox(self) -> None:
        """Remise dans l'ordre ; un message ne quitte la file qu'une fois
        accepté par le canal 2 (fiable : accusé, renvoi, sans doublon), ou
        accusé par le Pi de l'autre module (réception en arrière-plan)."""
        for side in (self.local, self.remote):
            waiting = self.outbox[id(side)]
            if side is self.remote and self._inbox_wait is not None:
                continue                     # un envoi REC_INBOX attend son accusé
            while waiting and self._takes_chat(side):
                if not side.session.send_normal(PORT_CHAT, waiting[0]):
                    break                    # file pleine : au prochain tour
                waiting.popleft()
                self.forwarded["chat"] += 1
        # Calculatrice de ce Pi hors des apps relayées (Labo, Vidéo…) : son
        # Pi la sert lui-même, si son app a la boîte de réception
        deliver = getattr(self.relay, "deliver_chat", None)
        local = self.outbox[id(self.local)]
        while local and not self.local.ready and deliver is not None and deliver(local[0]):
            local.popleft()
            self.forwarded["chat"] += 1
        self._remote_inbox()
        if self.remote.ready:
            payload = self.remote_notifier.due()
            if payload is not None:
                self.remote.session.send_notice(payload)
        elif self.remote_link.conn is not None:
            # Lot 2 : l'autre calculatrice est ailleurs (Labo, Vidéo…) : son Pi
            # la prévient lui-même (REC_NOTICE) ; TCP la porte, pas d'accusé
            payload = self.remote_notifier.due()
            if payload is not None and len(payload) > 4:
                from . import secure
                if self.remote_link.conn.send(secure.REC_NOTICE, payload[4:]):
                    self.remote_notifier.acked(payload[:4])
        self._send_pending_files()

    def _remote_inbox(self) -> None:
        """Calculatrice de l'autre module hors des apps relayées : le message
        en tête (puis un script en attente) part à son Pi (REC_INBOX), qui
        le lui remet s'il peut ; retiré d'ici à l'accusé « remis »."""
        from . import wireless
        conn = self.remote_link.conn
        now = self._clock()
        acks = self.remote_link.inbox_acks if hasattr(self.remote_link, "inbox_acks") else ()
        while acks:
            number, state = acks.popleft()
            wait = self._inbox_wait
            if wait is None or number != wait[0]:
                continue
            self._inbox_wait, self._inbox_silent = None, 0
            if state == wireless.INBOX_OK:
                self._inbox_delivered(wait[2], wait[3])
            else:
                self._inbox_retry_at = now + wireless.INBOX_RETRY_S
        if conn is None or self.remote.ready:
            if self._inbox_wait is not None and now - self._inbox_wait[1] >= wireless.INBOX_RETRY_S:
                self._inbox_wait = None      # l'autre calculatrice est revenue : chemin habituel
            return
        if self._inbox_wait is not None:
            if now - self._inbox_wait[1] < wireless.INBOX_RETRY_S:
                return
            self._inbox_wait = None
            self._inbox_silent += 1
            if self._inbox_silent >= wireless.INBOX_TRIES:
                self._inbox_mute = conn
                self._log("pont : le Pi de l'autre module ne reçoit pas en arrière-plan (pi-sim d'avant) ; "
                          "les messages attendent Discussion")
        if self.inbox_mute or now < self._inbox_retry_at:
            return
        waiting = self.outbox[id(self.remote)]
        if waiting:
            kind, item, body = "chat", waiting[0], bytes([1]) + waiting[0]
        else:
            item = next((f for f in self.pending_files if f[0] is self.remote
                         and len(f[2]) <= wireless.INBOX_FILE_MAX), None)
            if item is None:
                return
            name = item[1].encode("utf-8")[:255]
            kind, body = "file", bytes([2, len(name)]) + name + item[2]
        from . import secure
        self._inbox_seq = (self._inbox_seq + 1) & 0xFFFFFFFF
        number = self._inbox_seq.to_bytes(4, "little")
        if conn.send(secure.REC_INBOX, number + body):
            self._inbox_wait = (number, now, kind, item)

    def _inbox_delivered(self, kind, item) -> None:
        if kind == "chat":
            waiting = self.outbox[id(self.remote)]
            if waiting and waiting[0] is item:
                waiting.popleft()
                self.forwarded["chat"] += 1
            return
        if item in self.pending_files:
            self.pending_files.remove(item)
            self.transfers += 1
            if self.local.ready:
                self.local.session.send_chat((f"[module] {item[1]} remis à l'autre calculatrice "
                                              f"({len(item[2])} octets)")[:CHAT_MAX])

    def _announce(self, side, text: str) -> None:
        """Message arrivé pour une calculatrice où Discussion est fermée."""
        from .presence import N_MESSAGE
        sender = self.peer_name if side is self.local else self.store.name
        notice = f"{sender or 'Module'} vous a envoyé : {text}"
        if side is self.local:
            notify = getattr(self.relay, "notify", None)
            if notify is not None:
                notify(N_MESSAGE, notice)
        else:
            self.remote_notifier.add(N_MESSAGE, notice)

    def _forward_normal(self, side: Side, other: Side) -> None:
        while (message := side.session.receive_normal()) is not None:
            port, data = message
            if port != PORT_CHAT:
                continue
            text = data.decode("utf-8", errors="replace").strip()
            if text.lower().startswith(SEND_COMMAND):
                self._send_file(side, other, text[len(SEND_COMMAND):].strip())
            elif text.lower() == HELP_COMMAND:
                side.session.send_chat("[module] /envoyer NOM.py : copie ce script vers l'autre calculatrice")
            else:
                # Toujours en file, dans l'ordre : remis tout de suite si
                # possible (_deliver_mailbox), sinon annoncé et gardé. Plus
                # de message « [module] … » à l'expéditeur (point 4a).
                waiting = self.outbox[id(other)]
                if len(waiting) >= OUTBOX_SIZE:
                    self._log("pont : 256 messages en attente, le plus ancien est remplacé")
                    waiting.popleft()
                waiting.append(bytes(data))
                if not self._discussion_open(other):
                    self._announce(other, text)
        self._deliver_mailbox()

    def _forward_fast(self, side: Side, other: Side) -> None:
        now = self._clock()
        while (message := side.session.receive_fast()) is not None:
            port, data = message
            if port != PORT_GAME or not data:
                continue
            if data[0] == STATE and len(data) >= STATE_SIZE:
                host = self.pong_host
                if host is None or (host is not side and now - host.last_state > HOST_TIMEOUT):
                    self.pong_host = side
                    self._log(f"Pong : {side.label} mène la partie")
                if side is not self.local:
                    self._invite_to_pong(now)
                else:
                    self._invite_remote_to_pong(now)
                if self.pong_host is side:
                    side.last_state = now
                    if other.ready:
                        other.session.queue_fast(PORT_GAME, data)
                        self.forwarded["pong"] += 1
            elif data[0] == PADDLE and side is not self.pong_host and other.ready:
                other.session.queue_fast(PORT_GAME, data)
                self.forwarded["pong"] += 1

    # --- Fichiers ---

    def _send_pending_files(self) -> None:
        """Lot 2 : un fichier gardé part dès que sa calculatrice est prête."""
        if not self.pending_files or self._busy:
            return
        target, name, data = self.pending_files[0]
        if not target.ready:
            # Point 8 : calculatrice de ce Pi dans une app avec la boîte (Labo) :
            # son Pi la sert ; celle de l'autre module passe par _remote_inbox
            deliver = getattr(self.relay, "deliver_file", None)
            if target is self.local and deliver is not None and self.relay.inbox():
                self._busy = True
                try:
                    if deliver(name, data):
                        self.pending_files.popleft()
                        self.transfers += 1
                        if self.remote.ready:
                            self.remote.session.send_chat((f"[module] {name} remis à l'autre calculatrice "
                                                           f"({len(data)} octets)")[:CHAT_MAX])
                finally:
                    self._busy = False
            return
        self.pending_files.popleft()
        self._busy = True
        try:
            def pump():
                self.relay.poll()
                self._pump_links()
                if self.extra_pump is not None:
                    self.extra_pump()
            files.FileClient(target.session, pump).send(name, data)
            self.transfers += 1
            target.session.send_chat((f"[module] {name} reçu de l'autre calculatrice ({len(data)} octets)")[:CHAT_MAX])
        except Exception as error:
            self._log(f"pont : {name} non remis ({error})")
        finally:
            self._busy = False

    def _send_file(self, source: Side, target: Side, name: str) -> None:
        def say(side, text):
            side.session.send_chat(("[module] " + text)[:CHAT_MAX])

        if not files.script_name_ok(name):
            say(source, "usage : /envoyer NOM.py (un script Python de cette calculatrice)")
            return
        if not target.ready:
            # Lot 2 : lu tout de suite ici, envoyé quand l'autre ouvre
            # Discussion ou Fichiers ; elle est prévenue par une notification
            self._busy = True
            try:
                def pump_source():
                    self.relay.poll()
                    self._pump_links()
                    if self.extra_pump is not None:
                        self.extra_pump()
                data = files.FileClient(source.session, pump_source).get(name)
            except Exception as error:
                say(source, f"{name} : lecture impossible ({error})")
                return
            finally:
                self._busy = False
            self.pending_files.append((target, name, data))
            say(source, f"{name} partira dès que l'autre calculatrice pourra le recevoir")
            from .presence import N_MESSAGE
            sender = self.peer_name if target is self.local else self.store.name
            text = f"{sender or 'Module'} vous envoie {name}"
            if target is self.local:
                notify = getattr(self.relay, "notify", None)
                if notify is not None:
                    notify(N_MESSAGE, text)
            else:
                self.remote_notifier.add(N_MESSAGE, text)
            return
        self._busy = True
        try:
            def pump():
                self.relay.poll()           # la calculatrice locale passe par le relais
                self._pump_links()
                if self.extra_pump is not None:
                    self.extra_pump()

            data = files.FileClient(source.session, pump).get(name)
            files.FileClient(target.session, pump).send(name, data)
            self.transfers += 1
            say(source, f"{name} envoyé ({len(data)} octets)")
            say(target, f"{name} reçu de l'autre calculatrice ({len(data)} octets)")
            self._log(f"pont : {name} copié ({len(data)} octets)")
        except files.FileError as error:
            say(source, f"envoi de {name} impossible : {error}")
        finally:
            self._busy = False

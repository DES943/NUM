"""Deux modules reliés, dans ce processus : calculatrice A <-> Pi A (relais
habituel) <-> Pi B (pont) <-> calculatrice B (docs/sans-fil.md §8).
Appairage par le code affiché sur la calculatrice A, Discussion dans les
deux sens, script copié d'une calculatrice à l'autre, Pong à deux,
reconnexion sans code, module inconnu refusé."""

import os
import re
import sys
import threading
import time

import pytest

from pisim import secure, wireless
from pisim.bridge import Bridge
from pisim.link_tcp import TcpServerLink
from pisim.pong import PADDLE, PORT_GAME, STATE, STATE_SIZE
from pisim.session import CAP_RELAY, Hello, Session

sys.path.insert(0, os.path.dirname(__file__))
from fake_calc import FakeCalculator  # noqa: E402


class Module:
    """Un Pi (session locale, relais, serveur sans fil) et sa calculatrice."""

    def __init__(self, tmp_path, name, log):
        self.store = secure.PairStore(str(tmp_path / f"{name}.json"), name)
        hello = Hello()
        hello.capabilities |= CAP_RELAY
        self.session = Session(lambda d: self.relay.send(d), lambda: self.relay.close_client(), log=log, hello=hello)
        self.server = wireless.PeerServer(self.store, port=0, host="127.0.0.1", log=log, advertise=False)
        self.relay = wireless.RelayLink(self.session, self.server, log=log)
        self.relay.inner = TcpServerLink(self.relay, "127.0.0.1", 0, log=log)
        self.calc = FakeCalculator(port=self.relay.inner.address[1], log=lambda m: log(f"calc {name}: {m}"))
        self.calc.connect()
        self.relay.extra_pump = self.calc.poll      # envoi bloquant d'un script (réception en arrière-plan)

    def pump(self):
        self.relay.poll()
        self.session.tick()
        self.calc.poll()

    def close(self):
        self.relay.close()


class Pair:
    def __init__(self, tmp_path):
        self.log = []
        self.a = Module(tmp_path, "NUM-AAAA", self.log.append)
        self.b = Module(tmp_path, "NUM-BBBB", self.log.append)
        self.bridge = None

    def link(self, pair_code=None):
        self.bridge = Bridge(self.b.relay, self.b.store, target=("127.0.0.1", self.a.server.port),
                             want_id=self.a.store.ident, pair_code=pair_code, log=self.log.append, retry_s=0.2)
        self.b.relay.services.append(self.bridge)
        self.bridge.extra_pump = lambda: (self.a.pump(), self.b.session.tick(), self.b.calc.poll())

    def pump(self):
        self.a.pump()
        self.b.pump()

    def until(self, condition, timeout=10.0):
        end = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > end:
                raise AssertionError("délai dépassé ; journal :\n" + "\n".join(map(str, self.log[-40:])))
            self.pump()
            time.sleep(0.002)

    def close(self):
        self.a.close()
        self.b.close()


@pytest.fixture
def pair(tmp_path):
    p = Pair(tmp_path)
    yield p
    p.close()


def _link_with_code(pair):
    shown = threading.Event()
    code = {}

    def typed():
        assert shown.wait(10)
        return code["value"]

    pair.until(lambda: pair.a.session.connected and pair.b.session.connected)
    pair.link(pair_code=typed)

    def code_seen():
        for text in pair.a.calc.chat:
            match = re.search(r"« NUM-BBBB » : (\d{4})", text)
            if match:
                code["value"] = int(match.group(1))
                shown.set()
                return True
        return False
    pair.until(code_seen)
    pair.until(lambda: pair.bridge.local.ready and pair.bridge.remote.ready)


def test_two_calculators_chat_files_and_pong(pair):
    _link_with_code(pair)
    assert pair.a.store.key_for(pair.b.store.ident) == pair.b.store.key_for(pair.a.store.ident)
    # Les deux calculatrices parlent au pont, plus à leur Pi
    assert pair.a.calc.session.remote_hello.name == "NUM-BBBB (module)"
    assert pair.b.calc.session.remote_hello.name == "NUM-BBBB (module)"

    # Discussion dans les deux sens
    assert pair.a.calc.session.send_chat("Bonjour B")
    pair.until(lambda: "Bonjour B" in pair.b.calc.chat)
    assert pair.b.calc.session.send_chat("Salut A, ça va ?")
    pair.until(lambda: "Salut A, ça va ?" in pair.a.calc.chat)

    # Script copié de A vers B par « /envoyer »
    script = ("print('de A à B')\n" * 300).encode()
    pair.a.calc.files.files["jeu.py"] = script
    assert pair.a.calc.session.send_chat("/envoyer jeu.py")
    pair.until(lambda: pair.b.calc.files.files.get("jeu.py") == script)
    pair.until(lambda: any("jeu.py envoyé" in t for t in pair.a.calc.chat))
    pair.until(lambda: any("jeu.py reçu" in t for t in pair.b.calc.chat))
    assert "/envoyer jeu.py" not in pair.b.calc.chat
    assert pair.a.calc.session.send_chat("/envoyer absent.py")
    pair.until(lambda: any("absent.py impossible" in t for t in pair.a.calc.chat))

    # Pong : A envoie l'ÉTAT la première, elle mène ; B répond par sa RAQUETTE
    state = bytes([STATE]) + bytes(STATE_SIZE - 1)
    paddle = bytes([PADDLE]) + bytes(12)
    got_b, got_a = [], []

    def read(calc, into):
        while (m := calc.session.receive_fast()) is not None:
            into.append(m)

    def b_has_state():
        pair.a.calc.session.queue_fast(PORT_GAME, state)
        read(pair.b.calc, got_b)
        return any(d[0] == STATE for _, d in got_b)
    pair.until(b_has_state)

    def a_has_paddle():
        pair.b.calc.session.queue_fast(PORT_GAME, paddle)
        read(pair.a.calc, got_a)
        return any(d[0] == PADDLE for _, d in got_a)
    pair.until(a_has_paddle)
    # L'ÉTAT de B (encore hôte de son côté) ne va pas chez A
    pair.b.calc.session.queue_fast(PORT_GAME, state)
    for _ in range(50):
        pair.pump()
        time.sleep(0.002)
    read(pair.a.calc, got_a)
    assert all(d[0] == PADDLE for _, d in got_a)
    assert pair.bridge.pong_host is pair.bridge.remote


def test_link_again_without_code_and_unknown_module_refused(pair, tmp_path):
    _link_with_code(pair)
    pair.bridge.close()
    pair.b.relay.services.remove(pair.bridge)
    pair.until(lambda: pair.a.session.connected and pair.b.session.connected)   # chacun revient à son Pi
    # Deuxième fois : déjà appairés, pas de code
    pair.link(pair_code=None)
    pair.until(lambda: pair.bridge.local.ready and pair.bridge.remote.ready)
    assert pair.b.calc.session.send_chat("re")
    pair.until(lambda: "re" in pair.a.calc.chat)
    # Un module inconnu, sans code : refusé, la calculatrice A ne change pas de main
    stranger = secure.PairStore(str(tmp_path / "inconnu.json"), "NUM-CCCC")
    session = Session(lambda d: None, log=pair.log.append, hello=Hello(name="intrus"))
    link = wireless.WifiClientLink(session, stranger, log=pair.log.append,
                                   target=("127.0.0.1", pair.a.server.port), want_id=pair.a.store.ident,
                                   retry_s=0.2)
    try:
        pair.until(lambda: link.error is not None)
        assert "appairé" in link.error or "inconnu" in link.error
        assert pair.a.relay.peer is not None and pair.a.relay.peer.name == "NUM-BBBB"
    finally:
        link.close()


def test_two_modules_over_bluetooth(pair):
    """Même pont, par la radio BLE simulée de test_ble (paquets de 182 octets)."""
    from test_ble import FakeRadio
    radio = FakeRadio(pair.a.server)
    shown = threading.Event()
    code = {}

    def typed():
        assert shown.wait(10)
        return code["value"]

    pair.until(lambda: pair.a.session.connected and pair.b.session.connected)
    pair.bridge = Bridge(pair.b.relay, pair.b.store, pair_code=typed, transport="ble", ble_connect=radio.connect,
                         ble_name="NUM-AAAA", log=pair.log.append, retry_s=0.2)
    pair.b.relay.services.append(pair.bridge)
    pair.bridge.extra_pump = lambda: (pair.a.pump(), pair.b.session.tick(), pair.b.calc.poll())

    def code_seen():
        for text in pair.a.calc.chat:
            match = re.search(r"« NUM-BBBB » : (\d{4})", text)
            if match:
                code["value"] = int(match.group(1))
                shown.set()
                return True
        return False
    pair.until(code_seen)
    pair.until(lambda: pair.bridge.local.ready and pair.bridge.remote.ready)
    assert pair.a.relay.peer.transport == "Bluetooth"
    assert pair.b.calc.session.send_chat("par Bluetooth")
    pair.until(lambda: "par Bluetooth" in pair.a.calc.chat)
    script = ("x = 1\n" * 2000).encode()
    pair.b.calc.files.files["bt.py"] = script
    assert pair.b.calc.session.send_chat("/envoyer bt.py")
    pair.until(lambda: pair.a.calc.files.files.get("bt.py") == script)


def test_message_kept_and_announced_while_discussion_is_closed(pair):
    """B a quitté Discussion (Fichiers ouverte) : le message de A est gardé
    par le pont, annoncé à B par une notification, puis remis quand
    Discussion se rouvre."""
    from pisim.presence import N_MESSAGE
    _link_with_code(pair)
    hello = pair.b.calc.session.local_hello
    hello.name = "NUM Fichiers"
    pair.b.calc._drop()
    pair.until(lambda: not pair.b.relay.calc_up)
    pair.b.calc.connect()
    pair.until(lambda: pair.b.relay._calc_hello is not None and pair.b.relay._calc_hello.name == "NUM Fichiers")
    assert pair.a.calc.session.send_chat("Tu es là ?")
    pair.until(lambda: (N_MESSAGE, "NUM-AAAA vous a envoyé : Tu es là ?") in pair.b.calc.session.notices)
    assert not any("message gardé" in t for t in pair.a.calc.chat)    # plus de message système
    assert "Tu es là ?" not in pair.b.calc.chat
    hello.name = "NUM"
    pair.b.calc._drop()
    pair.until(lambda: not pair.b.relay.calc_up)
    pair.b.calc.connect()
    pair.until(lambda: "Tu es là ?" in pair.b.calc.chat)
    assert not pair.bridge.mailbox


def test_pong_invitation_when_the_other_calculator_plays(pair):
    """A lance Pong, B est dans Discussion : B reçoit « … vous invite à
    Pong », une seule fois par minute."""
    from pisim.presence import N_PONG_INVITE
    _link_with_code(pair)
    state = bytes([STATE]) + bytes(STATE_SIZE - 1)
    invites = lambda: [n for n in pair.b.calc.session.notices if n[0] == N_PONG_INVITE]

    def sent():
        pair.a.calc.session.queue_fast(PORT_GAME, state)
        return bool(invites())
    pair.until(sent)
    assert invites()[0][1] == "NUM-AAAA vous invite à Pong"
    for _ in range(20):
        pair.a.calc.session.queue_fast(PORT_GAME, state)
    assert len(invites()) == 1


def test_burst_of_messages_arrives_in_order_without_loss_or_duplicate(pair):
    """Point 4b : plus de messages que la file du canal 2 (4) d'un coup :
    tous arrivent, dans l'ordre, une seule fois, dans les deux sens."""
    _link_with_code(pair)
    sent_a = [f"a{i}" for i in range(12)]
    sent_b = [f"b{i}" for i in range(12)]
    pending_a, pending_b = list(sent_a), list(sent_b)

    def push():
        while pending_a and pair.a.calc.session.send_chat(pending_a[0]):
            pending_a.pop(0)
        while pending_b and pair.b.calc.session.send_chat(pending_b[0]):
            pending_b.pop(0)
        return not pending_a and not pending_b
    pair.until(push)
    got_b = lambda: [t for t in pair.b.calc.chat if t.startswith("a")]
    got_a = lambda: [t for t in pair.a.calc.chat if t.startswith("b")]
    pair.until(lambda: len(got_b()) >= 12 and len(got_a()) >= 12)
    for _ in range(50):
        pair.pump()
    assert got_b() == sent_a and got_a() == sent_b


def test_message_waits_when_the_other_side_is_not_in_discussion(pair):
    """A a quitté Discussion (Pong ouvert) : le message de B attend dans le
    pont, A reçoit une notification, puis le message à la réouverture."""
    from pisim.presence import N_MESSAGE
    _link_with_code(pair)
    hello = pair.a.calc.session.local_hello
    hello.name = "NUM Pong"
    pair.a.calc._drop()
    pair.until(lambda: not pair.a.relay.calc_up)
    pair.a.calc.connect()
    pair.until(lambda: pair.bridge.remote.session.remote_hello is not None
               and pair.bridge.remote.session.remote_hello.name == "NUM Pong")
    assert pair.b.calc.session.send_chat("Partie ?")
    pair.until(lambda: any(n[0] == N_MESSAGE and "Partie ?" in n[1] for n in pair.a.calc.session.notices))
    assert "Partie ?" not in pair.a.calc.chat and not any("[module]" in t for t in pair.b.calc.chat)
    hello.name = "NUM"
    pair.a.calc._drop()
    pair.until(lambda: not pair.a.relay.calc_up)
    pair.a.calc.connect()
    pair.until(lambda: "Partie ?" in pair.a.calc.chat)
    assert pair.a.calc.chat.count("Partie ?") == 1


def test_host_calculator_in_labo_is_notified_by_its_own_pi(pair):
    """Lot 2 : A (hôte) est dans le Labo (« NUM Labo », pas relayé) : le pont
    de B ne peut pas joindre la calculatrice A ; il envoie REC_NOTICE et le
    relais de A la notifie lui-même. Le message arrive à la réouverture de
    Discussion, une seule fois."""
    from pisim.presence import N_MESSAGE
    _link_with_code(pair)
    hello = pair.a.calc.session.local_hello
    hello.name = "NUM Labo"
    pair.a.calc._drop()
    pair.until(lambda: not pair.a.relay.calc_up)
    pair.a.calc.connect()
    pair.until(lambda: pair.a.relay.calc_up and not pair.bridge.remote.ready)
    assert pair.b.calc.session.send_chat("Tu es là ?")
    pair.until(lambda: any(n[0] == N_MESSAGE and "Tu es là ?" in n[1] for n in pair.a.calc.session.notices))
    hello.name = "NUM"
    pair.a.calc._drop()
    pair.until(lambda: not pair.a.relay.calc_up)
    pair.a.calc.connect()
    pair.until(lambda: "Tu es là ?" in pair.a.calc.chat)
    assert pair.a.calc.chat.count("Tu es là ?") == 1


def test_crossed_bridges_settle_on_a_single_one(pair):
    """Diagnostic du 16/12 (output/diag-20261216, A/journal-num-link-avant-essais.txt:136) :
    les deux modules sont « relie » et rouvrent chacun un pont vers l'autre au
    démarrage. Chaque connexion entrante remplaçait le pont local : quatre
    liaisons, et aucune calculatrice tenue par le pont qui la sert. Un seul
    pont doit rester (celui du module à l'identifiant le plus petit), et la
    Discussion passer dans les deux sens."""
    _link_with_code(pair)
    pair.bridge.close()
    pair.b.relay.services.remove(pair.bridge)
    pair.until(lambda: pair.a.session.connected and pair.b.session.connected)
    bridge_b = Bridge(pair.b.relay, pair.b.store, target=("127.0.0.1", pair.a.server.port),
                      want_id=pair.a.store.ident, log=pair.log.append, retry_s=0.2, target_name="NUM-AAAA")
    bridge_a = Bridge(pair.a.relay, pair.a.store, target=("127.0.0.1", pair.b.server.port),
                      want_id=pair.b.store.ident, log=pair.log.append, retry_s=0.2, target_name="NUM-BBBB")
    pair.b.relay.services.append(bridge_b)
    pair.a.relay.services.append(bridge_a)
    try:
        keeper, other = (bridge_a, bridge_b) if pair.a.store.ident < pair.b.store.ident else (bridge_b, bridge_a)
        pair.until(lambda: other.stood_down and keeper.local.ready and keeper.remote.ready)
        assert not keeper.stood_down
        assert pair.a.calc.session.send_chat("de A")
        pair.until(lambda: "de A" in pair.b.calc.chat)
        assert pair.b.calc.session.send_chat("de B")
        pair.until(lambda: "de B" in pair.a.calc.chat)
        # Stable : plus aucun remplacement pendant 2 s
        mark = len(pair.log)
        end = time.monotonic() + 2.0
        while time.monotonic() < end:
            pair.pump()
            time.sleep(0.005)
        assert not [m for m in pair.log[mark:] if "remplacé" in str(m) or "croisé" in str(m)]
        assert keeper.connected and keeper.local.ready and keeper.remote.ready
    finally:
        bridge_a.close()
        bridge_b.close()


# --- Réception en arrière-plan (point 8, capacités 8 et 9) ---

def _enter_labo(module, inbox=True):
    """La calculatrice quitte Discussion pour le Labo (avec la boîte de
    réception, ou sans : firmware d'avant)."""
    from pisim.session import CAP_INBOX_CHAT, CAP_INBOX_FILES
    hello = module.calc.session.local_hello
    hello.name = "NUM Labo"
    if inbox:
        hello.capabilities |= CAP_INBOX_CHAT | CAP_INBOX_FILES
    module.calc._drop()


def _back_to_discussion(pair, module):
    from pisim.session import CAP_INBOX_CHAT, CAP_INBOX_FILES
    hello = module.calc.session.local_hello
    hello.name = "NUM"
    hello.capabilities &= ~(CAP_INBOX_CHAT | CAP_INBOX_FILES)
    module.calc._drop()
    pair.until(lambda: not module.relay.calc_up)
    module.calc.connect()


def test_guest_calculator_in_labo_receives_messages_and_files(pair):
    """B (pont) est dans le Labo : le message et le script de A lui sont
    remis tout de suite par son propre Pi, avec la notification ; rien
    n'est remis une seconde fois à l'ouverture de Discussion."""
    from pisim.presence import N_MESSAGE
    _link_with_code(pair)
    _enter_labo(pair.b)
    pair.until(lambda: not pair.b.relay.calc_up)
    pair.b.calc.connect()
    pair.until(lambda: pair.b.relay.calc_up and not pair.bridge.local.ready and pair.b.session.connected)
    assert pair.a.calc.session.send_chat("Coucou B")
    pair.until(lambda: "Coucou B" in pair.b.calc.chat)
    pair.until(lambda: any(n[0] == N_MESSAGE and "Coucou B" in n[1] for n in pair.b.calc.session.notices))
    script = b"print('au Labo')\n" * 50
    pair.a.calc.files.files["labo.py"] = script
    assert pair.a.calc.session.send_chat("/envoyer labo.py")
    pair.until(lambda: pair.b.calc.files.files.get("labo.py") == script)
    assert not pair.bridge.mailbox and not pair.bridge.pending_files
    _back_to_discussion(pair, pair.b)
    pair.until(lambda: pair.bridge.local.ready)
    assert pair.a.calc.session.send_chat("suite")
    pair.until(lambda: "suite" in pair.b.calc.chat)
    assert pair.b.calc.chat.count("Coucou B") == 1


def test_host_calculator_in_labo_receives_through_its_pi(pair):
    """A (hôte, sans pont) est dans le Labo : le pont de B passe le message
    et le script au Pi A (REC_INBOX), qui les remet à sa calculatrice et
    accuse réception ; rien n'est remis deux fois."""
    _link_with_code(pair)
    _enter_labo(pair.a)
    pair.until(lambda: not pair.a.relay.calc_up)
    pair.a.calc.connect()
    pair.until(lambda: pair.a.relay.calc_up and not pair.bridge.remote.ready and pair.a.session.connected)
    assert pair.b.calc.session.send_chat("Tu es au Labo ?")
    pair.until(lambda: "Tu es au Labo ?" in pair.a.calc.chat)
    pair.until(lambda: not pair.bridge.outbox[id(pair.bridge.remote)])
    script = b"x = 1\n" * 200
    pair.b.calc.files.files["vers_a.py"] = script
    assert pair.b.calc.session.send_chat("/envoyer vers_a.py")
    pair.until(lambda: pair.a.calc.files.files.get("vers_a.py") == script)
    pair.until(lambda: not pair.bridge.pending_files)
    _back_to_discussion(pair, pair.a)
    pair.until(lambda: pair.bridge.remote.ready)
    assert pair.b.calc.session.send_chat("re")
    pair.until(lambda: "re" in pair.a.calc.chat)
    assert pair.a.calc.chat.count("Tu es au Labo ?") == 1


def test_old_firmware_or_old_pi_keeps_messages_for_discussion(pair, monkeypatch):
    """Compatibilité : un Labo sans la boîte (firmware d'avant) ne reçoit
    rien en arrière-plan ; un Pi hôte d'avant ignore REC_INBOX (le pont
    abandonne après 3 essais sans réponse). Le message attend Discussion,
    comme avant, et arrive une fois."""
    _link_with_code(pair)
    _enter_labo(pair.b, inbox=False)
    pair.until(lambda: not pair.b.relay.calc_up)
    pair.b.calc.connect()
    pair.until(lambda: pair.b.relay.calc_up and pair.b.session.connected)
    assert pair.a.calc.session.send_chat("attends")
    end = time.monotonic() + 0.5
    while time.monotonic() < end:
        pair.pump()
    assert "attends" not in pair.b.calc.chat and pair.bridge.mailbox
    _back_to_discussion(pair, pair.b)
    pair.until(lambda: "attends" in pair.b.calc.chat)
    assert pair.b.calc.chat.count("attends") == 1
    # Pi hôte d'avant : REC_INBOX ignoré
    monkeypatch.setattr(wireless, "INBOX_RETRY_S", 0.1)
    monkeypatch.setattr(wireless.RelayLink, "_inbox_record", lambda self, peer, data: None)
    _enter_labo(pair.a)
    pair.until(lambda: not pair.a.relay.calc_up)
    pair.a.calc.connect()
    pair.until(lambda: pair.a.relay.calc_up and not pair.bridge.remote.ready)
    assert pair.b.calc.session.send_chat("pour plus tard")
    pair.until(lambda: pair.bridge.inbox_mute)
    assert "pour plus tard" not in pair.a.calc.chat
    _back_to_discussion(pair, pair.a)
    pair.until(lambda: "pour plus tard" in pair.a.calc.chat)
    assert pair.a.calc.chat.count("pour plus tard") == 1

"""Service Sans-fil (port 6) : Wi-Fi simulé, modules voisins, pont,
Bluetooth (docs/protocole.md §8.8)."""

import time

import pytest

from pisim import secure, wifi_service as ws
from pisim.wireless import Found


class FakeSession:
    def __init__(self):
        self.connected = True
        self.sent = []
        self.port_handlers = {}

    def send_normal(self, port, data):
        assert port == ws.PORT_WIRELESS and len(data) <= 255
        self.sent.append(bytes(data))
        return True

    def close(self):
        self.connected = False


class FakeRelay:
    peer = None
    lent_to = None


class FakeBridge:
    def __init__(self, relay, store, target=None, want_id=None, pair_code=None, transport="wifi", log=None,
                 ble_name=None, target_name=None):
        self.ble_name = ble_name
        self.target_name = target_name
        self.args = (target, want_id, pair_code, transport)
        self.connected = False
        self.error = None
        self.peer_name = "NUM-0F0F"
        self.closed = False
        self.pair_code = pair_code

    def poll(self):
        pass

    def close(self):
        self.closed = True


class FakeSwitch:
    active = False

    def start(self):
        self.active = True

    def stop(self):
        self.active = False


def _service(tmp_path, **kw):
    session = FakeSession()
    store = secure.PairStore(str(tmp_path / "pi.json"), "NUM-C3D4")
    wifi = ws.SimulatedWifi("NUM-C3D4")
    wifi.delay = 0
    service = ws.WirelessService(session, FakeRelay(), store, wifi=wifi, log=lambda m: None, **kw)
    return session, service, store


def _ask(session, service, payload, until, timeout=5):
    session.port_handlers[ws.PORT_WIRELESS](ws.PORT_WIRELESS, payload)
    end = time.monotonic() + timeout
    while True:
        service.poll()
        if any(until(m) for m in session.sent):
            return list(session.sent)
        assert time.monotonic() < end, session.sent
        time.sleep(0.005)


def test_status_scan_connect_create(tmp_path):
    session, service, _ = _service(tmp_path)
    out = _ask(session, service, bytes([ws.REQ_STATUS]), lambda m: m[0] == ws.REP_STATUS)
    status = out[-1]
    assert status[1] == ws.MODE_CLIENT and status[2] == 72 and status[4] & ws.STATUS_FLAG_WIFI_CONTROL
    assert ws.split_strings(status[5:], 4) == ["NUM-C3D4", "Box-maison", "192.168.1.42", ""]

    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_SCAN]), lambda m: m[0] == ws.REP_END)
    entries = [m for m in out if m[0] == ws.REP_ENTRY]
    assert len(entries) == out[-1][2] == 4
    cafe = next(m for m in entries if b"Caf" in m)
    assert cafe[1] == ws.LIST_NETWORKS and not cafe[3] & ws.ENTRY_SECURED
    assert "Café".encode() not in cafe and ws.display("Café").encode() in cafe     # NFKD pour les polices
    # La calculatrice renvoie le nom affiché : pi-sim retrouve le vrai
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_CONNECT]) + ws.display("Café du coin").encode() + b"\0\0",
               lambda m: m[0] == ws.REP_STATUS)
    assert "Café du coin".encode() in out[-1] or ws.display("Café du coin").encode() in out[-1]
    assert service.wifi.network == "Café du coin"
    box = next(m for m in entries if b"Box-maison" in m)
    assert box[3] & ws.ENTRY_ACTIVE and box[3] & ws.ENTRY_KNOWN and box[3] & ws.ENTRY_SECURED

    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_CONNECT]) + "Voisin 5G".encode() + b"\0faux1234\0",
               lambda m: m[0] == ws.REP_RESULT and m[2] == ws.RESULT_ERROR)
    assert ws.display("Mot de passe refusé").encode() in out[-1]
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_CONNECT]) + "Voisin 5G".encode() + b"\0bonmotdepasse\0",
               lambda m: m[0] == ws.REP_STATUS)
    assert any(m[0] == ws.REP_RESULT and m[2] == ws.RESULT_OK for m in out)
    assert b"Voisin 5G" in out[-1]

    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_CREATE]), lambda m: m[0] == ws.REP_STATUS)
    created = next(m for m in out if m[0] == ws.REP_CREATED)
    name, password, address = ws.split_strings(created[1:], 3)
    assert name == "NUM-C3D4" and len(password) == 12 and address == "10.42.0.1"
    assert out[-1][1] == ws.MODE_AP

    # Mot de passe choisi : appliqué au réseau allumé, puis gardé par CRÉER
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_AP_PASSWORD]) + b"court\0",
               lambda m: m[0] == ws.REP_RESULT)
    assert out[-1][2] == ws.RESULT_ERROR
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_AP_PASSWORD]) + b"choisi-sur-la-calc\0",
               lambda m: m[0] == ws.REP_STATUS)
    created = next(m for m in out if m[0] == ws.REP_CREATED)
    assert ws.split_strings(created[1:], 3)[1] == "choisi-sur-la-calc"

    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_STOP]), lambda m: m[0] == ws.REP_STATUS)
    assert out[-1][1] == ws.MODE_CLIENT
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_CREATE]), lambda m: m[0] == ws.REP_STATUS)
    created = next(m for m in out if m[0] == ws.REP_CREATED)
    assert ws.split_strings(created[1:], 3)[1] == "choisi-sur-la-calc"     # « Créer » ne tire rien
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_STOP]), lambda m: m[0] == ws.REP_STATUS)

    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_KNOWN]), lambda m: m[0] == ws.REP_END)
    assert [ws.split_strings(m[4:], 1)[0] for m in out if m[0] == ws.REP_ENTRY] == ["Box-maison", ws.display("Café du coin"), "Voisin 5G"]
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_FORGET]) + b"Voisin 5G\0", lambda m: m[0] == ws.REP_RESULT)
    assert out[-1][2] == ws.RESULT_OK


def test_without_wifi_control_every_request_answers(tmp_path):
    session, service, _ = _service(tmp_path)
    service.wifi = None
    out = _ask(session, service, bytes([ws.REQ_STATUS]), lambda m: m[0] == ws.REP_STATUS)
    assert out[-1][1] == ws.MODE_UNAVAILABLE
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_SCAN]), lambda m: m[0] == ws.REP_END)
    assert out[-1][3] == 1 and b"num-wifi" in out[-1]
    session.sent.clear()
    out = _ask(session, service, bytes([0x7F]), lambda m: m[0] == ws.REP_RESULT)
    assert out[-1][2] == ws.RESULT_ERROR


def test_modules_link_with_code_and_unlink(tmp_path):
    found = Found("NUM-0F0F", "10.42.0.1", 5560, b"\x0f" * 8)
    session, service, store = _service(
        tmp_path, discover=lambda timeout: [found, Found("NUM-C3D4", "x", 1, None)], make_bridge=FakeBridge)
    service.modules = {}
    store.data["moi"]["id"] = "aa" * 8
    out = _ask(session, service, bytes([ws.REQ_MODULES]), lambda m: m[0] == ws.REP_END)
    entries = [m for m in out if m[0] == ws.REP_ENTRY]
    # NUM-C3D4 est ce module lui-même (même nom) : jamais listé
    assert [ws.split_strings(m[4:], 1)[0] for m in entries] == ["NUM-0F0F"]
    assert not entries[0][3] & ws.ENTRY_KNOWN

    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_LINK, 0]) + b"NUM-0F0F\0", lambda m: m[0] == ws.REP_RESULT)
    bridge = service.bridge
    assert bridge.args[0] == ("10.42.0.1", 5560) and bridge.args[1] == found.ident and bridge.pair_code
    # L'autre Pi affiche le code : le pont le demande à la calculatrice, qui le tape
    box = {}
    import threading
    thread = threading.Thread(target=lambda: box.setdefault("code", bridge.pair_code()))
    thread.start()
    end = time.monotonic() + 5
    while not any(m[0] == ws.REP_RESULT and m[2] == ws.RESULT_CODE for m in session.sent):
        service.poll()
        assert time.monotonic() < end
        time.sleep(0.005)
    service.handle(ws.PORT_WIRELESS, bytes([ws.REQ_CODE]) + b"0427")
    thread.join(5)
    assert box["code"] == 427
    bridge.connected = True
    session.sent.clear()
    service.poll()
    assert any(m[0] == ws.REP_RESULT and m[1] == ws.REQ_LINK and m[2] == ws.RESULT_OK for m in session.sent)
    out = _ask(session, service, bytes([ws.REQ_STATUS]), lambda m: m[0] == ws.REP_STATUS)
    assert out[-1][4] & ws.STATUS_FLAG_LINKED and b"NUM-0F0F" in out[-1]

    session.sent.clear()
    _ask(session, service, bytes([ws.REQ_UNLINK]), lambda m: m[0] == ws.REP_STATUS)
    assert bridge.closed and service.bridge is None


def test_bluetooth_switch(tmp_path):
    switch = FakeSwitch()
    session, service, _ = _service(tmp_path, bluetooth=switch)
    out = _ask(session, service, bytes([ws.REQ_BLUETOOTH, 1]), lambda m: m[0] == ws.REP_STATUS)
    assert switch.active and out[-1][4] & ws.STATUS_FLAG_BLUETOOTH
    session.sent.clear()
    _ask(session, service, bytes([ws.REQ_BLUETOOTH, 0]), lambda m: m[0] == ws.REP_STATUS)
    assert not switch.active


def test_messages_fit_the_normal_channel():
    long = "é" * 200
    assert len(ws.encode_status(1, long, long, long, long, 50, 3, 15)) <= 255
    assert len(ws.encode_entry(0, long, 50, 7)) <= 255
    assert len(ws.encode_result(3, 0, long)) <= 255
    assert len(ws.encode_end(0, 3, long)) <= 255
    assert len(ws.encode_created(long, "x" * 63, long)) <= 255
    # Pas de caractère coupé en deux
    ws.encode_entry(0, long)[4:].rstrip(b"\0").decode("utf-8")


def test_bluetooth_modules_are_listed_and_linked_over_ble(tmp_path):
    switch = FakeSwitch()
    switch.active = True
    session, service, store = _service(tmp_path, discover=lambda timeout: [], make_bridge=FakeBridge,
                                       bluetooth=switch, ble_scan=lambda timeout: ["NUM-0BEE", "NUM-C3D4"])
    out = _ask(session, service, bytes([ws.REQ_MODULES]), lambda m: m[0] == ws.REP_END)
    entries = [m for m in out if m[0] == ws.REP_ENTRY]
    assert len(entries) == 2 and entries[0][3] & ws.ENTRY_BLUETOOTH and b"NUM-0BEE" in entries[0]
    # Le réseau NUM-0F0F visible (simulé) : un module de plus, à rejoindre
    assert entries[1][3] & ws.ENTRY_NETWORK and b"NUM-0F0F" in entries[1] and entries[1][2] == 55
    session.sent.clear()
    _ask(session, service, bytes([ws.REQ_LINK, 1]) + b"NUM-0BEE\0", lambda m: m[0] == ws.REP_RESULT)
    bridge = service.bridge
    assert bridge.args[3] == "ble" and bridge.ble_name == "NUM-0BEE" and bridge.args[0] is None
    assert bridge.pair_code is not None          # jamais appairé : code demandé


def test_known_network_joined_without_password_asked_only_when_needed(tmp_path):
    session, service, _ = _service(tmp_path)
    service.wifi.mode = "aucun"
    # Réseau mémorisé : CONNECTER sans mot de passe suffit
    out = _ask(session, service, bytes([ws.REQ_CONNECT]) + b"Box-maison\0\0", lambda m: m[0] == ws.REP_STATUS)
    assert any(m[0] == ws.REP_RESULT and m[2] == ws.RESULT_OK for m in out)
    # Réseau protégé inconnu : RESULT_PASSWORD (la calculatrice ouvre la saisie)
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_CONNECT]) + b"Voisin 5G\0\0",
               lambda m: m[0] == ws.REP_RESULT and m[2] not in (ws.RESULT_PENDING,))
    assert out[-1][2] == ws.RESULT_PASSWORD and b"mot de passe" in out[-1]
    # Mot de passe changé depuis : redemandé
    service.wifi.changed.add("Box-maison")
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_CONNECT]) + b"Box-maison\0\0",
               lambda m: m[0] == ws.REP_RESULT and m[2] not in (ws.RESULT_PENDING,))
    assert out[-1][2] == ws.RESULT_PASSWORD and "ne marche plus".encode() in out[-1]


def test_system_wifi_maps_password_needed(monkeypatch):
    import json
    import subprocess as sp

    def fake_run(argv, input=None, capture_output=True, text=True, timeout=60):
        return sp.CompletedProcess(argv, 1, json.dumps({"erreur": "« X » : mot de passe demandé",
                                                        "mot_de_passe_requis": True}), "")
    monkeypatch.setattr(ws.subprocess, "run", fake_run)
    with pytest.raises(ws.WifiError) as caught:
        ws.SystemWifi("/bin/true").connect("X", "")
    assert caught.value.need_password


def _wait(service, condition, timeout=3):
    end = time.monotonic() + timeout
    while not condition():
        service.poll()
        assert time.monotonic() < end
        time.sleep(0.005)


def test_power_off_only_from_the_usb_calculator(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "POWER_DELAY_S", 0.0)
    # Pas de mode d'arrêt (Mac, Pi virtuel en TCP) : refusé, et pas proposé
    session, service, _ = _service(tmp_path)
    out = _ask(session, service, bytes([ws.REQ_STATUS]), lambda m: m[0] == ws.REP_STATUS)
    assert not out[-1][4] & ws.STATUS_FLAG_POWER
    out = _ask(session, service, bytes([ws.REQ_POWEROFF]), lambda m: m[0] == ws.REP_RESULT)
    assert out[-1][2] == ws.RESULT_ERROR and service.wifi.powered == []
    # Calculatrice en USB : accepté, réponse d'abord, arrêt ensuite
    session, service, _ = _service(tmp_path / "usb", power="systeme")
    out = _ask(session, service, bytes([ws.REQ_STATUS]), lambda m: m[0] == ws.REP_STATUS)
    assert out[-1][4] & ws.STATUS_FLAG_POWER
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_POWEROFF]), lambda m: m[0] == ws.REP_RESULT)
    assert out[-1][1:3] == bytes([ws.REQ_POWEROFF, ws.RESULT_OK])
    assert ws.display("le Pi s'éteint").encode() in out[-1]
    _wait(service, lambda: service.wifi.powered == ["eteindre"])
    # Un pair sans fil tient la session : refusé
    session, service, _ = _service(tmp_path / "pair", power="systeme")
    service.relay.lent_to = "MacBook"
    out = _ask(session, service, bytes([ws.REQ_REBOOT]), lambda m: m[0] == ws.REP_RESULT)
    assert out[-1][2] == ws.RESULT_ERROR and b"USB" in out[-1] and service.wifi.powered == []


def test_simulated_power_off_closes_the_session(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "POWER_DELAY_S", 0.0)
    session, service, _ = _service(tmp_path, power="simule")
    out = _ask(session, service, bytes([ws.REQ_POWEROFF]), lambda m: m[0] == ws.REP_RESULT)
    assert out[-1][2] == ws.RESULT_OK
    _wait(service, lambda: not session.connected)
    assert service.halted == "eteindre" and not service.power_allowed()


def test_restart_wifi_and_stuck_flags(tmp_path):
    session, service, _ = _service(tmp_path)
    service.wifi.stuck = True
    out = _ask(session, service, bytes([ws.REQ_STATUS]), lambda m: m[0] == ws.REP_STATUS)
    assert out[-1][4] & ws.STATUS_FLAG_WIFI_STUCK and out[-1][1] == ws.MODE_NONE
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_CONNECT]) + b"Box-maison\0\0",
               lambda m: m[0] == ws.REP_RESULT and m[2] == ws.RESULT_ERROR)
    assert b"indisponible" in out[-1] and b"Hint" not in out[-1]
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_RESTART_WIFI]), lambda m: m[0] == ws.REP_STATUS)
    assert any(m[0] == ws.REP_RESULT and m[2] == ws.RESULT_PENDING for m in out)
    assert any(m[0] == ws.REP_RESULT and m[2] == ws.RESULT_OK and ws.display("revenu").encode() in m for m in out)
    assert out[-1][1] == ws.MODE_CLIENT and not out[-1][4] & ws.STATUS_FLAG_WIFI_STUCK


def test_system_wifi_keeps_nmcli_text_out_of_the_screen(monkeypatch):
    import json
    import subprocess as sp
    answer = {"erreur": "Wi-Fi du Pi indisponible : essayez « Redémarrer le Wi-Fi du Pi »",
              "cause": "indisponible", "detail": "nmcli connection up : Error: … Hint: use journalctl -xe"}
    monkeypatch.setattr(ws.subprocess, "run", lambda argv, **kw: sp.CompletedProcess(argv, 1, json.dumps(answer), ""))
    with pytest.raises(ws.WifiError) as caught:
        ws.SystemWifi("/bin/true").connect("Livebox", "")
    assert caught.value.cause == "indisponible" and "Hint" not in str(caught.value) and "Hint" in caught.value.detail
    monkeypatch.setattr(ws.subprocess, "run", lambda argv, **kw: sp.CompletedProcess(argv, 1, "Traceback …", "x"))
    with pytest.raises(ws.WifiError) as caught:
        ws.SystemWifi("/bin/true").scan()
    assert "Traceback" not in str(caught.value) and "indisponible" in str(caught.value)


def test_same_network_password_and_no_scan_while_hosting(tmp_path):
    """Points 11 et 14 : « Créer un réseau » rallume le même réseau, même mot
    de passe ; un nouveau seulement sur demande (CRÉER 1). Pendant que le Pi
    héberge, la recherche répond « héberge » (pas de nouvel essai)."""
    session, service, _ = _service(tmp_path)

    def create(payload):
        session.sent.clear()
        out = _ask(session, service, payload, lambda m: m[0] == ws.REP_STATUS)
        return ws.split_strings(next(m for m in out if m[0] == ws.REP_CREATED)[1:], 3)[1]
    first = create(bytes([ws.REQ_CREATE]))
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_SCAN]), lambda m: m[0] == ws.REP_END)
    end = out[-1]
    assert end[2] == 0 and end[3] & ws.END_HOSTING and end[3] & ws.END_ERROR
    assert ws.display("partage son réseau").encode() in end
    _ask(session, service, bytes([ws.REQ_STOP]), lambda m: m[0] == ws.REP_STATUS)
    assert create(bytes([ws.REQ_CREATE])) == first
    changed = create(bytes([ws.REQ_CREATE, 1]))
    assert changed != first
    assert create(bytes([ws.REQ_CREATE])) == changed


def test_module_network_joined_then_linked_in_one_click(tmp_path):
    """Point 13 : seul le réseau NUM-0F0F du module est visible. RELIER le
    rejoint (mot de passe demandé la première fois, celui affiché sur
    l'autre calculatrice), le trouve en mDNS et relie."""
    found = Found("NUM-0F0F", "10.42.0.1", 5560, b"\x0f" * 8)
    seen = []
    session, service, store = _service(tmp_path, discover=lambda timeout: seen, make_bridge=FakeBridge)
    _ask(session, service, bytes([ws.REQ_MODULES]), lambda m: m[0] == ws.REP_END)
    assert "NUM-0F0F" in service.module_networks
    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_LINK, 0]) + b"NUM-0F0F\0",
               lambda m: m[0] == ws.REP_RESULT and m[2] == ws.RESULT_PASSWORD)
    assert out[-1][1] == ws.REQ_LINK and service.bridge is None
    # La calculatrice envoie le mot de passe (CONNECTER), puis RELIER de nouveau
    session.sent.clear()
    _ask(session, service, bytes([ws.REQ_CONNECT]) + b"NUM-0F0F\0motdepasse12\0", lambda m: m[0] == ws.REP_STATUS)
    seen.append(found)
    session.sent.clear()
    _ask(session, service, bytes([ws.REQ_LINK, 0]) + b"NUM-0F0F\0",
         lambda m: m[0] == ws.REP_RESULT and m[2] == ws.RESULT_PENDING and b"connexion" in m and b"seau" not in m)
    end = time.monotonic() + 3
    while service.bridge is None and time.monotonic() < end:
        service.poll()
        time.sleep(0.005)
    bridge = service.bridge
    assert bridge.args[0] == ("10.42.0.1", 5560) and bridge.args[3] == "wifi" and bridge.pair_code


def test_paired_module_auto_transport_remembered_and_resumed(tmp_path):
    """Point 10 : un module déjà appairé se relie sans code, en « auto »
    (Wi-Fi, sinon Bluetooth) ; relié à l'arrêt = relié au démarrage ;
    délié exprès = plus de reconnexion."""
    found = Found("NUM-0F0F", "192.168.1.9", 5560, b"\x0f" * 8)
    session, service, store = _service(tmp_path, discover=lambda timeout: [found], make_bridge=FakeBridge)
    store.remember(found.ident, "NUM-0F0F", b"k" * 32)
    _ask(session, service, bytes([ws.REQ_MODULES]), lambda m: m[0] == ws.REP_END)
    session.sent.clear()
    _ask(session, service, bytes([ws.REQ_LINK, 0]) + b"NUM-0F0F\0", lambda m: m[0] == ws.REP_RESULT)
    bridge = service.bridge
    assert bridge.args[3] == "auto" and bridge.pair_code is None and bridge.ble_name == "NUM-0F0F"
    bridge.connected = True
    service.poll()
    assert dict((n, e) for _, n, e in store.pairs())["NUM-0F0F"]["relie"] is True
    assert service.wifi.busy_calls == 1          # num-wifi occupe : pas de point d'accès de secours
    # Redémarrage de pi-sim : nouveau service, même mémoire
    session2, service2, _ = _service(tmp_path, make_bridge=FakeBridge)
    service2.store = store
    assert service2.resume_link() and service2.bridge.args[3] == "auto" and service2.bridge.args[1] == found.ident
    service2.bridge.connected = True
    session2.sent.clear()
    service2.poll()
    assert not any(m[0] == ws.REP_RESULT for m in session2.sent)     # reprise silencieuse
    _ask(session2, service2, bytes([ws.REQ_UNLINK]), lambda m: m[0] == ws.REP_STATUS)
    assert not dict((n, e) for _, n, e in store.pairs())["NUM-0F0F"]["relie"]
    session3, service3, _ = _service(tmp_path, make_bridge=FakeBridge)
    service3.store = store
    assert not service3.resume_link()


def test_never_links_to_itself(tmp_path):
    session, service, store = _service(tmp_path, discover=lambda timeout: [], make_bridge=FakeBridge)
    store.remember(store.ident, "NUM-C3D4", b"k" * 32)       # refusé : soi-même
    assert store.pairs() == []
    # Fiche ancienne qui pointe vers soi (même nom) : retirée au démarrage
    store.data["pairs"]["ab" * 8] = {"nom": "NUM-C3D4", "cle": "00" * 32, "relie": True}
    store._save()
    again = secure.PairStore(store.path, "NUM-C3D4")
    assert again.dropped_self == ["NUM-C3D4"] and again.pairs() == []
    service.store = again
    assert not service.resume_link()
    out = _ask(session, service, bytes([ws.REQ_LINK, 0]) + b"NUM-C3D4\0", lambda m: m[0] == ws.REP_RESULT)
    assert out[-1][2] == ws.RESULT_ERROR and service.bridge is None


def test_bridge_not_reported_before_the_exchange(tmp_path):
    session, service, store = _service(tmp_path, discover=lambda timeout: [], make_bridge=FakeBridge)
    service.relay.peer = type("Peer", (), {"name": "pont vers NUM-0F0F"})()
    service.bridge = FakeBridge(service.relay, store, target_name="NUM-0F0F")
    payload = service.status_payload()
    assert b"pont vers" not in payload                         # ni pair ni « connecté »
    service.bridge.connected = True
    assert b"NUM-0F0F" in service.status_payload()


class _IncomingPeer:
    """Connexion entrante d'un autre module (son pont tient notre calculatrice)."""
    transport = "Wi-Fi"
    closed = False

    def __init__(self, name, ident):
        self.name, self.ident = name, ident


def test_no_second_bridge_when_the_other_module_already_holds_the_link(tmp_path):
    """Diagnostic du 16/12 : le pont de l'autre module tient déjà la
    calculatrice ; « relier » (ou la reprise au démarrage) ouvrait un second
    pont croisé. Réponse : déjà relié, sans pont, et le module reste « relie »."""
    found = Found("NUM-0F0F", "192.168.1.9", 5560, b"\x0f" * 8)
    session, service, store = _service(tmp_path, discover=lambda timeout: [found], make_bridge=FakeBridge)
    store.remember(found.ident, "NUM-0F0F", b"k" * 32)
    store.note(found.ident, relie=True)
    service.relay.peer = _IncomingPeer("NUM-0F0F", found.ident)
    assert not service.resume_link() and service.bridge is None
    _ask(session, service, bytes([ws.REQ_MODULES]), lambda m: m[0] == ws.REP_END)
    out = _ask(session, service, bytes([ws.REQ_LINK, 0]) + b"NUM-0F0F\0", lambda m: m[0] == ws.REP_RESULT)
    assert out[-1][2] == ws.RESULT_OK and service.bridge is None
    assert dict((n, e) for _, n, e in store.pairs())["NUM-0F0F"]["relie"] is True


def test_bridge_that_stood_down_is_forgotten_silently(tmp_path):
    """Pont croisé : le pont de ce module s'est retiré (wireless.CROSSED_REASON) ;
    le service l'oublie sans erreur et le module reste « relie »."""
    found = Found("NUM-0F0F", "192.168.1.9", 5560, b"\x0f" * 8)
    session, service, store = _service(tmp_path, make_bridge=FakeBridge)
    store.remember(found.ident, "NUM-0F0F", b"k" * 32)
    store.note(found.ident, relie=True)
    assert service.resume_link()
    service.bridge.stood_down = True
    session.sent.clear()
    service.poll()
    assert service.bridge is None
    assert not any(m[0] == ws.REP_RESULT for m in session.sent)
    assert dict((n, e) for _, n, e in store.pairs())["NUM-0F0F"]["relie"] is True


def test_duplicate_module_pairs_tidied_at_start_and_link_noted_by_ident(tmp_path):
    """Diagnostic du 16/12 (output/diag-20261216/A/etat-initial.txt:137-151) :
    deux fiches « NUM-061C » sur A (ancienne identité du 14/12 en 10.42.0.1,
    identité actuelle), toutes deux « relie ». Au démarrage, la plus récente
    reste ; deux Mac du même nom ne sont pas touchés ; « relie » est noté
    sur l'identifiant relié, plus sur tous les pairs du nom."""
    session, service, store = _service(tmp_path, make_bridge=FakeBridge)
    old, new = bytes.fromhex("f5553cb55de97bab59fa1c8c649a12c9"), bytes.fromhex("f2f71148b4a6a7cb050b74e05d18739e")
    mac1, mac2 = b"\x01" * 16, b"\x02" * 16
    for ident, name in ((old, "NUM-061C"), (new, "NUM-061C"), (mac1, "mac"), (mac2, "mac")):
        store.remember(ident, name, b"k" * 32)
    store.data["pairs"][old.hex()].update(vu="2026-12-14 08:27", relie=True, adresse="10.42.0.1")
    store.data["pairs"][new.hex()].update(vu="2026-12-16 22:41", relie=True)
    store._save()
    assert service.resume_link()
    assert service.bridge.args[1] == new
    idents = {i for i, _, _ in store.pairs()}
    assert old not in idents and {new, mac1, mac2} <= idents
    # Relié : seul cet identifiant est « relie »
    store.remember(old, "NUM-061C", b"k" * 32)
    store.note(old, relie=False)
    service.bridge.connected = True
    service.bridge.peer_ident = new
    service.bridge.peer_name = "NUM-061C"
    service.poll()
    flags = {i: e.get("relie") for i, _, e in store.pairs()}
    assert flags[new] is True and not flags[old]

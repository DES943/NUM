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


class FakeRelay:
    peer = None


class FakeBridge:
    def __init__(self, relay, store, target=None, want_id=None, pair_code=None, transport="wifi", log=None,
                 ble_name=None):
        self.ble_name = ble_name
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
    assert b"mot de passe" in out[-1]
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

    session.sent.clear()
    out = _ask(session, service, bytes([ws.REQ_STOP]), lambda m: m[0] == ws.REP_STATUS)
    assert out[-1][1] == ws.MODE_CLIENT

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
    assert [ws.split_strings(m[4:], 1)[0] for m in entries] == ["NUM-0F0F", "NUM-C3D4"]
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
    assert len(entries) == 1 and entries[0][3] & ws.ENTRY_BLUETOOTH and b"NUM-0BEE" in entries[0]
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

"""Canal sûr du sans-fil : appairage par code, authentification,
enregistrements chiffrés (docs/sans-fil.md §4)."""

import socket
import threading

import pytest

from pisim import secure


def _stores(tmp_path):
    return (secure.PairStore(str(tmp_path / "mac.json"), "Mac"),
            secure.PairStore(str(tmp_path / "pi.json"), "NUM-1a2b"))


def _run(server_fn, client_fn):
    a, b = socket.socketpair()
    a.settimeout(5)
    b.settimeout(5)
    result = {}

    def server():
        try:
            result["server"] = server_fn(secure.SocketPipe(b))
        except Exception as error:
            result["server_error"] = error
            b.close()
    thread = threading.Thread(target=server)
    thread.start()
    try:
        result["client"] = client_fn(secure.SocketPipe(a))
    except Exception as error:
        result["client_error"] = error
        a.close()
    thread.join(10)
    return result


def _pair(mac, pi, guard, typed):
    shown = {}
    displayed = threading.Event()

    def show(code, name):
        shown["code"] = code
        displayed.set()

    def server(pipe):
        return secure.server_handshake(pipe, pi, guard, show_code=show)

    def client_code():
        # Comme une personne : on tape le code une fois affiché (avec des fils
        # qui basculent vite, le client pouvait le demander avant l'affichage)
        if not displayed.wait(5):
            return None
        return typed(shown["code"])

    def client(pipe):
        return secure.client_handshake(pipe, mac, pair_code=client_code)
    return _run(server, client), shown


def test_pairing_then_connection_and_records(tmp_path):
    mac, pi = _stores(tmp_path)
    guard = secure.PairingGuard()
    result, shown = _pair(mac, pi, guard, lambda code: code)
    assert "client_error" not in result and "server_error" not in result
    assert 0 <= shown["code"] <= 9999
    assert result["client"].paired_now and result["client"].peer_name == "NUM-1a2b"
    assert mac.key_for(pi.ident) == pi.key_for(mac.ident) is not None
    # Gardé sur le disque, en mode 600
    import os
    import stat
    assert stat.S_IMODE(os.stat(mac.path).st_mode) == 0o600
    again = secure.PairStore(mac.path, "autre nom")
    assert again.ident == mac.ident and again.key_for(pi.ident) == mac.key_for(pi.ident)

    # Connexion suivante, sans code ; enregistrements dans les deux sens
    def server(pipe):
        channel = secure.server_handshake(pipe, pi, guard, allow_pairing=False)
        kind, data = channel.receive()
        channel.send(secure.REC_DATA, data[::-1])
        return channel

    def client(pipe):
        channel = secure.client_handshake(pipe, mac, expect_id=pi.ident)
        channel.send(secure.REC_DATA, b"NM" + bytes(range(200)) * 50)
        return channel.receive()
    result = _run(server, client)
    assert "client_error" not in result and "server_error" not in result
    kind, data = result["client"]
    assert kind == secure.REC_DATA and data == (b"NM" + bytes(range(200)) * 50)[::-1]


def test_wrong_code_fails_and_locks_after_three(tmp_path):
    mac, pi = _stores(tmp_path)
    guard = secure.PairingGuard()
    for attempt in range(3):
        result, shown = _pair(mac, pi, guard, lambda code: (code + 1) % 10000)
        assert isinstance(result.get("client_error"), secure.WrongCode)
        assert isinstance(result.get("server_error"), secure.WrongCode)
        assert mac.key_for(pi.ident) is None and pi.key_for(mac.ident) is None
    assert guard.locked
    result, _ = _pair(mac, pi, guard, lambda code: code)
    assert "trop de codes faux" in str(result["client_error"])


def test_unknown_peer_and_wrong_pi_are_refused(tmp_path):
    mac, pi = _stores(tmp_path)
    guard = secure.PairingGuard()
    result = _run(lambda pipe: secure.server_handshake(pipe, pi, guard, allow_pairing=False),
                  lambda pipe: secure.client_handshake(pipe, mac))
    assert "pair inconnu" in str(result["client_error"])
    assert "pair inconnu" in str(result["server_error"])
    # Appairage refusé quand le Pi ne l'ouvre pas
    result = _run(lambda pipe: secure.server_handshake(pipe, pi, guard, allow_pairing=False),
                  lambda pipe: secure.client_handshake(pipe, mac, pair_code=lambda: 1234))
    assert "refusé" in str(result["client_error"])
    # Un autre Pi qui se fait passer pour le bon (même nom, autre clé)
    _pair(mac, pi, guard, lambda code: code)
    impostor = secure.PairStore(str(tmp_path / "faux.json"), "NUM-1a2b")
    impostor.data["moi"]["id"] = pi.data["moi"]["id"]          # même identifiant annoncé
    impostor.remember(mac.ident, "Mac", bytes(32))             # mais pas la bonne clé
    result = _run(lambda pipe: secure.server_handshake(pipe, impostor, guard),
                  lambda pipe: secure.client_handshake(pipe, mac))
    assert isinstance(result.get("client_error"), secure.SecureError)


def test_tampered_or_replayed_record_is_rejected():
    keys = (b"e" * 32, b"m" * 32)
    sender, receiver = secure.RecordCipher(*keys), secure.RecordCipher(*keys)
    first = sender.seal(secure.REC_DATA, b"bonjour")
    second = sender.seal(secure.REC_DATA, b"encore")
    assert receiver.open(first[:3], first[3:-16], first[-16:]) == (secure.REC_DATA, b"bonjour")
    with pytest.raises(secure.SecureError):           # rejoué
        receiver.open(first[:3], first[3:-16], first[-16:])
    other = secure.RecordCipher(*keys)
    other.seq = 1
    flipped = bytearray(second)
    flipped[4] ^= 1
    with pytest.raises(secure.SecureError):           # altéré
        other.open(bytes(flipped[:3]), bytes(flipped[3:-16]), bytes(flipped[-16:]))
    assert other.open(second[:3], second[3:-16], second[-16:]) == (secure.REC_DATA, b"encore")
    assert b"bonjour" not in first                     # chiffré


def test_forget(tmp_path):
    mac, pi = _stores(tmp_path)
    _pair(mac, pi, secure.PairingGuard(), lambda code: code)
    assert mac.forget("NUM-1a2b") == [pi.ident.hex()]
    assert mac.key_for(pi.ident) is None


def test_datagrams_are_authenticated_and_never_replayed():
    from pisim.secure import DatagramCipher, _datagrams
    send, _ = _datagrams(b"s" * 32, b"k" * 32, b"t" * 32, True)
    _, receive = _datagrams(b"s" * 32, b"k" * 32, b"t" * 32, False)
    a, b = send.seal(b"\x03premier"), send.seal(b"\x03second")
    assert b"premier" not in a                          # chiffré
    assert receive.open(b) == b"\x03second"
    assert receive.open(a) is None                      # plus ancien que le dernier accepté
    assert receive.open(b) is None                      # rejoué
    c = bytearray(send.seal(b"\x03trois"))
    c[25] ^= 1
    assert receive.open(bytes(c)) is None               # altéré
    other, _ = _datagrams(b"S" * 32, b"k" * 32, b"t" * 32, True)
    assert receive.open(other.seal(b"\x03x")) is None   # autre session
    assert DatagramCipher.session_of(b"court") is None
    # Les deux sens n'ont pas les mêmes clés
    back, _ = _datagrams(b"s" * 32, b"k" * 32, b"t" * 32, False)
    assert receive.open(back.seal(b"\x03retour")) is None


def test_generic_store_name_is_not_self(tmp_path):
    """Strates nomme son carnet « Strates » sur chaque Pi : le joueur d'en face
    porte le même nom et doit rester appairable (seul NUM-xxxx compare le nom)."""
    one = secure.PairStore(str(tmp_path / "one.json"), "Strates")
    other = secure.PairStore(str(tmp_path / "two.json"), "Strates")
    assert not one.is_self(other.ident, "Strates")
    one.remember(other.ident, "Strates", b"k" * 32)
    assert one.key_for(other.ident) == b"k" * 32
    assert one.drop_self() == []

"""Service fichiers (§8.2) : FileClient contre le faux service de la
calculatrice, à travers une liaison qui perd, double et retarde."""

import pytest
from fake_files import FakeFileServer
from lossy import LossyRig

from pisim import files as F
from pisim.files import FileClient, FileError, parse_list, script_name_ok
from pisim.session import PORT_CHAT


def make(capacity=65000, **lossy):
    rig = LossyRig(**lossy)
    server = FakeFileServer(rig.calc, capacity)
    rig.services.append(server)
    rig.open()
    client = FileClient(rig.pi, pump=rig.step, clock=rig.clock, sleep=lambda s: None)
    return rig, server, client


def script(size: int, seed: int = 0) -> bytes:
    return bytes(10 if i % 40 == 39 else 97 + (i * 7 + seed) % 26 for i in range(size))


def test_send_list_get_delete_over_lossy_link():
    rig, server, client = make()
    data = script(20000)
    progress = []
    client.send("essai.py", data, progress=lambda done, total: progress.append(done))
    assert server.files["essai.py"] == data
    assert progress[-1] == len(data)
    # Remplacement
    client.send("essai.py", script(300, 1))
    assert server.files["essai.py"] == script(300, 1)
    server.files["autre.txt"] = b"abc"
    assert sorted(client.list()) == [("autre.txt", 3), ("essai.py", 300)]
    assert client.list("py") == [("essai.py", 300)]
    assert client.get("essai.py") == script(300, 1)
    assert client.get("autre.txt") == b"abc"
    assert client.delete("essai.py") is True
    assert client.delete("essai.py") is False
    assert "essai.py" not in server.files


def test_get_large_file_and_missing_file():
    rig, server, client = make()
    server.files["gros.py"] = script(30000, 3)
    assert client.get("gros.py") == script(30000, 3)
    with pytest.raises(FileError) as error:
        client.get("absent.py")
    assert error.value.code == F.REFUSE_REFUSED


def test_no_space_is_refused():
    rig, server, client = make(capacity=5000)
    with pytest.raises(FileError) as error:
        client.send("gros.py", script(6000))
    assert error.value.code == F.REFUSE_NO_SPACE
    assert server.files == {} and server.partial is None
    client.send("petit.py", script(1000))      # ce qui tient passe


def test_bad_name_is_refused():
    rig, server, client = make()
    assert not script_name_ok("Maj.py") and not script_name_ok("a.txt")
    with pytest.raises(FileError) as error:
        client.send("Maj.py", b"x")
    assert error.value.code == F.REFUSE_REFUSED


def test_bad_crc_is_reported_and_nothing_is_kept(monkeypatch):
    rig, server, client = make()
    real = F.zlib.crc32
    monkeypatch.setattr(F.zlib, "crc32", lambda data: real(data) ^ 1)
    with pytest.raises(FileError) as error:
        client.send("abime.py", script(2000))
    assert error.value.code == F.RESULT_BAD_CRC
    assert "abime.py" not in server.files and server.partial is None


def test_cut_mid_transfer_drops_partial_file():
    rig, server, client = make()
    sent = []

    def progress(done, total):
        sent.append(done)
        if done > 3000:
            rig.cut = True              # câble arraché
    with pytest.raises(FileError):
        client.send("coupe.py", script(20000), progress=progress)
    rig.run(4.0)                         # la session se perd des deux côtés (3 s)
    assert not rig.calc.connected
    assert server.partial is None and "coupe.py" not in server.files


def test_chat_keeps_flowing_during_transfer():
    rig, server, client = make()
    delays = []
    pending = {}

    def chat():
        # Un message du chat toutes les 0,1 s, dans les deux sens
        tick = round(rig.clock.now * 1000)
        if tick % 100 == 0 and rig.pi.normal.pending == 0:
            assert rig.pi.send_chat(f"m{tick}")
            pending[f"m{tick}"] = rig.clock.now
        while (message := rig.calc.receive_normal()) is not None:
            port, text = message
            assert port == PORT_CHAT
            delays.append(rig.clock.now - pending.pop(text.decode()))
    rig.services.append(chat)
    client.send("long.py", script(40000))
    assert len(delays) >= 5
    assert max(delays) < 0.05            # le chat n'attend pas le fichier


def test_parse_list():
    message = bytes([F.LIST]) + (5).to_bytes(4, "little") + b"\x04a.py" + (0).to_bytes(4, "little") + b"\x05b.txt"
    assert parse_list(message) == [("a.py", 5), ("b.txt", 0)]


def test_bench_file_measure_shrinks_when_space_is_short():
    from pisim.bench import Bench

    rig, server, _ = make(capacity=20000)

    class Link:
        poll = staticmethod(lambda: None)
    bench = Bench(Link(), rig.pi, log=lambda m: None, clock=rig.clock, sleep=lambda s: None)
    bench.pump = rig.step
    result = bench.files(32768)
    assert result["size"] == 16384              # 32 Ko ne tient pas : moitié
    assert "numbench.py" not in server.files    # nettoyé


@pytest.mark.parametrize("sent, stored", [
    (b"x=1\r\ny=2\r\n", b"x=1\ny=2\n"),                     # Windows
    (b"x=1\ry=2\r", b"x=1\ny=2\n"),                         # CR seuls
    (b"\xef\xbb\xbfx=1\n", b"x=1\n"),                       # BOM
    (b"\xef\xbb\xbfa\r\nb\rc\n\r\r\nd", b"a\nb\nc\n\n\nd"),  # mélange
    (b"x=1\ny=2\n", b"x=1\ny=2\n"),                         # déjà en LF
    (b"\xef\xbbx", b"\xef\xbbx"),                           # pas un BOM
])
def test_line_endings_are_normalised(sent, stored):
    assert F.to_lf(sent) == stored
    rig, server, client = make()
    client.send("fins.py", sent)                 # CRC sur les octets envoyés
    assert server.files["fins.py"] == stored
    assert client.get("fins.py") == stored


def test_get_crlf_and_large_crlf_file(tmp_path):
    rig, server, client = make(loss=0.1)
    lines = [f"print({i})" for i in range(2000)]
    windows = "\r\n".join(lines).encode() + b"\r\n"
    client.send("grand.py", windows)
    unix = client.get("grand.py")
    assert unix == "\n".join(lines).encode() + b"\n"
    assert F.to_crlf(unix) == windows
    assert F.to_crlf(b"a\r\nb\n") == b"a\r\nb\r\n"   # pas de \r\r\n

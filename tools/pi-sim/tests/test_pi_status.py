"""État du Pi (port 6, 0x86) et MODULE (heure + nom, contrôle 0x19)."""

import subprocess
import time

from pisim import pi_status
from pisim.frame import Channel, Type
from pisim.session import CAP_MODULE, MODULE_TRIES, ROLE_CALCULATOR, Hello

from test_session import Pair, frames_of
from test_wifi_service import _ask, _service
from pisim import wifi_service as ws


def _fake_root(tmp_path):
    files = {
        "sys/class/thermal/thermal_zone0/temp": "48312\n",
        "proc/meminfo": "MemTotal:  425000 kB\nMemFree: 90000 kB\nMemAvailable:  174080 kB\n",
        "proc/uptime": "7512.33 7000.00\n",
        "proc/loadavg": "0.41 0.30 0.20 1/120 999\n",
        "proc/device-tree/model": "Raspberry Pi Zero 2 W Rev 1.0\0",
        "proc/stat": "cpu  100 0 100 800 0 0 0 0 0 0\n",
    }
    for path, text in files.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return str(tmp_path)


def test_module_payload_layout():
    payload = pi_status.module_payload("NUM-2423", flags=0b1001, signal=70)
    assert payload[:3] == bytes([2, 0b1001, 70])            # version 2, sans heure
    assert payload[3:] == b"NUM-2423\0"
    assert pi_status.module_payload("")[:3] == bytes([2, 0, 255])
    # Nom trop long : 16 octets au plus, sans caractère coupé
    long = pi_status.module_payload("é" * 20)[3:-1]
    assert len(long) <= 16 and long.decode("utf-8") == "é" * 8


def test_cpu_sampler(tmp_path):
    root = _fake_root(tmp_path)
    sampler = pi_status.CpuSampler(root)
    assert sampler.sample() is None
    (tmp_path / "proc/stat").write_text("cpu  130 0 120 850 0 0 0 0 0 0\n")   # 50 occupés sur 100
    assert sampler.sample() == 50


def test_throttled_parsing():
    def run(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, stdout="throttled=0x50005\n")
    assert pi_status.throttled(run) == 0x50005

    def missing(argv, **kw):
        raise FileNotFoundError("vcgencmd")
    assert pi_status.throttled(missing) is None


def test_state_message(tmp_path):
    root = _fake_root(tmp_path)
    sampler = pi_status.CpuSampler(root)
    sampler.sample()
    (tmp_path / "proc/stat").write_text("cpu  110 0 110 880 0 0 0 0 0 0\n")   # 20 sur 100
    message = pi_status.state_message(root, sampler, read_throttled=lambda: 0x50000, process_mb=95,
                                      name="NUM-2423")
    assert message[0] == pi_status.REP_PI_STATE
    assert int.from_bytes(message[1:3], "little", signed=True) == 483
    assert message[3] == 20
    assert int.from_bytes(message[4:6], "little") == 415
    assert int.from_bytes(message[6:8], "little") == 170
    assert int.from_bytes(message[8:10], "little") == 95
    assert int.from_bytes(message[10:14], "little") == 0x50000
    assert int.from_bytes(message[14:18], "little") == 7512
    assert int.from_bytes(message[18:20], "little") == 41
    version, model, name = ws.split_strings(message[20:], 3)
    assert version and model == "Raspberry Pi Zero 2 W Rev 1.0" and name == "NUM-2423"
    assert len(message) <= 255


def test_state_message_unknown_values(tmp_path):
    message = pi_status.state_message(str(tmp_path), None, read_throttled=lambda: None, process_mb=None)
    assert int.from_bytes(message[1:3], "little", signed=True) == pi_status.UNKNOWN_TEMP
    assert message[3] == pi_status.UNKNOWN_U8
    assert int.from_bytes(message[10:14], "little") == pi_status.UNKNOWN_U32


def test_service_answers_pi_state(tmp_path):
    session, service, _ = _service(tmp_path)
    out = _ask(session, service, bytes([ws.REQ_PI_STATE]), lambda m: m[0] == pi_status.REP_PI_STATE)
    reply = next(m for m in out if m[0] == pi_status.REP_PI_STATE)
    assert ws.split_strings(reply[20:], 3)[2] == "NUM-C3D4"


def _module_pair(capabilities):
    pair = Pair()
    pair.pi.module_info = lambda: pi_status.module_payload("NUM-2423")
    pair.calc.local_hello = Hello(role=ROLE_CALCULATOR, name="NUM", mtu=512, window=4,
                                  capabilities=capabilities)
    seen = []
    feed = pair.calc.feed

    def spy(data):
        seen.extend(f for f in frames_of([data]) if f.channel == Channel.CONTROL and f.type == Type.MODULE)
        feed(data)
    pair.calc.feed = spy
    return pair, seen


def test_module_sent_until_acknowledged():
    pair, seen = _module_pair(CAP_MODULE)
    pair.open()
    assert len(seen) == 1 and seen[0].payload.endswith(b"NUM-2423\0")
    pair.advance(MODULE_TRIES + 1)
    assert len(seen) == MODULE_TRIES                   # pas d'accusé : 5 essais, puis plus rien
    pair.advance(3)
    assert len(seen) == MODULE_TRIES

    pair, seen = _module_pair(CAP_MODULE)
    original = pair.calc._handle_control

    def ack(frame):
        if frame.type == Type.MODULE:
            pair.calc._send(type(frame)(Channel.CONTROL, Type.MODULE_ACK))
            return
        original(frame)
    pair.calc._handle_control = ack
    pair.open()
    pair.advance(3)
    assert len(seen) == 1 and pair.pi.module_acked


def test_module_not_sent_to_old_firmware():
    pair, seen = _module_pair(0)
    pair.open()
    pair.advance(2)
    assert seen == []

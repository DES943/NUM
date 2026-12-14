"""Son des vidéos en Bluetooth (pisim/audio.py) : lecture des sorties de
bluetoothctl, agent, mémoire des casques, synchronisation avec la vidéo,
service du port 6 et réglages de LIRE."""

import time

from pisim import audio, library, secure, video, wifi_service as ws
from tests.test_wifi_service import FakeRelay, FakeSession, _ask

INFO = """Device F4:AF:E7:01:02:03 (public)
	Name: AirPods de Martin
	Alias: AirPods de Martin
	Class: 0x00240418
	Icon: audio-headphones
	Paired: no
	Trusted: yes
	Connected: no
	UUID: Audio Sink                (0000110b-0000-1000-8000-00805f9b34fb)
	UUID: A/V Remote Control        (0000110e-0000-1000-8000-00805f9b34fb)
	RSSI: 0xffffffc4 (-60)
"""


def test_parse_devices_and_info():
    devices = audio.parse_devices("Device F4:AF:E7:01:02:03 AirPods de Martin\n"
                                  "[NEW] Device 00:1b:66:aa:bb:cc Casque\nautre ligne\n")
    assert devices == [("F4:AF:E7:01:02:03", "AirPods de Martin"), ("00:1B:66:AA:BB:CC", "Casque")]
    info = audio.parse_info(INFO)
    assert info["name"] == "AirPods de Martin" and info["trusted"] and not info["paired"]
    assert info["uuids"] == ["110b", "110e"] and info["rssi"] == -60 and info["class"] == 0x240418
    assert audio.is_audio(info)
    assert not audio.is_audio({"icon": "phone", "uuids": ["1105"]})
    assert audio.is_audio({"class": 0x240404, "uuids": []})       # classe majeure audio/vidéo
    assert audio.signal_percent(-60) == 60 and audio.signal_percent(None) == 255


def test_transport_delay():
    tree = ("/org/bluez/hci0\n/org/bluez/hci0/dev_F4_AF_E7_01_02_03\n"
            "/org/bluez/hci0/dev_F4_AF_E7_01_02_03/sep1\n/org/bluez/hci0/dev_F4_AF_E7_01_02_03/sep1/fd0\n")
    assert audio.parse_transports(tree, "f4:af:e7:01:02:03") == ["/org/bluez/hci0/dev_F4_AF_E7_01_02_03/sep1/fd0"]
    assert audio.parse_delay("q 1500\n") == 150.0
    assert audio.parse_delay("") is None


def test_agent_accepts_only_the_requested_headset():
    now = [0.0]
    policy = audio.AgentPolicy(clock=lambda: now[0])
    headset, stranger = "F4:AF:E7:01:02:03", "11:22:33:44:55:66"
    # Rien de demandé : tout est refusé
    assert not policy.confirm_pairing(headset)
    assert not policy.authorize_service(headset, "0000110d-0000-1000-8000-00805f9b34fb")
    policy.allow(headset)
    assert policy.confirm_pairing(headset.lower())
    assert policy.authorize_service(headset, "0000110d-0000-1000-8000-00805f9b34fb")
    assert policy.authorize_service(headset, "110e")
    # Jamais un service non audio, jamais un autre appareil
    assert not policy.authorize_service(headset, "00001105-0000-1000-8000-00805f9b34fb")
    assert not policy.confirm_pairing(stranger)
    assert not policy.authorize_service(stranger, "110d")
    # Fenêtre écoulée : refusé, sauf casque connu
    now[0] += audio.APPAIRAGE_S + 1
    assert not policy.confirm_pairing(headset)
    policy.known.add(headset)
    assert policy.authorize_service(headset, "110d")
    assert not policy.confirm_pairing(headset)       # un nouvel appairage reste à demander
    assert audio.device_address("/org/bluez/hci0/dev_F4_AF_E7_01_02_03") == headset


def test_store_and_simulated_headsets(tmp_path):
    store = audio.AudioStore(str(tmp_path / "audio.json"))
    headsets = audio.SimulatedAudio(store, log=lambda m: None, delay=0)
    found = headsets.scan()
    assert {d["nom"] for d in found} == {"AirPods de Martin", "Écouteurs du voisin"}
    try:
        headsets.pair("00:1B:66:AA:BB:CC")
        assert False
    except audio.AudioError as error:
        assert "mode appairage" in str(error)
    done = headsets.pair("F4:AF:E7:01:02:03")
    assert done["nom"] == "AirPods de Martin" and headsets.status()["connecte"]
    # Mémorisé : un nouveau processus reconnecte le dernier casque
    again = audio.SimulatedAudio(audio.AudioStore(store.path), log=lambda m: None, delay=0)
    assert again.store.last == "F4:AF:E7:01:02:03" and again.reconnect_last()
    again.forget("F4:AF:E7:01:02:03")
    assert audio.AudioStore(store.path).last == ""


def test_sync_follows_pause_seek_and_speed():
    sync = audio.AudioSync(latency=0.2)
    assert sync.update(0.0, 10.0, True) == ("start", 10.2)
    assert sync.update(1.0, 11.0, True) is None             # suit la vidéo
    assert sync.update(2.0, 12.1, True) is None             # écart de 0,1 s : toléré
    assert sync.update(3.0, 18.0, True) == ("start", 18.2)  # avance rapide : relancé
    assert sync.update(4.0, 19.0, False) == ("stop",)       # pause (ou 2x)
    assert sync.update(5.0, 19.0, False) is None
    assert sync.update(6.0, 19.0, True) == ("start", 19.2)  # reprise
    assert sync.update(7.0, 2.0, True) == ("start", 2.2)    # recul


def test_latency_uses_headset_delay_and_offset():
    base = audio.latency_s(150, 0)
    assert abs(base - (audio.APLAY_BUFFER_US / 1e6 + 0.150 - audio.VIDEO_LAG_MS / 1000)) < 1e-9
    assert abs(audio.latency_s(150, 50) - base - 0.05) < 1e-9
    assert audio.latency_s(None, 0) == base                 # retard inconnu : 150 ms supposés


class FakeProcess:
    def __init__(self, decode, play):
        self.decode, self.play, self.stopped = decode, play, False

    def poll(self):
        return None

    def stop(self):
        self.stopped = True


def test_player_restarts_on_jumps_and_volume():
    spawned = []
    player = audio.AudioPlayer("film.mp4", 150, 0, 60, spawn=lambda d, p: spawned.append(FakeProcess(d, p))
                               or spawned[-1], log=lambda m: None)
    player.follow(0.0, 0.0, True)
    player.follow(0.5, 0.5, True)
    assert len(spawned) == 1 and "-ss" in spawned[0].decode and "volume=0.60" in " ".join(spawned[0].decode)
    assert spawned[0].play[:4] == ["aplay", "-q", "-D", "bluealsa"]
    player.follow(1.0, 6.0, True)                           # avance de 5 s
    assert len(spawned) == 2 and spawned[0].stopped
    player.set_volume(80)
    player.follow(1.1, 6.1, True)
    assert len(spawned) == 3 and "volume=0.80" in " ".join(spawned[2].decode)
    player.set_volume(80, muted=True)
    player.follow(1.2, 6.2, True)
    assert spawned[2].stopped and len(spawned) == 3         # muet : plus de son
    player.close()
    silent = audio.AudioPlayer(None)
    silent.follow(0.0, 0.0, True)                           # vidéo sans son : rien
    assert not silent.active


def test_sidecar_names(tmp_path):
    assert audio.sidecar_path("/v/film.numv") == "/v/film.son.mka"
    numv = tmp_path / "film.numv"
    numv.write_bytes(b"x")
    assert audio.audio_source_for(str(numv)) is None
    (tmp_path / "film.son.mka").write_bytes(b"x")
    assert audio.audio_source_for(str(numv)) == str(tmp_path / "film.son.mka")
    assert audio.audio_source_for(str(tmp_path / "absent.mp4")) is None


def test_play_settings_carry_sound():
    old = library.PlaySettings(1, 0, 15).encode()
    assert len(old) == 7 and library.PlaySettings.decode(old).sound      # ancienne calculatrice : son oui
    settings = library.PlaySettings(1, 0, 15, sound=False, volume=40, offset=-120)
    data = settings.encode()
    assert len(data) == 11
    back = library.PlaySettings.decode(data)
    assert (back.sound, back.volume, back.offset) == (False, 40, -120)
    assert back.key() == library.PlaySettings(1, 0, 15).key()           # le son ne change pas la conversion


def _audio_service(tmp_path):
    session = FakeSession()
    store = secure.PairStore(str(tmp_path / "pi.json"), "NUM-C3D4")
    headsets = audio.SimulatedAudio(audio.AudioStore(str(tmp_path / "audio.json")), log=lambda m: None, delay=0)
    service = ws.WirelessService(session, FakeRelay(), store, wifi=None, log=lambda m: None, audio=headsets)
    return session, service, headsets


def test_service_scan_pair_status_forget(tmp_path):
    session, service, headsets = _audio_service(tmp_path)
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_STATUS]), lambda m: m[0] == ws.REP_AUDIO)
    status = [m for m in sent if m[0] == ws.REP_AUDIO][-1]
    assert status[1] & ws.AUDIO_FLAG_AVAILABLE and not status[1] & ws.AUDIO_FLAG_CONNECTED
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_SCAN]), lambda m: m[0] == ws.REP_END)
    entries = [m for m in sent if m[0] == ws.REP_ENTRY and m[1] == ws.LIST_AUDIO]
    assert len(entries) == 2
    session.sent.clear()
    name = ws._cstr("AirPods de Martin", 32)       # comme la calculatrice le renvoie (NFKD)
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_PAIR]) + name,
                lambda m: m[0] == ws.REP_RESULT and m[2] == ws.RESULT_OK)
    status = [m for m in sent if m[0] == ws.REP_AUDIO][-1] if any(m[0] == ws.REP_AUDIO for m in sent) else None
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_STATUS]), lambda m: m[0] == ws.REP_AUDIO)
    status = [m for m in sent if m[0] == ws.REP_AUDIO][-1]
    assert status[1] & ws.AUDIO_FLAG_CONNECTED
    assert int.from_bytes(status[5:7], "little") == 150 and b"AirPods" in status
    # Réglages par défaut
    session.port_handlers[ws.PORT_WIRELESS](ws.PORT_WIRELESS, bytes([ws.REQ_AUDIO_SETTINGS, 35]) +
                                            (-80).to_bytes(2, "little", signed=True))
    assert headsets.store.data["volume"] == 35 and headsets.store.data["decalage"] == -80
    session.sent.clear()
    _ask(session, service, bytes([ws.REQ_AUDIO_FORGET]) + name,
         lambda m: m[0] == ws.REP_RESULT and m[1] == ws.REQ_AUDIO_FORGET)
    assert not headsets.status()["connecte"]
    # Appairage refusé : message clair
    session.sent.clear()
    voisin = ws._cstr("Écouteurs du voisin", 32)
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_PAIR]) + voisin,
                lambda m: m[0] == ws.REP_RESULT and m[2] == ws.RESULT_ERROR)
    assert any("mode appairage" in m[3:].decode("utf-8", "replace") for m in sent if m[0] == ws.REP_RESULT)


def test_service_without_audio(tmp_path):
    session = FakeSession()
    store = secure.PairStore(str(tmp_path / "pi.json"), "NUM-C3D4")
    service = ws.WirelessService(session, FakeRelay(), store, wifi=None, log=lambda m: None)
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_STATUS]), lambda m: m[0] == ws.REP_AUDIO)
    assert not [m for m in sent if m[0] == ws.REP_AUDIO][-1][1] & ws.AUDIO_FLAG_AVAILABLE
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_SCAN]), lambda m: m[0] == ws.REP_END)


def test_streamer_volume_command():
    class Player:
        def __init__(self):
            self.calls = []

        def set_volume(self, volume, muted=False, restart=True):
            self.calls.append((volume, muted, restart))

    streamer = video.Streamer.__new__(video.Streamer)
    streamer.audio, streamer.on_volume, streamer.on_command = Player(), lambda v, m: True, None
    streamer._command(bytes([video.VOLUME, 70, 0]))
    streamer._command(bytes([video.VOLUME, 70, 1]))
    assert streamer.audio.calls == [(70, False, False), (70, True, False)]


def test_sync_test_command_flashes_and_beeps_together():
    argv = audio.sync_test_command("/x/mire.mp4", seconds=10)
    video = argv[argv.index("-i") + 1]
    sound = argv[argv.index("-i", argv.index("-i") + 1) + 1]
    assert "lt(mod(t\\,1)\\,0.1)" in video and "lt(mod(t\\,1)\\,0.1)" in sound
    assert "d=10" in video and "d=10" in sound and argv[-1] == "/x/mire.mp4"


def test_player_pids_follow_the_pipe():
    class FakePipe:
        def stop(self):
            pass

        def pids(self):
            return [11, 12]

    player = audio.AudioPlayer("/x/a.mp4", 150, spawn=lambda d, p: FakePipe())
    assert player.pids() == []
    player.follow(0.0, 0.0, True)
    assert player.pids() == [11, 12]
    player.close()
    assert player.pids() == []

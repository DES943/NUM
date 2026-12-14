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
    sync = audio.AudioSync(shift=0.2)
    assert sync.update(0.0, 10.0, True) == ("start", 9.8)   # le son part en avance de l'image
    assert sync.update(1.0, 11.0, True) is None             # suit la vidéo
    assert sync.update(2.0, 12.1, True) is None             # écart de 0,1 s : toléré
    assert sync.update(3.0, 18.0, True) == ("start", 17.8)  # avance rapide : relancé
    assert sync.update(4.0, 19.0, False) == ("stop",)       # pause (ou 2x)
    assert sync.update(5.0, 19.0, False) is None
    assert sync.update(6.0, 19.0, True) == ("start", 18.8)  # reprise
    assert sync.update(7.0, 2.0, True) == ("start", 1.8)    # recul
    # Référence donnée par le son : la vidéo qui la suit ne relance rien
    assert sync.update(9.0, 5.0, True, reference=5.02) is None
    assert sync.update(9.1, 9.0, True, reference=5.1) == ("start", 8.8)


def test_clock_counts_buffers_and_headset():
    clock = audio.AudioClock(headset_delay_s=0.15, buffer_frames=3840)
    assert clock.heard(0.0) is None
    clock.start(10.0)
    clock.note(1.0, 3840, 3840)                 # tampon plein, rien encore sorti
    assert clock.played_s(1.0) == 0.0
    clock.note(2.0, 48000 + 3840, 3840)         # 1 s jouée
    assert abs(clock.heard(2.0) - (10.0 + 1.0 - 0.15)) < 1e-9
    assert abs(clock.heard(2.05) - (10.0 + 1.05 - 0.15)) < 1e-9    # extrapolé entre deux écritures
    assert abs(clock.played_s(9.0) - (48000 + 3840) / 48000) < 1e-9  # jamais plus que l'écrit
    assert abs(clock.output_delay_s() - (0.08 + 0.15)) < 1e-9
    # bluealsa compte déjà le casque (délai plus grand que notre tampon) : pas deux fois
    clock.note(3.0, 2 * 48000, 3840 + 9600)
    assert clock.delay_included
    assert abs(clock.heard(3.0) - (10.0 + (2 * 48000 - 13440) / 48000)) < 1e-9


class FakeFeed:
    def __init__(self, position, gain):
        self.position, self.gain, self.stopped = position, gain, False
        self.clock = audio.AudioClock(headset_delay_s=0.15)
        self.written, self.ended = 0, False

    def stop(self):
        self.stopped = True

    def poll(self):
        return None

    def pids(self):
        return [11, 12]


def test_player_is_the_master_clock():
    feeds = []
    player = audio.AudioPlayer("film.mp4", 150, 0, 60, spawn=lambda p, g: feeds.append(FakeFeed(p, g)) or feeds[-1],
                               log=lambda m: None, display_lag=lambda: 0.05)
    player.follow(0.0, 10.0, True)
    feed = feeds[0]
    assert abs(feed.position - 9.95) < 1e-9 and feed.clock.origin == feed.position
    # Rien n'est encore sorti du casque : la vidéo attend sur sa position
    assert abs(player.video_position(0.1) - 10.0) < 1e-9
    feed.clock.note(0.5, 48000, 3840)           # 0,92 s jouées
    heard = feed.position + (48000 - 3840) / 48000 - 0.15
    assert abs(player.video_position(0.5) - (heard + 0.05)) < 1e-9
    # La vidéo suit : aucune relance
    player.follow(0.5, player.video_position(0.5), True)
    assert len(feeds) == 1
    # Réglage manuel en direct : la vidéo bouge, le son continue
    player.set_offset(100)
    assert abs(player.video_position(0.5) - (heard + 0.05 - 0.1)) < 1e-9 and len(feeds) == 1
    # Son muet trop longtemps (casque parti) : la vidéo reprend son horloge
    player.follow(1.0, 20.0, True)
    assert len(feeds) == 2 and feeds[0].stopped
    assert player.video_position(1.0 + audio.START_HOLD_S + 0.1) is None
    player.close()
    assert feeds[1].stopped and player.pids() == []


def test_player_restarts_on_volume_with_software_gain():
    feeds = []
    player = audio.AudioPlayer("film.mp4", 150, 0, 60, spawn=lambda p, g: feeds.append(FakeFeed(p, g)) or feeds[-1],
                               log=lambda m: None)
    player.follow(0.0, 0.0, True)
    assert feeds[0].gain == audio.software_gain(60)
    player.set_volume(100)
    player.follow(0.1, 0.1, True)
    assert len(feeds) == 2 and feeds[1].gain == audio.software_gain(100) > 1.0
    player.set_volume(100, muted=True)
    player.follow(0.2, 0.2, True)
    assert feeds[1].stopped and len(feeds) == 2             # muet : plus de son
    hardware = audio.AudioPlayer("film.mp4", spawn=lambda p, g: feeds.append(FakeFeed(p, g)) or feeds[-1],
                                 software_volume=False)
    hardware.follow(0.0, 0.0, True)
    hardware.set_volume(90, restart=False)
    assert feeds[-1].gain == 1.0 and not feeds[-1].stopped  # volume du casque : pas de relance
    silent = audio.AudioPlayer(None)
    silent.follow(0.0, 0.0, True)                           # vidéo sans son : rien
    assert not silent.active


def test_gain_and_commands():
    assert audio.software_gain(0) == 0 and audio.software_gain(100) == audio.BOOST_AT_100
    argv = audio.audio_command("film.mp4", 3.0, 1.6)
    assert "volume=1.60,alimiter=limit=0.95:level=disabled" in argv
    assert "-af" not in audio.audio_command("film.mp4", 3.0, 1.0)
    numv_argv = audio.audio_command("/v/film.numv", 0, 1.0, section=(100, 900))
    assert numv_argv[numv_argv.index("-i") + 1] == "subfile,,start,100,end,900,,:/v/film.numv"
    assert audio.aplay_command()[-2] == "--buffer-time=80000"
    assert audio.parse_soft_volume("Volume: 127\nSoftVolume: false\n") is False
    assert audio.parse_soft_volume("SoftVolume: true") is True and audio.parse_soft_volume("") is None
    assert audio.clamp_offset(900) == 300 and audio.clamp_offset(-900) == -300


def test_feed_plays_in_real_time_with_a_short_buffer():
    clock = audio.AudioClock(headset_delay_s=0.0)
    output = audio.FakeOutput(buffer_ms=60)
    clock.buffer_frames = output.buffer_frames
    clock.start(5.0)
    feed = audio.Feed(audio.ToneReader(5.0, amplitude=0.5, seconds=0.5), output, clock, log=lambda m: None)
    import time as _time
    began = _time.monotonic()
    _time.sleep(0.3)
    heard = clock.heard(_time.monotonic())
    assert heard is not None and 5.0 + 0.3 - 0.15 < heard < 5.0 + 0.3 + 0.08
    assert clock.max_delay_frames <= output.buffer_frames + audio.CHUNK_FRAMES
    feed.stop()
    assert feed.ended and _time.monotonic() - began < 1.5


def test_tone_reader_beeps_each_second():
    reader = audio.ToneReader(0.95, amplitude=0.5)
    data = reader.read(audio.RATE // 10 * audio.FRAME_BYTES)     # 0,95 -> 1,05 s
    first_half = data[:len(data) // 2]
    assert not any(first_half[: (audio.RATE // 20 - 10) * 4])  # silence avant la seconde entière
    assert any(data[len(data) // 2 + 40:])                      # bip après


def test_calibration_flashes_once_per_beep():
    calibration = audio.Calibration(lambda: None, simulated=True)
    assert not calibration.due(None) and not calibration.due(0.5)
    assert calibration.due(1.001) and not calibration.due(1.5)
    assert calibration.due(2.2) and not calibration.due(2.9)
    sent = []
    calibration = audio.Calibration(lambda: sent.append(1), offset_ms=0, simulated=True, headset_delay_ms=0)
    calibration.start()
    import time as _time
    _time.sleep(1.4)
    calibration.stop()
    assert len(sent) == 1


def test_numv_sections_hold_audio(tmp_path):
    from pisim import numv
    path = str(tmp_path / "film.numv")
    writer = numv.Writer(path, video.FORMATS["160x120-16bits"], 15, "film")
    writer.write((0, numv.KEY, [], None))
    writer.close()
    before = open(path, "rb").read()
    assert numv.read_sections(path) == {} and audio.audio_source_for(path) is None
    numv.write_sections(path, {numv.SECTION_AUDIO: b"son" * 10, numv.SECTION_TITLE: "Été".encode()})
    sections = numv.read_sections(path)
    assert sections[numv.SECTION_AUDIO][1] == 30 and numv.title_of(path) == "Été"
    assert open(path, "rb").read()[64:len(before)] == before[64:]       # tuiles et index intacts
    source, section = audio.audio_source_for(path)
    assert source == path and section == (sections[numv.SECTION_AUDIO][0], sections[numv.SECTION_AUDIO][0] + 30)
    assert list(numv.iter_images(path))                                 # toujours lisible
    numv.write_sections(path, {numv.SECTION_AUDIO: None})               # retirée
    assert numv.SECTION_AUDIO not in numv.read_sections(path) and numv.title_of(path) == "Été"
    numv.write_sections(path, {numv.SECTION_TITLE: None})
    assert open(path, "rb").read() == before
    # Ancien .numv avec son NOM.son.mka à côté : toujours lu
    (tmp_path / "film.son.mka").write_bytes(b"x")
    assert audio.audio_source_for(path) == (str(tmp_path / "film.son.mka"), None)
    assert audio.audio_source_for(str(tmp_path / "absent.mp4")) is None


def test_play_settings_carry_sound():
    old = library.PlaySettings(1, 0, 15).encode()
    assert len(old) == 7 and library.PlaySettings.decode(old).sound      # ancienne calculatrice : son oui
    muted = library.PlaySettings.decode(library.PlaySettings(1, 0, 15, sound=False).encode())
    assert not muted.sound and muted.volume is None and muted.offset is None   # réglages du casque
    settings = library.PlaySettings(1, 0, 15, sound=False, volume=40, offset=-120)
    data = settings.encode()
    assert len(data) == 11
    back = library.PlaySettings.decode(data)
    assert (back.sound, back.volume, back.offset) == (False, 40, -120)
    assert back.key() == library.PlaySettings(1, 0, 15).key()           # le son ne change pas la conversion
    # Volume 255 : celui gardé pour le casque
    assert library.PlaySettings.decode(bytes([1, 1, 0, 15, 1, 1, 1, 1, 255, 0, 0])).volume is None


def test_store_keeps_volume_and_offset_per_headset(tmp_path):
    store = audio.AudioStore(str(tmp_path / "audio.json"))
    headsets = audio.SimulatedAudio(store, log=lambda m: None, delay=0)
    headsets.pair("F4:AF:E7:01:02:03")
    headsets.set_volume(100)
    store.set_for("F4:AF:E7:01:02:03", "decalage", 120)
    again = audio.AudioStore(store.path)
    assert again.volume_for("F4:AF:E7:01:02:03") == 100 and again.offset_for("F4:AF:E7:01:02:03") == 120
    assert headsets.status()["volume"] == 100 and headsets.status()["decalage"] == 120
    again.headsets["00:1B:66:AA:BB:CC"] = {"nom": "autre", "volume": 30}
    assert again.volume_for("00:1B:66:AA:BB:CC") == 30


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
    assert headsets.store.volume_for() == 35 and headsets.store.offset_for() == -80
    # Calibrage : des éclairs, puis fin
    session.sent.clear()
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_CALIBRATE, 1]), lambda m: m[0] == ws.REP_AUDIO_FLASH)
    assert any(m[0] == ws.REP_RESULT and m[1] == ws.REQ_AUDIO_CALIBRATE for m in sent)
    session.port_handlers[ws.PORT_WIRELESS](ws.PORT_WIRELESS, bytes([ws.REQ_AUDIO_SETTINGS, 35]) +
                                            (250).to_bytes(2, "little", signed=True))
    assert service.calibration.offset_s == 0.25 and headsets.store.offset_for() == 250
    _ask(session, service, bytes([ws.REQ_AUDIO_CALIBRATE, 0]),
         lambda m: m[0] == ws.REP_RESULT and m[1] == ws.REQ_AUDIO_CALIBRATE and b"termin" in m)
    assert service.calibration is None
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

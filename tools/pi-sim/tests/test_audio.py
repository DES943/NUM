"""Son des vidéos en Bluetooth (pisim/audio.py) : lecture des sorties de
bluetoothctl, agent, mémoire des casques, synchronisation avec la vidéo,
service du port 6 et réglages de LIRE."""

import time
import threading
from types import SimpleNamespace

import pytest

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


def test_playback_restarts_bluealsa_and_targets_the_connected_headset(tmp_path):
    headset = "F4:AF:E7:01:02:03"
    unrelated_pcm = "/org/bluealsa/hci0/dev_00_1B_66_AA_BB_CC/a2dpsrc/sink"
    headset_pcm = "/org/bluealsa/hci0/dev_F4_AF_E7_01_02_03/a2dpsrc/sink"
    start_service = ["sudo", "-n", audio.NUM_WIFI, "--json", "son", "marche"]
    connect_profile = ["bluetoothctl", "--timeout", "5", "connect", headset, "a2dp-sink"]
    actions = []
    pcms = []

    def run(argv, **kwargs):
        if argv == ["bluetoothctl", "info", headset]:
            return SimpleNamespace(stdout=INFO.replace("Connected: no", "Connected: yes"), stderr="")
        if argv == ["bluealsa-cli", "list-pcms"]:
            return SimpleNamespace(stdout="\n".join(pcms), returncode=0)
        actions.append(argv)
        if argv == start_service:
            pcms.append(unrelated_pcm)
            return SimpleNamespace(stdout='{"son":{"bluealsa":"active"}}', returncode=0)
        if argv == connect_profile:
            pcms.append(headset_pcm)
            return SimpleNamespace(stdout="Connection successful", stderr="")
        raise AssertionError(argv)

    backend = audio.SystemAudio(audio.AudioStore(str(tmp_path / "audio.json")), run=run)
    assert backend.playback_device(headset) == f"bluealsa:DEV={headset},PROFILE=a2dp"
    assert backend.playback_device(headset) == f"bluealsa:DEV={headset},PROFILE=a2dp"
    assert actions == [start_service, connect_profile]


def test_playback_reports_failed_bluealsa_start(tmp_path):
    def run(argv, **kwargs):
        if argv[:2] == ["bluetoothctl", "info"]:
            return SimpleNamespace(stdout=INFO.replace("Connected: no", "Connected: yes"), stderr="")
        if argv == ["bluealsa-cli", "list-pcms"]:
            return SimpleNamespace(stdout="", returncode=1)
        if argv == ["sudo", "-n", audio.NUM_WIFI, "--json", "son", "marche"]:
            return SimpleNamespace(stdout='{"son":{"bluealsa":"failed"}}', returncode=0)
        raise AssertionError(argv)

    messages = []
    backend = audio.SystemAudio(audio.AudioStore(str(tmp_path / "audio.json")), log=messages.append, run=run)
    with pytest.raises(audio.AudioError, match="Impossible de lancer BlueALSA"):
        backend.playback_device("F4:AF:E7:01:02:03")
    assert any("service BlueALSA : failed" in message for message in messages)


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


def test_sync_restarts_only_on_jumps_and_resume():
    sync = audio.AudioSync(shift=0.2)
    assert sync.update(0.0, 10.0, True) == ("start", 9.8)   # le son part en avance de l'image
    assert sync.update(1.0, 11.0, True) is None             # suit la vidéo
    assert sync.update(2.0, 12.3, True) is None             # dérive de 0,3 s : jamais de relance
    assert sync.update(2.5, 12.3, True) is None             # vidéo qui attend le son : pas de relance
    assert sync.update(3.0, 18.0, True) == ("start", 17.8)  # avance rapide : relancé
    assert sync.update(4.0, 19.0, False) == ("stop",)       # pause (ou 2x)
    assert sync.update(5.0, 19.0, False) is None
    assert sync.update(6.0, 19.0, True) == ("start", 18.8)  # reprise
    assert sync.update(7.0, 2.0, True) == ("start", 1.8)    # recul
    sync.restart()
    assert sync.update(7.1, 2.25, True) == ("start", 2.05)  # demandé (sortie ouverte après coup)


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


class FakeSpeaker:
    def __init__(self):
        self.plays, self.pauses, self.closed = [], 0, False
        self.gain, self.ready, self.ended, self.written, self.opens = 1.0, True, False, 0, 1
        self.clock = None

    def play(self, reader, clock):
        self.plays.append((reader, clock))
        self.clock = clock

    def pause(self):
        self.pauses += 1

    def close(self):
        self.closed = True

    def pids(self):
        return [11, 12]


def make_player(**kw):
    speakers = []

    def speaker():
        speakers.append(FakeSpeaker())
        return speakers[-1]
    player = audio.AudioPlayer("film.mp4", kw.pop("delay", 150), 0, 60, speaker=speaker, reader=lambda p: p,
                               log=lambda m: None, **kw)
    return player, speakers


def test_player_is_the_master_clock_and_opens_once():
    player, speakers = make_player(display_lag=lambda: 0.05)
    player.follow(0.0, 10.0, True)
    speaker = speakers[0]
    position, clock = speaker.plays[0]
    assert abs(position - 9.95) < 1e-9 and clock.origin == position
    # Rien n'est encore sorti du casque : la vidéo attend sur sa position
    assert abs(player.video_position(0.1) - 10.0) < 1e-9
    clock.note(0.5, 48000, 3840)                # 0,92 s jouées
    heard = position + (48000 - 3840) / 48000 - 0.15
    assert abs(player.video_position(0.5) - (heard + 0.05)) < 1e-9 and player.state == "actif"
    # La vidéo suit : aucune relance
    player.follow(0.5, player.video_position(0.5), True)
    assert len(speaker.plays) == 1
    # Réglage manuel en direct : la vidéo bouge, le son continue
    player.set_offset(100)
    assert abs(player.video_position(0.5) - (heard + 0.05 - 0.1)) < 1e-9 and len(speaker.plays) == 1
    # Avance, pause, reprise : la source change, la sortie reste la même
    player.follow(0.6, 30.0, True)
    player.follow(0.7, 30.1, False)
    player.follow(0.8, 30.1, True)
    assert len(speakers) == 1 and len(speaker.plays) == 3 and speaker.pauses == 1
    player.close()
    assert speaker.closed and player.pids() == [11, 12]


def test_player_without_sound_falls_back_to_system_clock():
    player, speakers = make_player()
    player.follow(0.0, 5.0, True)
    assert player.video_position(0.5) is not None           # attend le son, moins d'une seconde
    assert player.video_position(0.0 + audio.START_WAIT_S + 0.1) is None
    assert player.state == "sans son"
    # Plus jamais d'attente pour cette lecture, même après une avance
    player.follow(2.0, 20.0, True)
    assert player.video_position(2.01) is None
    # La sortie s'ouvre enfin : le son repart de la position en cours
    speakers[0].opens = 2
    player.follow(3.0, 21.0, True)
    position, clock = speakers[0].plays[-1]
    assert abs(position - (21.0 - player.sync.shift)) < 1e-9
    clock.note(3.5, 48000, 3840)
    assert player.video_position(3.5) is not None and player.state == "actif"
    assert len(speakers) == 1


def test_player_volume_changes_gain_without_restart():
    player, speakers = make_player()
    player.follow(0.0, 0.0, True)
    assert speakers[0].gain == audio.software_gain(60)
    player.set_volume(100)
    assert speakers[0].gain == audio.software_gain(100) > 1.0 and len(speakers[0].plays) == 1
    player.set_volume(100, muted=True)
    assert speakers[0].gain == 0.0 and len(speakers[0].plays) == 1
    hardware, hw_speakers = make_player(software_volume=False)
    hardware.follow(0.0, 0.0, True)
    hardware.set_volume(90, restart=False)
    assert hw_speakers[0].gain == 1.0 and len(hw_speakers[0].plays) == 1
    silent = audio.AudioPlayer(None)
    silent.follow(0.0, 0.0, True)                           # vidéo sans son : rien
    assert not silent.active and silent.speaker is None


def test_speaker_opens_once_and_retries_with_growing_delay():
    import time as _time
    attempts = []

    def failing():
        attempts.append(_time.monotonic())
        raise OSError(b"bluealsa: \xff\xfe PCM not found")
    logs = []
    speaker = audio.Speaker(failing, log=logs.append, retry=(0.05, 0.1, 0.2))
    _time.sleep(0.45)
    speaker.close()
    assert 3 <= len(attempts) <= 5                         # jamais en boucle serrée
    gaps = [b - a for a, b in zip(attempts, attempts[1:])]
    assert gaps[0] >= 0.045 and gaps[1] >= 0.095
    assert all("\ufffd" in line or "PCM not found" in line for line in logs)
    # Ouverture réussie : une seule fois, quelles que soient les sources
    opened = []
    output = audio.FakeOutput(buffer_ms=40)
    speaker = audio.Speaker(lambda: opened.append(1) or output, log=lambda m: None)
    for position in (0.0, 5.0, 9.0):
        clock = audio.AudioClock(headset_delay_s=0.0)
        clock.start(position)
        speaker.play(audio.ToneReader(position, amplitude=0.0, seconds=0.1), clock)
        _time.sleep(0.08)
    speaker.pause()
    _time.sleep(0.05)
    speaker.close()
    assert len(opened) == 1 and speaker.opens == 1 and output.resets >= 3


def test_apply_gain_clips():
    import struct
    data = struct.pack("<4h", 1000, -1000, 30000, -30000)
    assert audio.apply_gain(data, 1.0) == data
    assert struct.unpack("<4h", audio.apply_gain(data, 2.0)) == (2000, -2000, 32767, -32767)
    assert audio.apply_gain(data, 0.0) == bytes(8)


def test_readable_errors():
    assert audio.readable(b"erreur \xff\x00 ici") == "erreur \ufffd ici"
    assert audio.readable(OSError("a\nb")) == "a b"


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


def test_tone_reader_beeps_each_second():
    reader = audio.ToneReader(0.95, amplitude=0.5)
    data = reader.read(audio.RATE // 10 * audio.FRAME_BYTES)     # 0,95 -> 1,05 s
    first_half = data[:len(data) // 2]
    assert not any(first_half[: (audio.RATE // 20 - 10) * 4])  # silence avant la seconde entière
    assert any(data[len(data) // 2 + 40:])                      # bip après


def test_calibration_numbers_and_pitches():
    period = audio.CALIBRATION_PERIOD_S
    assert period >= 1.0
    assert [audio.calibration_number(period * k + 0.01) for k in range(0, 7)] == [0, 1, 2, 3, 4, 1, 2]
    assert list(audio.CALIBRATION_PITCHES_HZ) == sorted(audio.CALIBRATION_PITCHES_HZ)   # montants
    calibration = audio.Calibration(lambda n: None, simulated=True)
    assert calibration.due(None) == 0 and calibration.due(0.5) == 0
    assert calibration.due(period + 0.001) == 1 and calibration.due(period + 0.5) == 0
    assert calibration.due(2 * period + 0.1) == 2 and calibration.due(2 * period + 0.2) == 0
    # Bips : silence avant le premier, puis la hauteur du numéro
    tones = audio.NumberedTones(amplitude=0.5)
    first = tones.read(int(period * audio.RATE) * audio.FRAME_BYTES)
    assert not any(first)
    beep = tones.read(int(audio.CALIBRATION_BEEP_S * audio.RATE) * audio.FRAME_BYTES)
    assert any(beep)
    sent = []
    calibration = audio.Calibration(sent.append, offset_ms=0, simulated=True, headset_delay_ms=0, gain=0.3)
    calibration.start()
    assert calibration.speaker.gain == 0.3                  # le volume réglé, jamais le maximum
    import time as _time
    _time.sleep(period + 0.4)
    calibration.stop()
    assert sent == [1]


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


# --- Lot 4 (16 décembre) : calibrage qui ne reste jamais muet, casques connus, son d'essai ---

class _SilentSpeaker:
    """Sortie qui ne s'ouvre jamais (radio occupée) : rien n'est écrit."""
    def __init__(self):
        self.gain, self.written, self.ended, self.last_error = 1.0, 0, False, "ouverture de bluealsa : occupé"
        self.closed = 0

    def play(self, reader, clock):
        pass

    def close(self):
        self.closed += 1


def test_calibration_reports_silence_instead_of_a_dead_screen():
    """Avant : sortie Bluetooth bloquée = ni bip ni éclair, aucun message."""
    now = [100.0]
    errors, flashes = [], []
    speaker = _SilentSpeaker()
    calibration = audio.Calibration(flashes.append, simulated=True, speaker=lambda: speaker,
                                    on_error=errors.append, ready_timeout_s=6.0, clock=lambda: now[0])
    calibration.started_at = now[0]
    calibration.speaker = speaker
    assert calibration.check_ready(now[0] + 5.9, None) == ""
    text = calibration.check_ready(now[0] + 6.1, None)
    assert text.startswith(audio.CALIBRATION_NO_SOUND) and "occupé" in text and "réessayez" in text
    assert calibration.check_ready(now[0] + 9.0, None) == ""          # une seule fois
    # Le son arrive : plus d'erreur, durée notée
    other = audio.Calibration(flashes.append, simulated=True, clock=lambda: now[0])
    other.started_at = 100.0
    assert other.check_ready(101.5, 0.0) == "" and other.sounding_after == 1.5


def test_calibration_stop_never_blocks():
    import threading
    import time as _time
    release = threading.Event()

    class Stuck(_SilentSpeaker):
        def close(self):
            release.wait(5)             # snd_pcm_close bloqué

    calibration = audio.Calibration(lambda n: None, simulated=True, speaker=Stuck)
    calibration.start()
    began = _time.monotonic()
    calibration.stop()
    assert _time.monotonic() - began < 0.5
    release.set()


def test_service_calibration_error_when_headset_silent(tmp_path, monkeypatch):
    session, service, headsets = _audio_service(tmp_path)
    headsets.pair("F4:AF:E7:01:02:03")
    monkeypatch.setattr(audio, "CALIBRATION_READY_S", 0.3)
    real = audio.Calibration

    def silent(*args, **kwargs):
        kwargs["speaker"] = _SilentSpeaker
        kwargs["ready_timeout_s"] = 0.3
        return real(*args, **kwargs)
    monkeypatch.setattr(audio, "Calibration", silent)
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_CALIBRATE, 1]),
                lambda m: m[0] == ws.REP_RESULT and m[1] == ws.REQ_AUDIO_CALIBRATE and m[2] == ws.RESULT_ERROR)
    error = [m for m in sent if m[0] == ws.REP_RESULT and m[2] == ws.RESULT_ERROR][-1]
    assert "ne joue pas le son" in error.decode("utf-8", "replace")
    assert not any(m[0] == ws.REP_AUDIO_FLASH for m in sent)
    assert service.calibration is None


def test_known_headsets_selection_first(tmp_path):
    session, service, headsets = _audio_service(tmp_path)
    headsets.pair("F4:AF:E7:01:02:03")
    headsets.store.remember("00:11:22:33:44:55", "Casque du salon")      # mémorisé, éteint
    headsets.store.data["dernier"] = "F4:AF:E7:01:02:03"
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_KNOWN]),
                lambda m: m[0] == ws.REP_END and m[1] == ws.LIST_AUDIO_KNOWN)
    entries = [m for m in sent if m[0] == ws.REP_ENTRY and m[1] == ws.LIST_AUDIO_KNOWN]
    assert [e[4:].split(b"\0")[0] for e in entries] == [b"AirPods de Martin", b"Casque du salon"]
    assert entries[0][3] & ws.ENTRY_SELECTED and entries[0][3] & ws.ENTRY_ACTIVE
    assert not entries[1][3] & ws.ENTRY_ACTIVE and entries[1][3] & ws.ENTRY_SAVED
    # Recherche : un casque mémorisé est signalé (« déjà connu »)
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_SCAN]), lambda m: m[0] == ws.REP_END)
    scan = {e[4:].split(b"\0")[0]: e[3] for e in sent if e[0] == ws.REP_ENTRY and e[1] == ws.LIST_AUDIO}
    assert scan[b"AirPods de Martin"] & ws.ENTRY_SAVED
    voisin = next(name for name in scan if name.endswith(b"du voisin"))       # envoyé en NFKD
    assert not scan[voisin] & ws.ENTRY_SAVED


def test_test_tone_plays_and_reports(tmp_path):
    reader = audio.ChimeReader(amplitude=0.5)
    pcm = b"".join(iter(lambda: reader.read(4096), b""))
    assert len(pcm) == int(round(audio.TEST_TONE_S * audio.RATE)) * audio.FRAME_BYTES or abs(
        len(pcm) / audio.FRAME_BYTES / audio.RATE - audio.TEST_TONE_S) < 0.01
    assert any(pcm[:4000])
    session, service, headsets = _audio_service(tmp_path)
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_TEST]), lambda m: m[0] == ws.REP_RESULT)
    assert [m for m in sent if m[0] == ws.REP_RESULT][-1][2] == ws.RESULT_ERROR      # aucun casque
    headsets.pair("F4:AF:E7:01:02:03")
    session.sent.clear()
    sent = _ask(session, service, bytes([ws.REQ_AUDIO_TEST]), lambda m: m[0] == ws.REP_RESULT)
    assert [m for m in sent if m[0] == ws.REP_RESULT][-1][2] == ws.RESULT_OK
    assert audio.play_test_tone(speaker=_SilentSpeaker(), timeout_s=0.2).startswith(audio.CALIBRATION_NO_SOUND)


def test_blocked_headset_is_never_reported_connected(tmp_path):
    """Diagnostic du 16/12 (output/diag-20261216/mesures/redemarrage-A-3/journal-A.txt:95-100) :
    AirPods bloqués (bluetoothctl block) ; à chaque redémarrage de A, ils
    ouvrent un lien radio quelques secondes (« Connected: yes ») et A
    annonçait « Casque connecté ». Un appareil bloqué n'est jamais le casque."""
    blocked = INFO.replace("Connected: no", "Connected: yes").replace("Trusted: yes", "Trusted: yes\n\tBlocked: yes")
    info = audio.parse_info(blocked)
    assert info["blocked"] and info["connected"]
    system = audio.SystemAudio.__new__(audio.SystemAudio)
    system.store = type("Store", (), {"headsets": {"F4:AF:E7:01:02:03": {"nom": "AirPods de Martin"}}})()
    system.info = lambda address: audio.parse_info(blocked)
    assert system.connected() is None
    system.info = lambda address: audio.parse_info(INFO.replace("Connected: no", "Connected: yes"))
    assert system.connected() == ("F4:AF:E7:01:02:03", "AirPods de Martin")


def test_startup_never_calls_a_blocked_headset_and_calls_an_absent_one_once(tmp_path):
    """Essai du 17/12 (output/test-20261217/A-journal-coupures.txt) : au
    redémarrage de A, reconnect_last appelait 3 fois les AirPods (bloqués,
    absents) ; chaque « search_cb … Host is down » occupait la radio et le
    pont Wi-Fi vers B se taisait 3 s puis tombait (3 coupures en 45 s)."""
    calls = []
    system = audio.SystemAudio.__new__(audio.SystemAudio)
    system._lock = threading.RLock()
    system.store = type("Store", (), {"last": "F4:AF:E7:01:02:03",
                                      "headsets": {"F4:AF:E7:01:02:03": {"nom": "AirPods de Martin"}}})()
    system._log = lambda text: None
    system._bluealsa = lambda on: calls.append(("bluealsa", on))
    system._disconnect_others = lambda address: None
    system._ctl = lambda *args, **kw: calls.append(args) or ""
    blocked = INFO.replace("Trusted: yes", "Trusted: yes\n\tBlocked: yes")
    system.info = lambda address: audio.parse_info(blocked)
    assert system.reconnect_last() is False
    assert calls == []
    system.info = lambda address: audio.parse_info(INFO)          # absent, pas bloqué
    system.reconnect_last()
    assert sum(1 for c in calls if "connect" in c) == 1

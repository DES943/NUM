"""État du module (MODULE) et notifications (NOTIFY) : presence.py et le relais."""

from pisim import presence
from pisim.presence import (F_BLUETOOTH, F_HEADSET, F_HOTSPOT, F_NEARBY, F_PEER, F_PEER_BLUETOOTH, F_WIFI,
                            N_HEADSET, N_PEER_JOINED, N_PEER_LEFT, N_WIFI_BACK, N_WIFI_LOST, N_WIFI_ROAM)


def test_compute_state():
    assert presence.compute_state() == (0, None)
    flags, signal = presence.compute_state({"mode": "client", "reseau": "Box", "signal": 64}, bluetooth=True)
    assert flags == F_WIFI | F_BLUETOOTH and signal == 64
    assert presence.compute_state({"mode": "point d'accès"})[0] == F_HOTSPOT
    # Pair en Bluetooth ; un module à portée ne compte que sans pair
    assert presence.compute_state(peer="NUM-061C", peer_transport="Bluetooth", nearby=True)[0] \
        == F_PEER | F_PEER_BLUETOOTH
    assert presence.compute_state(nearby=True, headset=True)[0] == F_NEARBY | F_HEADSET


def test_notices_between():
    assert presence.notices_between({}, {"reseau": "Box"}) == []       # premier état : rien
    base = {"reseau": "Box", "peer": None, "headset": None}
    assert presence.notices_between(base, dict(base, reseau=None)) == [(N_WIFI_LOST, "Wi-Fi perdu : Box")]
    # Passer en point d'accès n'est pas « perdre le Wi-Fi »
    assert presence.notices_between(base, dict(base, reseau=None, hotspot=True)) == []
    assert presence.notices_between(dict(base, reseau=None), base) == [(N_WIFI_BACK, "Wi-Fi retrouvé : Box")]
    assert presence.notices_between(base, dict(base, peer="NUM-061C")) == [(N_PEER_JOINED, "NUM-061C est relié")]
    assert presence.notices_between(dict(base, peer="NUM-061C"), base) == [(N_PEER_LEFT, "NUM-061C est parti")]
    assert presence.notices_between(base, dict(base, headset="AirPods")) == [(N_HEADSET, "Casque connecté : AirPods")]
    # Bascule de la box vers une autre borne du même réseau (point 21)
    roam = dict(base, borne="aa:aa:aa:aa:aa:01")
    assert presence.notices_between(roam, dict(roam, borne="aa:aa:aa:aa:aa:02")) == []    # silencieuse
    assert presence.notices_between(dict(base, borne=None), roam) == []        # borne inconnue avant : rien
    assert presence.notices_between(roam, dict(roam, reseau="Autre", borne="aa:aa:aa:aa:aa:02")) == []


def test_notice_payload_cut_without_breaking_utf8():
    payload = presence.notice_payload(1, "é" * 40, ident=b"abcd")
    assert payload[:5] == b"abcd\x01"
    assert len(payload) - 5 <= presence.NOTICE_TEXT_MAX and payload[5:].decode("utf-8") == "é" * 23


def test_notifier_retries_until_acknowledged():
    now = [0.0]
    notifier = presence.Notifier(clock=lambda: now[0])
    first = notifier.add(1, "salut")
    assert notifier.due() == first and notifier.due() is None      # renvoi dans 1 s
    now[0] = 1.0
    assert notifier.due() == first
    notifier.acked(first[:4])
    assert notifier.due() is None and not notifier.pending
    # Sans accusé : abandonnée après TRIES envois
    notifier.add(3, "x")
    for i in range(presence.Notifier.TRIES):
        now[0] += 1.0
        assert notifier.due() is not None
    now[0] += 1.0
    assert notifier.due() is None
    # File bornée : les plus anciennes tombent
    for i in range(presence.Notifier.QUEUE + 3):
        notifier.add(1, str(i))
    assert len(notifier.pending) == presence.Notifier.QUEUE


class _Wifi:
    def __init__(self):
        self.state = {"mode": "client", "reseau": "Box", "signal": 70}

    def status(self):
        return self.state


class _Audio:
    def __init__(self):
        self.on = False

    def status(self):
        return {"connecte": self.on, "nom": "AirPods"}


def test_watcher_state_and_notifications():
    wifi, audio, sent, now = _Wifi(), _Audio(), [], [0.0]
    watcher = presence.ModuleWatcher(wifi=wifi, audio=audio, notify=lambda k, t: sent.append((k, t)),
                                     clock=lambda: now[0])
    watcher.refresh_slow()
    flags, signal, peer = watcher.state()
    assert flags == F_WIFI and signal == 70 and peer == "" and sent == []
    audio.on = True
    wifi.state = {"mode": "aucun"}
    watcher.refresh_slow()
    flags, _, _ = watcher.state()
    assert flags == F_HEADSET                                   # icônes : tout de suite
    assert sent == [(N_HEADSET, "Casque connecté : AirPods")]   # Wi-Fi : pas encore
    # Revenu 5 s après : aucune notification (ni perdu ni retrouvé)
    now[0] = 5.0
    wifi.state = {"mode": "client", "reseau": "Box", "signal": 70}
    watcher.refresh_slow()
    watcher.state()
    now[0] = 30.0
    watcher.state()
    assert sent == [(N_HEADSET, "Casque connecté : AirPods")]
    # Perdu pour de bon : notifié après 10 s
    wifi.state = {"mode": "aucun"}
    watcher.refresh_slow()
    now[0] = 31.0
    watcher.state()
    now[0] = 41.5
    watcher.state()
    assert sent[-1] == (N_WIFI_LOST, "Wi-Fi perdu : Box")


def test_stable_value_needs_ten_seconds():
    stable = presence.Stable(10.0)
    assert stable.update(0.0, "Box") == "Box"
    assert stable.update(1.0, None) == "Box" and stable.update(6.0, "Box") == "Box"
    assert stable.update(7.0, None) == "Box" and stable.update(16.9, None) == "Box"
    assert stable.update(17.0, None) is None


class _Bridge:
    connected = True
    peer_name = "NUM-061C"

    class remote_link:
        transport = "ble"


class _Service:
    bridge = _Bridge()


def test_bridge_over_bluetooth_reports_the_peer():
    """Point 15 : deux calculatrices reliées en Bluetooth par leurs Pi ; le
    Pi invité annonce le pair (la pastille de Discussion passe au vert)."""
    watcher = presence.ModuleWatcher(wifi=_Wifi(), audio=_Audio(), notify=lambda k, t: None, service=_Service())
    watcher.refresh_slow()
    flags, _, peer = watcher.state()
    assert flags & presence.F_PEER and flags & presence.F_PEER_BLUETOOTH and peer == "NUM-061C"

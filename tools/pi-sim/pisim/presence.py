"""État du module pour la calculatrice : drapeaux de MODULE (icônes de la
barre du haut du Labo) et notifications (NOTIFY 0x1B), docs/protocole.md
§5.1.

Pur : compute_state (drapeaux et signal à partir de ce que le Pi sait),
notices_between (ce qui a changé et mérite une notification). ModuleWatcher
interroge le Wi-Fi et le casque dans un fil (num-wifi et bluetoothctl sont
des commandes lentes), la boucle principale lit le pair du relais."""

import os
import threading
import time
from collections import deque

# Drapeaux de MODULE (apps/shared/link/module_info.h)
F_WIFI = 1 << 0
F_HOTSPOT = 1 << 1
F_BLUETOOTH = 1 << 2
F_PEER = 1 << 3
F_NEARBY = 1 << 4
F_HEADSET = 1 << 5
F_PEER_BLUETOOTH = 1 << 6
F_PEER_WAITING = 1 << 7       # pair présent mais sans aller-retour récent : « connexion… » (Lot 1)

# Genres de NOTIFY (apps/shared/link/notifications.h)
N_MESSAGE = 1
N_PAIR_REQUEST = 2
N_PEER_JOINED = 3
N_PEER_LEFT = 4
N_HEADSET = 5
N_WIFI_LOST = 6
N_WIFI_BACK = 7
N_HEADSET_LOST = 8
N_WIFI_ROAM = 9               # même réseau, autre point d'accès (bascule de la box, point 21)
N_PONG_INVITE = 10            # l'autre calculatrice a lancé Pong, celle-ci n'y est pas

NOTICE_TEXT_MAX = 47          # octets UTF-8 (la calculatrice en garde 47)
POLL_S = 3.0                  # Wi-Fi et casque interrogés toutes les 3 s
NEARBY_S = 60.0               # un module vu il y a moins d'une minute est « à portée »
WIFI_STABLE_S = 10.0          # un changement de Wi-Fi n'est notifié qu'après 10 s sans nouveau changement


def compute_state(wifi: dict = None, bluetooth=False, peer=None, peer_transport=None, nearby=False,
                  headset=False, peer_verified=True):
    """(drapeaux, signal) de MODULE. wifi : réponse de num-wifi etat (mode,
    signal) ; peer : nom du pair relié ou None ; peer_transport : « Bluetooth »
    ou autre ; nearby : un autre module vu récemment."""
    flags = 0
    signal = None
    wifi = wifi or {}
    mode = wifi.get("mode")
    if mode == "client" and wifi.get("reseau"):
        flags |= F_WIFI
        signal = wifi.get("signal")
    elif mode == "point d'accès":
        flags |= F_HOTSPOT
    if bluetooth:
        flags |= F_BLUETOOTH
    if peer and peer_verified:
        flags |= F_PEER
        if peer_transport in ("Bluetooth", "ble"):     # PeerConnection ou WifiClientLink (pont)
            flags |= F_PEER_BLUETOOTH
    elif peer:
        # Liaison ouverte mais aucun aller-retour depuis 3 s (6 s en BLE) : pas
        # « relié » (un message ne passerait pas), « connexion… » à la place
        flags |= F_PEER_WAITING
    elif nearby:
        flags |= F_NEARBY
    if headset:
        flags |= F_HEADSET
    return flags, signal


def notices_between(old: dict, new: dict):
    """Notifications à envoyer quand l'état passe de old à new (dictionnaires
    de ModuleWatcher.snapshot : reseau, peer, headset). Rien au premier état
    (old vide) : la calculatrice voit l'état dans MODULE."""
    if not old:
        return []
    out = []
    if old.get("reseau") and not new.get("reseau") and not new.get("hotspot"):
        out.append((N_WIFI_LOST, f"Wi-Fi perdu : {old['reseau']}"))
    elif new.get("reseau") and not old.get("reseau"):
        out.append((N_WIFI_BACK, f"Wi-Fi retrouvé : {new['reseau']}"))
    # Bascule d'une borne à l'autre du même réseau : silencieuse (journal
    # seulement, ModuleWatcher.refresh_slow)
    if new.get("peer") and new.get("peer") != old.get("peer"):
        out.append((N_PEER_JOINED, f"{new['peer']} est relié"))
    elif old.get("peer") and not new.get("peer"):
        out.append((N_PEER_LEFT, f"{old['peer']} est parti"))
    if new.get("headset") and new.get("headset") != old.get("headset"):
        out.append((N_HEADSET, f"Casque connecté : {new['headset']}"))
    elif old.get("headset") and not new.get("headset"):
        out.append((N_HEADSET_LOST, f"Casque déconnecté : {old['headset']}"))
    return out


class Stable:
    """Pur : une valeur qui ne change, vue de l'extérieur, qu'après être
    restée stable hold_s secondes (Wi-Fi « connecté » puis « déconnecté »
    5 s après : aucune notification). update(now, value) -> valeur stable."""

    def __init__(self, hold_s: float = WIFI_STABLE_S):
        self.hold_s = hold_s
        self.value = None
        self.known = False
        self._candidate = None
        self._since = None

    def update(self, now: float, value):
        if not self.known:
            self.value, self.known = value, True
            return value
        if value == self.value:
            self._candidate = self._since = None
            return self.value
        if value != self._candidate or self._since is None:
            self._candidate, self._since = value, now
        elif now - self._since >= self.hold_s:
            self.value = value
            self._candidate = self._since = None
        return self.value


def notice_payload(kind: int, text: str, ident: bytes = None) -> bytes:
    """NOTIFY : identifiant (4 octets), genre, texte UTF-8 coupé sans casser
    un caractère."""
    encoded = text.encode("utf-8")[:NOTICE_TEXT_MAX].decode("utf-8", "ignore").encode("utf-8")
    return (ident or os.urandom(4)) + bytes([kind]) + encoded


class ModuleWatcher:
    """Garde l'état du module à jour : Wi-Fi et casque dans un fil (POLL_S),
    pair du relais et Bluetooth à chaque lecture. notify(kind, text) reçoit
    les changements (le relais les envoie à la calculatrice)."""

    def __init__(self, wifi=None, audio=None, relay=None, bluetooth=None, service=None, notify=None,
                 clock=time.monotonic, poll_s=POLL_S, log=None, wifi_stable_s=WIFI_STABLE_S):
        self.wifi, self.audio, self.relay, self.bluetooth, self.service = wifi, audio, relay, bluetooth, service
        self.notify = notify
        self._log = log
        # Réseau notifié : seulement après WIFI_STABLE_S sans nouveau changement
        self._network = Stable(wifi_stable_s)
        self._hotspot = Stable(wifi_stable_s)
        self._clock = clock
        self._poll_s = poll_s
        self._lock = threading.Lock()
        self._wifi_state = {}
        self._headset = None
        self.roams = 0                    # bascules de borne vues depuis le démarrage
        self._last = {}
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True, name="état du module")
        self._thread.start()

    def stop(self):
        self._stop.set()

    close = stop                      # fermé avec le relais (RelayLink.extra)

    def _run(self):
        while not self._stop.is_set():
            self.refresh_slow()
            self._stop.wait(self._poll_s)

    def refresh_slow(self):
        """Wi-Fi (num-wifi etat) et casque (bluetoothctl) : lents, dans le fil."""
        wifi_state, headset = {}, None
        if self.wifi is not None:
            try:
                wifi_state = self.wifi.status() or {}
            except Exception:
                wifi_state = {}
        if self.audio is not None:
            try:
                status = self.audio.status()
                headset = status.get("nom") if status.get("connecte") else None
            except Exception:
                headset = None
        with self._lock:
            previous = self._wifi_state
            if (wifi_state.get("mode") == "client" and previous.get("mode") == "client"
                    and wifi_state.get("reseau") == previous.get("reseau")
                    and wifi_state.get("borne") and previous.get("borne")
                    and wifi_state.get("borne") != previous.get("borne")):
                self.roams += 1           # bascule d'une borne à l'autre du même réseau
                if self._log is not None:     # silencieuse : journal seulement
                    self._log(f"Wi-Fi : autre borne de {wifi_state.get('reseau')} "
                              f"({previous.get('borne')} -> {wifi_state.get('borne')})")
            self._wifi_state, self._headset = wifi_state, headset

    def _peer(self):
        """(nom, transport, vérifié) du pair relié, ou (None, None, False)."""
        from .wireless import peer_verified
        bridge = getattr(self.service, "bridge", None)
        if bridge is not None and getattr(bridge, "connected", False):
            return bridge.peer_name, getattr(bridge.remote_link, "transport", None), peer_verified(bridge)
        peer = getattr(self.relay, "peer", None)
        if peer is not None and getattr(peer, "transport", None) != "local":
            return peer.name, getattr(peer, "transport", None), peer_verified(peer)
        return None, None, False

    def _nearby(self):
        modules = getattr(self.service, "modules", None) or {}
        seen = getattr(self.service, "modules_seen_at", None)
        return bool(modules) and seen is not None and self._clock() - seen < NEARBY_S

    def wifi_report(self) -> dict:
        """REC_WIFI (banc) : borne actuelle, borne fixée (num-wifi fixer-borne)
        et bascules comptées depuis le démarrage."""
        with self._lock:
            wifi_state = dict(self._wifi_state)
        client = wifi_state.get("mode") == "client"
        return {"reseau": wifi_state.get("reseau") if client else None,
                "borne": wifi_state.get("borne") if client else None,
                "fixee": wifi_state.get("borne_fixee") or None, "bascules": self.roams}

    def snapshot(self) -> dict:
        with self._lock:
            wifi_state, headset = dict(self._wifi_state), self._headset
        peer, transport, verified = self._peer()
        return {"wifi": wifi_state, "reseau": wifi_state.get("reseau") if wifi_state.get("mode") == "client" else None,
                "borne": wifi_state.get("borne") if wifi_state.get("mode") == "client" else None,
                "hotspot": wifi_state.get("mode") == "point d'accès", "peer": peer, "transport": transport,
                "peer_verified": verified,
                "headset": headset, "bluetooth": bool(getattr(self.bluetooth, "active", False)),
                "nearby": self._nearby()}

    def state(self):
        """(drapeaux, signal, nom du pair) pour MODULE ; envoie au passage
        les notifications des changements vus depuis la dernière lecture."""
        snap = self.snapshot()
        now = self._clock()
        # Les notifications voient le Wi-Fi stabilisé ; MODULE (icônes) l'état réel
        noticed = dict(snap, reseau=self._network.update(now, snap["reseau"]),
                       hotspot=self._hotspot.update(now, snap["hotspot"]))
        if self.notify is not None:
            for kind, text in notices_between(self._last, noticed):
                self.notify(kind, text)
        self._last = noticed
        flags, signal = compute_state(snap["wifi"], snap["bluetooth"], snap["peer"], snap["transport"],
                                      snap["nearby"], bool(snap["headset"]), snap.get("peer_verified", True))
        return flags, signal, snap["peer"] or ""


class Notifier:
    """File des notifications vers la calculatrice : chacune renvoyée chaque
    seconde jusqu'à son accusé (NOTIFY_ACK), 10 fois au plus ; 8 en attente
    au plus (les plus anciennes tombent)."""

    RETRY_S = 1.0
    TRIES = 10
    QUEUE = 8

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.pending = deque()        # [payload, prochain envoi, essais]
        self.sent = 0

    def add(self, kind: int, text: str) -> bytes:
        payload = notice_payload(kind, text)
        self.pending.append([payload, 0.0, 0])
        while len(self.pending) > self.QUEUE:
            self.pending.popleft()
        return payload

    def due(self):
        """Message à envoyer maintenant (le plus ancien en attente), ou None."""
        now = self._clock()
        while self.pending and self.pending[0][2] >= self.TRIES:
            self.pending.popleft()
        if not self.pending or now < self.pending[0][1]:
            return None
        item = self.pending[0]
        item[1] = now + self.RETRY_S
        item[2] += 1
        self.sent += 1
        return item[0]

    def acked(self, ident: bytes) -> None:
        for item in list(self.pending):
            if item[0][:4] == ident[:4]:
                self.pending.remove(item)

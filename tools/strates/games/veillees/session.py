"""Menus, transport NUM Link et cadence du jeu."""

import queue
import struct
import threading
import time
from .moteur import World, Library, Display, Keys, lib
from .reseau import Host, Guest, DIGITS

PORT = 23
OK, BACK = 768, 65536
JOBS = ("Courrier", "Sentinelle", "Astronome")
BONUS = (
    "Esquive rapide, course légère",
    "Quatre points de vie en plus",
    "Tirs longs et dons plus fréquents",
)
COLORS = ("Corail", "Safran", "Menthe", "Azur", "Lilas", "Rose", "Ivoire", "Jade")


class Party:
    def __init__(self, mtu, library=None):
        self.mtu = mtu
        self.library = library or Library()
        self.screen = Display()
        self.keys = Keys()
        self.frames = queue.Queue(1)
        self.refresh, self.end = threading.Event(), threading.Event()
        self.error = None
        self.page = "start"
        self.choice = self.slot = self.job = self.color = 0
        self.easy = False
        self.host = self.guest = self.world = None
        self.warning = ""
        self.dirty = False
        self.next_save = 0
        self.fps = 24
        self.rate = 0
        self.measure = 0

    def save(self):
        if not self.world:
            return True
        try:
            self.library.save(self.slot, self.world)
            self.next_save = time.monotonic() + 35
            self.dirty = False
            return True
        except (OSError, ValueError) as err:
            print("Veillées / sauvegarde", str(err), flush=True)
            self.next_save = time.monotonic() + 5
            self.world.note("Échec de sauvegarde. Réessaie dans Escale.")
            return False

    def release(self):
        for net in (self.guest, self.host):
            if net:
                net.stop()
                net.join(2)
        self.guest = self.host = None
        if self.world:
            self.world.close()
            self.world = None

    def close(self):
        try:
            self.save()
        finally:
            self.release()
            self.screen.close()

    def goto(self, page, choice=0):
        self.page, self.choice, self.warning = page, choice, ""
        if page == "slots":
            self.rows = self.library.slots()

    def menu(self):
        c = self.choice
        if self.page == "start":
            return (
                0,
                c,
                ["Mes voyages", "Rejoindre en Wi-Fi", "Mon personnage", "Quitter"],
            )
        if self.page == "archive":
            return (
                3,
                -1,
                [
                    "Archiver",
                    f"Conserver le voyage {self.choice + 1} en archive ?",
                    "EXE",
                    "Le numéro redevient libre.",
                ],
            )
        if self.page == "slots":
            return (
                1,
                c,
                ["Mes voyages"]
                + [f"{i + 1}  {v}" for i, v in enumerate(self.rows)]
                + [self.warning or "OK   Ouvrir     -   Archiver     Retour"],
            )
        if self.page in ("create", "style"):
            fresh = self.page == "create"
            return (
                2,
                c,
                [
                    "Nouveau voyage" if fresh else "Personnage Wi-Fi",
                    "Rôle|" + JOBS[self.job],
                    "Cape|" + COLORS[self.color],
                    "Difficulté|" + ("Douce" if self.easy else "Normale")
                    if fresh
                    else "Rejoindre le monde",
                    "Embarquer" if fresh else "Valider",
                    BONUS[self.job] if not c else "Gauche / Droite    OK pour valider",
                ],
            )
        if self.page == "connect":
            g = self.guest
            return (
                3,
                -1,
                [
                    "Wi-Fi",
                    "Code de l'hôte" if g.prompt else "Recherche et connexion...",
                    g.code.ljust(4, "-") if g.prompt else "",
                    "Même réseau Wi-Fi / 1 Pi par joueur",
                ],
            )
        if self.page == "invite":
            h = self.host
            return (
                3,
                -1,
                [
                    "Monde ouvert",
                    "Code à saisir sur les autres Pi"
                    if h.ready.is_set()
                    else "Ouverture du monde...",
                    f"{h.invite.code:04d}" if h.ready.is_set() else "",
                    "OK   Jouer       Retour   Fermer le Wi-Fi",
                ],
            )
        return 3, -1, ["Connexion", self.warning, "", "OK   Accueil"]

    def start(self):
        try:
            self.world, recovered = self.library.load(self.slot)
        except (ValueError, OSError):
            self.warning = "Fichier illisible, original conservé"
            return
        if self.world:
            self.goto("game")
            self.next_save = time.monotonic() + 35
            if recovered:
                self.world.note("Copie de secours restaurée.")
        else:
            self.goto("create")

    def connect(self):
        try:
            identity = self.library.identity()
        except (OSError, ValueError):
            self.goto("error")
            self.warning = "Profil local inaccessible."
            return
        self.guest = Guest(self.job, self.color, identity=identity)
        self.guest.start()
        self.goto("connect")

    def stop_host(self):
        if self.host:
            self.host.stop()
            self.host.join(2)
            self.host = None
            for i in range(1, 64):
                self.world.leave(i)

    def navigate(self, press):
        page = self.page
        if page == "archive":
            if press & BACK:
                self.goto("slots", self.choice)
            elif press & 512:
                try:
                    self.library.archive(self.choice)
                    self.goto("slots", self.choice)
                except OSError:
                    self.goto("slots", self.choice)
                    self.warning = "Archive impossible"
            return
        if page == "slots" and press & 2048:
            if "Libre" not in self.rows[self.choice]:
                self.goto("archive", self.choice)
            return
        if page == "connect":
            g = self.guest
            if press & BACK:
                self.release()
                self.goto("start", 1)
            elif g.state:
                self.goto("remote")
            elif g.prompt:
                for i, mask in enumerate(DIGITS):
                    if press & mask and len(g.code) < 4:
                        g.code += str(i)
            return
        if page == "invite":
            if press & BACK:
                self.stop_host()
                self.goto("game")
                self.world.note("Monde fermé aux invités.")
            elif press & OK and self.host.ready.is_set():
                self.goto("game")
                self.world.note(f"Wi-Fi / {self.host.invite.code:04d} pour 5 min")
            return
        if page == "error":
            if press & (BACK | OK):
                self.goto("start")
            return
        if press & BACK:
            if page == "start":
                self.end.set()
            elif page == "create":
                self.goto("slots", self.slot)
            else:
                self.goto("start")
            return
        if press & 192:
            self.choice = (self.choice + (1 if press & 128 else -1)) % 4
        delta = int(bool(press & 32)) - int(bool(press & 16))
        c = self.choice
        if page in ("create", "style"):
            if delta:
                if c == 0:
                    self.job = (self.job + delta) % 3
                if c == 1:
                    self.color = (self.color + delta) % 8
                if c == 2 and page == "create":
                    self.easy = not self.easy
            if press & OK:
                if c == 2 and page == "style":
                    self.connect()
                elif c < 3:
                    self.choice += 1
                elif page == "style":
                    self.goto("start", 2)
                else:
                    self.world = World(self.job, self.color, self.easy)
                    self.goto("game")
                    self.save()
            return
        if not press & OK:
            return
        if page == "slots":
            self.slot = c
            self.start()
        elif c == 0:
            self.goto("slots")
        elif c == 1:
            self.connect()
        elif c == 2:
            self.goto("style")
        else:
            self.end.set()

    def tick(self, mask, press):
        if self.guest and (self.guest.error or self.guest.bye):
            err = self.guest.error
            self.release()
            self.goto("error" if err else "start")
            self.warning = "Vérifie le code et le réseau Wi-Fi."
            if err:
                print("Veillées / invité", err, flush=True)
            return
        if self.host and self.host.error:
            print("Veillées / hôte", self.host.error, flush=True)
            self.stop_host()
            self.goto("game")
            self.world.note("Wi-Fi indisponible. Partie locale.")
        if self.page == "remote":
            self.guest.keys.put(mask, press)
            return
        if self.page == "invite":
            self.host.tick(self.world, (0, 0))
            if time.monotonic() > self.host.invite.expires:
                self.host.invite.renew()
            if time.monotonic() >= self.next_save:
                self.save()
        if self.page != "game":
            self.navigate(press)
            return
        action = (
            self.host.tick(self.world, (mask, press))
            if self.host
            else self.world.step((mask, press))
        )
        now = time.monotonic()
        if lib.v_changed(self.world.ptr) and not self.dirty:
            self.next_save = min(self.next_save, now + 2)
            self.dirty = True
        if action == 1:
            if self.save():
                self.release()
                self.goto("start")
        elif action == 2:
            if self.save():
                self.world.note(f"Voyage {self.slot + 1} enregistré.")
        elif action == 3:
            if not self.host:
                self.host = Host()
                self.host.start()
            else:
                self.host.invite.renew()
            self.goto("invite")
        elif now >= self.next_save:
            self.save()

    def draw(self, seq, full):
        if self.page == "game":
            self.screen.draw(self.world)
        elif self.page == "remote":
            note = "Reconnexion..." if self.guest.reconnecting else None
            self.screen.draw(data=self.guest.state, note=note)
        else:
            self.screen.title(*self.menu())
        return self.screen.encode(seq, self.mtu, full)

    def loop(self):
        try:
            tick = render = time.monotonic()
            seq = 0
            next_full = 0
            while not self.end.is_set():
                now = time.monotonic()
                tick = max(tick, now - 0.1)
                while tick <= now:
                    self.tick(*self.keys.take())
                    tick += 1 / 30
                if now >= render and not self.frames.full():
                    full = self.refresh.is_set() or now >= next_full
                    self.refresh.clear()
                    if full:
                        next_full = now + 3
                    start = time.monotonic()
                    data = self.draw(seq, full)
                    self.measure = 0.92 * self.measure + 0.08 * (
                        time.monotonic() - start
                    )
                    self.frames.put_nowait(data)
                    seq = (seq + 1) & 65535
                    if seq % 24 == 0:
                        if self.measure > 0.03 or 0 < self.rate < 15:
                            self.fps = max(15, self.fps - 3)
                        elif self.measure < 0.02 and self.rate >= self.fps - 1:
                            self.fps = min(24, self.fps + 1)
                    interval = 1 / self.fps if self.page in ("game", "remote") else 0.08
                    render = max(now, render + interval)
                self.end.wait(
                    0.001
                    if self.frames.full()
                    else min(0.006, max(0, min(render, tick) - time.monotonic()))
                )
        except Exception as err:
            self.error = err
        finally:
            self.end.set()
            self.close()


def play(link, session, library=None, host=None):
    """host (pisim.games.GameHost, comme pour Strates) fait tourner la boucle
    de service de pi-sim et réveille la boucle sur les octets reçus."""
    from garde import KEEPER
    kept = KEEPER.take("veillees")
    if kept is not None:
        party, worker = kept             # faux contact : même partie, image complète
        party.mtu = session.mtu
        party.refresh.set()
    else:
        party = Party(session.mtu, library)
        worker = threading.Thread(target=party.loop, name="Veillées")
        worker.start()
    session.set_fast_latest_only(PORT)
    entering = True
    start = time.monotonic()
    last_full = 0
    frames = size = 0
    try:
        while session.connected and not party.end.is_set():
            if host is not None:
                host.service()
            else:
                link.poll()
                session.tick()
            now = time.monotonic()
            while (msg := session.receive_fast()) is not None:
                port, data = msg
                if port != PORT or len(data) != 9 or data[0] != 75:
                    continue
                mask, ack, refresh, party.rate = struct.unpack_from("<IHBB", data, 1)
                if entering:
                    entering = bool(mask & OK)
                    mask &= ~OK
                party.keys.put(mask)
                if refresh and now - last_full > 0.12:
                    party.refresh.set()
                    last_full = now
            if (
                link.queued_frames <= 2
                and session.connected
                and not party.frames.empty()
            ):
                buf = party.frames.get_nowait()
                pos = 0
                while pos < len(buf):
                    n = struct.unpack_from("<H", buf, pos)[0]
                    pos += 2
                    if not session.send_fast(PORT, buf[pos : pos + n]):
                        party.refresh.set()
                        break
                    pos += n
                    size += n + 12
                frames += 1
                link.poll()
            if now - start >= 5:
                print(
                    f"Veillées | {frames / (now - start):.1f} i/s | {size / (now - start) / 1000:.1f} ko/s | calcul {party.measure * 1000:.2f} ms | écran {party.rate} i/s",
                    flush=True,
                )
                start = now
                frames = size = 0
            if host is not None:
                host.wait(0.004 if party.frames.empty() else 0.0008)
            else:
                time.sleep(0.0008)
    finally:
        if (not session.connected and not party.end.is_set()
                and party.page in ("game", "remote", "invite")):
            # Calculatrice décrochée en pleine partie : gardée KEEP_S secondes
            KEEPER.keep("veillees", party, worker, party.end.set)
        else:
            party.end.set()
            worker.join()
    if party.error:
        raise party.error

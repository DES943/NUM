#!/usr/bin/env python3
"""NUM Link, affichage local et partie. Fonctionne seul ou dans le service pi-sim."""
import argparse
import os
from pathlib import Path
import queue
import struct
import sys
import threading
import time
import traceback

ROOT = Path(__file__).resolve().parent
DEFAULT_NUM = ROOT.parents[1] if (ROOT.parent / "pi-sim" / "pisim").is_dir() else ROOT.parent / "NUM"
NUM = Path(os.environ.get("NUM_ROOT", DEFAULT_NUM))
sys.path.insert(0, str(NUM / "tools" / "pi-sim"))
import zlib
from native import Engine, packets, LIMIT
from worlds import worlds, describe, new_seed, LEVELS
from controls import Controls, EDITABLE
from coop import Network, Keys, DIGITS
from pisim.__main__ import _open

PORT = 23


def config(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--link", choices=["tcp","usb","bulk"], default="usb")
    cli.add_argument("--port", type=int, default=5555, help="simulateur local")
    cli.add_argument("--seed", type=int, default=71203)
    cli.add_argument("--data", type=Path, default=ROOT / "saves")
    cli.add_argument("--fps", type=int, choices=range(15,31), default=20)
    cli.add_argument("--radius", type=int, choices=range(16,49), default=33)
    cli.add_argument("--volatile", action="store_true")
    cli.add_argument("--rotation",action="store_true",help="Essai continu sans sauvegarde")
    startup = cli.add_mutually_exclusive_group()
    startup.add_argument("--veillees", action="store_true", help="Ouvrir directement Veillées")
    startup.add_argument("--solo", action="store_true")
    startup.add_argument("--host", action="store_true")
    startup.add_argument("--join", metavar="NOM_OU_IP")
    args = cli.parse_args(argv)
    if args.rotation:
        args.volatile = args.solo = True
    return args


class Party:
    def __init__(self, opt, mtu):
        self.opt, self.mtu = opt, mtu
        self.refresh, self.finished = threading.Event(), threading.Event()
        self.refresh.set()
        self.keys = Keys()
        self.frames = queue.Queue(maxsize=1)
        self.network = None
        self.choice = 0
        self.mode = "menu"
        self.path = opt.data / ("monde-" + str(opt.seed) + ".strates")
        self.error = None
        self.display_fps = 0
        self.game = None
        self.guest = False
        self.save_allowed = False
        self.measure = 0

        self.controls = Controls(opt.data / "commandes.json")
        self.capture = self.hosting = False
        self.warning = ""
        self.ignore = 0

    def reset_engine(self, seed):
        if self.game:
            self.game.close()
        self.game = Engine(seed)
        self.game.labels(self.controls.names())
        self.guest = False
        self.save_allowed = False

    def load(self, world=None):
        seed = self.opt.seed if world is None else world.seed
        self.path = self.opt.data / f"monde-{seed}.strates" if world is None else world.path
        self.reset_engine(seed)
        if not self.opt.volatile and self.path.exists():
            if self.path.stat().st_size > LIMIT:
                raise ValueError("Sauvegarde trop grande")
            data = self.path.read_bytes()
            self.game.restore(data, True)
            if describe(self.path).title.split("|")[-1].startswith("Ancien"):
                backup = self.path.with_suffix(".strates.v3")
                if not backup.exists():
                    with backup.open("xb") as f:
                        f.write(data)
        self.save_allowed = True

    def save(self):
        if self.opt.volatile or self.guest or not self.save_allowed:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("wb") as file:
            file.write(self.game.snapshot())
            file.flush()
            os.fsync(file.fileno())
        tmp.replace(self.path)

    def start_network(self, host):
        self.guest = not host
        self.network = Network(self.game, host, self.opt.data, self.opt.join or "")
        self.mode = "connect"
        self.network.start()

    def leave(self):
        if self.network:
            self.network.stop()
            self.network.join()
            self.network = None
        self.save()
        self.save_allowed = self.guest = False
        self.goto("menu")

    def goto(self, page, choice=0):
        self.mode, self.choice = page, choice
        self.capture = False
        self.warning = ""
        self.refresh.set()
        if page == "worlds":
            self.worlds = worlds(self.opt.data)
        if page == "create":
            self.creative = False
            self.level = 1
            self.seed = new_seed(self.opt.data)

    def lobby(self):
        if self.mode == "play":
            return None
        if self.mode == "connect":
            n = self.network
            return (-1, n.status, n.code.ljust(4, "-") if n.prompt else n.code)
        if self.mode == "error":
            return (-1, "Liaison interrompue / reessaie", "")
        if self.mode == "invalid":
            return (-1, "Monde illisible / fichier conserve", "")
        title, subtitle = "STRATES", "LES SEPT PILIERS"
        footer = "Haut / Bas    OK  Valider    Retour"
        if self.mode == "menu":
            rows = ["Mes mondes", "Nouveau monde", "Heberger en Wi-Fi", "Rejoindre en Wi-Fi",
                    "Commandes", "Quitter le jeu"]
        elif self.mode == "pause":
            title, subtitle = "Pause", self.path.stem.replace("-", " ")
            rows = ["Reprendre", "Commandes", "Sauvegarder et quitter"]
        elif self.mode == "worlds":
            title = "Heberger" if self.hosting else "Mes mondes"
            subtitle = f"{len(self.worlds)} sauvegarde{'s' if len(self.worlds) != 1 else ''}   /   J = jour"
            rows = [w.title for w in self.worlds] + ["+ Nouveau monde"]
            footer = "Gauche / Droite  Pages    OK  Ouvrir"
        elif self.mode == "create":
            title = "Nouveau monde"
            subtitle = "Wi-Fi  /  2 joueurs" if self.hosting else "Solo  /  384 x 384"
            if self.creative:
                subtitle += "\nVol libre et blocs illimites\nInventaire pour ouvrir le catalogue"
            else:
                effects = ("Faim lente et attaques reduites", "Faim et attaques normales",
                           "Faim rapide et attaques renforcees")
                subtitle += "\nDepart avec un sac vide\n" + effects[self.level]
            rows = ["Mode|" + ("Creatif" if self.creative else "Survie"),
                    "Difficulte|" + ("Invulnerable" if self.creative else LEVELS[self.level]),
                    "Nouvelle graine|" + str(self.seed),
                    "Creer et heberger" if self.hosting else "Creer et jouer"]
            footer = "Gauche / Droite  Modifier    OK  Valider"
        elif self.mode == "settings":
            title = "Commandes"
            subtitle = "Appuie sur une touche" if self.capture else "OK  Modifier   /   Retour  Fermer"
            rows = self.controls.rows()
            footer = "Retour  Annuler" if self.capture else "Gauche / Droite  Changer de page"
        else:
            raise RuntimeError(self.mode)
        self.row_count = len(rows)
        first = self.choice // 6 * 6
        if self.row_count > 6 and not self.capture:
            subtitle += f"  {first//6+1}/{(len(rows)+5)//6}"
        return (self.choice % 6, "\n".join([title, subtitle] + rows[first:first+6]), self.warning or footer)

    def options(self, origin):
        self.previous = (origin, self.choice)
        self.goto("settings")

    def open_selected(self, world=None):
        try:
            if world:
                if not world.valid or not world.path.is_file():
                    raise ValueError()
                self.load(world)
            else:
                self.path = self.opt.data / f"monde-{self.seed}.strates"
                if self.path.exists():
                    self.seed = new_seed(self.opt.data)
                    self.warning = "Graine prise / nouvelle graine choisie"
                    return
                self.reset_engine(self.seed)
                self.game.rules(self.level)
                if self.creative:
                    self.game.freeplay()
                self.save_allowed = True
                self.save()
        except (ValueError, OSError, zlib.error):
            self.save_allowed = False
            self.goto("invalid")
            return
        if self.hosting:
            self.start_network(True)
        else:
            self.goto("play")

    def bind(self, *args):
        try:
            self.controls.set(*args)
            self.game.labels(self.controls.names())
            self.warning = "Commandes enregistrees"
        except OSError:
            self.warning = "Ecriture impossible"
        self.capture = False

    def navigate(self, press):
        if not press:
            return
        mode = self.mode
        confirm = press & (256 | 512)
        back = press & 65536
        if self.capture:
            if back:
                self.capture = False
            elif press.bit_count() == 1:
                self.bind(EDITABLE[self.choice], press.bit_length()-1)
            return
        if back:
            if mode == "settings":
                self.goto(*self.previous)
            elif mode == "pause":
                self.leave()        # Retour sur la pause : sauvegarder et quitter
            elif mode == "menu":
                self.finished.set()
            elif (mode == "create" and self.hosting) or mode == "invalid":
                self.goto("worlds")
            else:
                self.goto("menu")
            return
        self.warning = ""
        self.lobby()
        if press & 192:
            self.choice = (self.choice + (1 if press & 128 else -1)) % self.row_count
            if mode == "create" and self.creative and self.choice == 1:
                self.choice = 2 if press & 128 else 0
            return
        side = bool(press & 32) - bool(press & 16)
        if side and self.row_count > 6:
            self.choice = 6 * ((self.choice//6 + side) % ((self.row_count+5)//6))
            return
        i = self.choice
        if mode == "create":
            if not (side or confirm):
                return
            if i == 0:
                self.creative = not self.creative
            elif i == 1:
                self.level = (self.level+(side or 1)) % 3
            elif i == 2:
                self.seed = new_seed(self.opt.data)
            elif confirm:
                self.open_selected()
            return
        if not confirm:
            return
        if mode == "menu":
            self.hosting = i == 2
            if i in (0, 2):
                self.goto("worlds")
            elif i == 1:
                self.goto("create")
            elif i == 3:
                self.save_allowed = False
                self.start_network(False)
            elif i == 4:
                self.options(mode)
            else:
                self.finished.set()
        elif mode == "worlds":
            if i == len(self.worlds):
                self.goto("create")
            else:
                self.open_selected(self.worlds[i])
        elif mode == "pause":
            if i == 0:
                self.goto("play")
            elif i == 1:
                self.options(mode)
            else:
                self.leave()
        elif mode == "settings":
            if i == len(EDITABLE):
                self.bind()
            else:
                self.capture = True

    def update(self, mask, press):
        net = self.network
        if net and net.reconnecting and self.game and time.monotonic() >= getattr(self, "said", 0):
            # Coupure courte : la partie continue, l'autre joueur est figé
            text = "Hote : reconnexion..." if self.guest else "Joueur 2 : reconnexion..."
            self.game.say(int(self.guest), text, 45)
            self.said = time.monotonic() + 1
        if net and net.error and self.mode != "error":
            print("Wi-Fi", net.error, flush=True)
            self.mode = "error"
        if self.mode in ("connect", "error"):
            if press & 65536:
                self.leave()
            elif self.mode == "connect":
                if net.ready.is_set():
                    self.goto("play")
                elif net.prompt:
                    for i, key in enumerate(DIGITS):
                        if press & key and len(net.code) < 4:
                            net.code += str(i)
            return
        if self.mode != "play":
            self.navigate(press)
            if self.mode == "play":
                self.ignore = mask
            return
        self.ignore &= mask
        mask, press = self.controls.translate(mask & ~self.ignore), self.controls.translate(press)
        if press & 65536 and self.game.mode(self.guest) == 0:
            if net:
                self.leave()
            else:
                self.goto("pause")
            return
        if self.guest:
            net.local.update(mask, press)
        else:
            b, bp = net.remote.take() if net else (0, 0)
            self.game.step(32 if self.opt.rotation else mask, b, net is not None, press, bp)

    def loop(self):
        try:
            if self.opt.solo or self.opt.host:
                self.load()
            else:
                self.reset_engine(self.opt.seed)
            if self.opt.solo:
                self.mode = "play"
            elif self.opt.host or self.opt.join:
                self.start_network(self.opt.host)
            step = render = time.monotonic()
            save = step+45
            seq = 0
            radius = self.opt.radius
            while not self.finished.is_set():
                now = time.monotonic()
                # Fixed physics, bounded catch-up. Do not accumulate stale frames.
                step = max(step, now-.1)
                while step <= now:
                    self.update(*self.keys.take())
                    step += 1/30
                if now >= save and self.mode=="play":
                    self.save()
                    save = now+45
                if now >= render and not self.frames.full():
                    lobby = self.lobby()
                    full = self.refresh.is_set() or seq % (3*self.opt.fps) == 0
                    self.refresh.clear()
                    start = time.monotonic()
                    data = self.game.frame(int(self.guest),seq,self.mtu,full,radius,lobby)
                    elapsed = time.monotonic()-start
                    self.measure = self.measure*.9+elapsed*.1
                    if seq % 10 == 9:
                        if self.measure>.040 or 0 < self.display_fps < 15:
                            radius = max(16,radius-3)
                        elif self.measure<.025 and self.display_fps>=18:
                            radius = min(self.opt.radius,radius+1)
                    self.frames.put_nowait(data)
                    seq = (seq+1)&65535
                    render = max(render+1/self.opt.fps,now)
                self.finished.wait(.001 if self.frames.full() else min(.006,max(0,min(render,step)-time.monotonic())))
        except Exception as err:
            self.error = err
            traceback.print_exc()
        finally:
            self.finished.set()
            if self.network:
                self.network.stop()
                self.network.join()
            if self.game:
                try:
                    if self.save_allowed:
                        self.save()
                finally:
                    self.game.close()


def serve(link, session, opt, host=None):
    from garde import KEEPER
    kept = KEEPER.take("strates")
    if kept is not None:
        party, worker = kept             # faux contact : même partie, image complète
        party.mtu = session.mtu
        party.refresh.set()
    else:
        party = Party(opt, session.mtu)
        worker = threading.Thread(target=party.loop, name="Strates")
        worker.start()
    session.set_fast_latest_only(PORT)
    start = last_key = time.monotonic()
    size = frames = 0
    received = []
    warmup = start+1.5
    entering = True
    try:
        while session.connected and not party.finished.is_set():
            if host is not None:
                host.service()          # boucle de service de pi-sim (MODULE, port 6…)
            else:
                link.poll()
                session.tick()
            now = time.monotonic()
            while (msg := session.receive_fast()) is not None:
                port, data = msg
                if port != PORT or len(data)!=9 or data[0]!=75:
                    continue
                mask, ack, refresh, rate = struct.unpack_from("<IHBB",data,1)
                if entering:
                    entering = bool(mask & 768)
                    mask &= ~768
                party.keys.update(mask)
                if refresh:
                    party.refresh.set()
                if now-last_key>.95:
                    if now > warmup:
                        received.append(rate)
                    party.display_fps = rate
                    last_key = now
            if link.queued_frames <= 2 and session.connected and not party.frames.empty():
                data = party.frames.get_nowait()
                for packet in packets(data):
                    if not session.send_fast(PORT,packet):
                        party.refresh.set()
                        break
                    size += len(packet)+12
                frames += 1
                link.poll()
            if now-start>=5:
                print(f"Strates | {frames/(now-start):.1f} i/s envoyees | "
                      f"{size/(now-start)/1000:.0f} ko/s | calcul {party.measure*1000:.1f} ms | "
                      f"ecran {party.display_fps} i/s, min releve {min(received,default=0)}",flush=True)
                start=now
                frames=size=0
                received.clear()
            time.sleep(.0007)
    finally:
        if (not session.connected and not party.finished.is_set()
                and (party.mode in ("play", "pause") or party.network)):
            # Calculatrice décrochée en pleine partie : gardée KEEP_S secondes
            KEEPER.keep("strates", party, worker, party.finished.set)
        else:
            party.finished.set()
            worker.join()
    if party.error:
        raise party.error


def main():
    opt = config()
    link, session = _open(opt.link, "127.0.0.1", opt.port)
    if os.environ.get("STRATES_READY_FD"):
        with os.fdopen(int(os.environ.pop("STRATES_READY_FD")),"wb") as fd:
            fd.write(b"1")
    try:
        while True:
            link.poll()
            session.tick()
            if session.connected and session.remote_hello.name in ("NUM Jeux","NUM Strates"):
                if opt.veillees:
                    from games.veillees.session import play
                    play(link, session)
                    opt.veillees = False
                elif session.remote_hello.name=="NUM Jeux" and not (opt.solo or opt.rotation or opt.host or opt.join):
                    from catalogue import serve_catalogue
                    serve_catalogue(link,session)
                else:
                    serve(link,session,opt)
            time.sleep(.002)
    except KeyboardInterrupt:
        pass
    finally:
        session.close()
        link.close()


if __name__=="__main__":
    main()

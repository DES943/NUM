"""Catalogue local des jeux NUM Link installés par le propriétaire du Pi."""
import inspect
import json
import runpy
import struct
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

GAMES = Path(__file__).resolve().parent / "games"
PORT = 23
BACK = 65536          # touche Retour dans le masque K
QUIT = b"Q"           # rend la main à la calculatrice (apps/strates/wire.h)


def installed():
    entries = []
    for path in GAMES.glob("*/game.json"):
        try:
            manifest = json.loads(path.read_text())
            title = manifest["title"]
            if manifest["api"] == 1 and isinstance(title, str) and title.strip() and (path.parent/"game.py").is_file():
                entries.append((title.strip(), path.parent/"game.py"))
        except (ValueError, KeyError, TypeError, OSError):
            continue
    return sorted(entries)


def screen(entries, selected, status, seq, mtu):
    image = Image.new("1", (320,240))
    draw = ImageDraw.Draw(image)
    draw.text((12,10), "Jeux du Raspberry Pi", 1, font=ImageFont.load_default(size=20))
    for row,(title,_) in enumerate(entries[selected//6*6: selected//6*6+6]):
        active = row == selected%6
        y = 44+row*25
        if active:
            draw.rectangle((8,y,311,y+22), fill=1)
        draw.text((16,y+3),title[:38],int(not active),font=ImageFont.load_default(size=14))
    draw.text((12,211),status or ("Haut / Bas : choisir     OK : jouer" if entries else "Aucun jeu installe"),1)
    groups = [bytearray()]
    for idx in range(150):
        x,y = idx%10*32, idx//10*16
        tile = image.crop((x,y,x+32,y+16))
        lo,hi = tile.getextrema()
        if lo==hi:
            payload = struct.pack("<BBH",idx,0,0xdeff if hi else 0x1064)
        else:
            raw = tile.tobytes().translate(REVERSE)
            payload = struct.pack("<BBHH",idx,1,0x1064,0xdeff)+raw
        if len(groups[-1])+len(payload)+5>mtu:
            groups.append(bytearray())
        groups[-1].extend(payload)
    return [struct.pack("<cHBB",b"S",seq,i,len(groups))+g for i,g in enumerate(groups)]


REVERSE = bytes(int(f"{n:08b}"[::-1],2) for n in range(256))


class _BareHost:
    """Hôte minimal hors de pi-sim library (strates.py main, tests)."""

    def __init__(self, link, session):
        self.link, self.session = link, session

    def service(self):
        self.link.poll()
        self.session.tick()

    def wait(self, timeout):
        wait = getattr(self.link, "wait_input", None)
        if callable(wait):
            wait(max(0.0, min(timeout, 0.05)))
        else:
            time.sleep(min(max(0.0, timeout), 0.002))


def _play(game, link, session, host):
    """game.py api 1 : play(link, session) ; play(link, session, host=…) s'il le prend."""
    play = runpy.run_path(str(game))["play"]
    try:
        takes_host = "host" in inspect.signature(play).parameters
    except (TypeError, ValueError):
        takes_host = False
    return play(link, session, host=host) if takes_host else play(link, session)


def _pending_game(entries):
    """game.py d'une partie gardée (garde.KEEPER) encore à reprendre."""
    try:
        from garde import KEEPER
    except ImportError:
        return None
    name = KEEPER.pending()
    return next((path for _, path in entries if path.parent.name == name), None)


def serve_catalogue(link, session, host=None):
    """Catalogue jusqu'à la déconnexion. host (pisim.games.GameHost) fait
    tourner la boucle de service de pi-sim (MODULE, notifications, port 6)
    et attend les octets de la calculatrice au lieu de tourner toutes les 2 ms."""
    host = host or _BareHost(link, session)
    selected = seq = old = 0
    deadline = 0
    entries = installed()
    status = ""
    waiting_for_ack = True
    quitting = False
    print(f"Jeux du Pi : catalogue de {len(entries)} jeu(x)", flush=True)
    resume = _pending_game(entries)
    if resume is not None and session.connected:
        # Partie gardée après un faux contact : rouverte directement
        try:
            _play(resume, link, session, host)
        except Exception as err:
            print("Jeu interrompu", repr(err), flush=True)
            status = "Erreur de lancement"
        old = 0xFFFFFFFF
    while session.connected:
        host.service()
        while (msg := session.receive_fast()) is not None:
            port,data = msg
            if port!=PORT or len(data)!=9 or data[0]!=75:
                continue
            keys, ack, refresh = struct.unpack_from("<IHB", data, 1)
            if waiting_for_ack and seq and not refresh and ack == seq - 1:
                print(f"Jeux du Pi : catalogue affiché, image {ack} confirmée", flush=True)
                waiting_for_ack = False
            pressed,old = keys & ~old,keys
            if pressed & BACK:
                # Retour sur le catalogue : la calculatrice revient au menu du Labo
                print("Jeux du Pi : retour au menu de la calculatrice", flush=True)
                quitting = True
                deadline = 0
                continue
            if entries and pressed & 192:
                selected=(selected+(1 if pressed & 128 else -1))%len(entries)
                deadline=0
            if entries and pressed & 768:
                try:
                    _play(entries[selected][1], link, session, host)
                    status=""
                    # Touches encore enfoncées en sortant du jeu (Retour) :
                    # attendre qu'elles soient relâchées
                    old = 0xFFFFFFFF
                    waiting_for_ack = True
                except Exception as err:
                    print("Jeu interrompu",repr(err),flush=True)
                    status="Erreur de lancement"
                deadline=0
        if quitting and time.monotonic()>=deadline and session.connected:
            session.send_fast(PORT, QUIT)
            deadline=time.monotonic()+.2
        elif time.monotonic()>=deadline and session.connected and link.queued_frames<=2:
            entries=installed()
            selected=min(selected,max(0,len(entries)-1))
            for packet in screen(entries,selected,status,seq,session.mtu):
                session.send_fast(PORT,packet)
            seq=(seq+1)&65535
            deadline=time.monotonic()+.65
        # Réveil sur les octets reçus, ou à la prochaine image du catalogue
        # (la file USB pleine : réessayer bientôt)
        host.wait(.005 if link.queued_frames>2 else deadline-time.monotonic())

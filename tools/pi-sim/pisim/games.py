"""Jeux du Pi : la session « NUM Jeux » (apps/strates) ouvre le catalogue des
jeux installés dans ~/NUM-jeux (deploy-pi.sh), à la place du catalogue vidéo.

Point d'entrée appelé par library.Server.serve, comme _pong_opponent pour
Pong : aucun service à remplacer, aucune surcharge systemd. Pendant une partie,
le jeu fait tourner la boucle de service de pi-sim (GameHost.service) : trames
MODULE, notifications, service Sans-fil du port 6 et miniatures en attente
continuent comme ailleurs.

Dossier des jeux, dans l'ordre : $PISIM_JEUX, ~/NUM-jeux, puis tools/strates
du dépôt (Mac, simulateur). Le dossier contient catalogue.py (serve_catalogue),
le moteur (strates.py, build/strates.so) et games/*/game.json + game.py.
"""
import importlib
import importlib.util
import inspect
import os
import sys
import time
from pathlib import Path

GAMES_HELLO_NAMES = ("NUM Jeux", "NUM Strates")   # Strates : nom de l'ancienne app
SERVICE_PERIOD = 0.05     # au plus 50 ms sans servir la session (PING, MODULE…)


def games_dir():
    """Dossier des jeux, ou None s'il n'y en a pas."""
    candidates = []
    if os.environ.get("PISIM_JEUX"):
        candidates.append(Path(os.environ["PISIM_JEUX"]).expanduser())
    candidates.append(Path.home() / "NUM-jeux")
    candidates.append(Path(__file__).resolve().parents[2] / "strates")
    for path in candidates:
        if (path / "catalogue.py").is_file():
            return path
    return None


def is_games_session(session) -> bool:
    remote = getattr(session, "remote_hello", None)
    return remote is not None and remote.name in GAMES_HELLO_NAMES


def wait_input(link, timeout: float) -> None:
    """Attendre des octets de la calculatrice, au plus timeout, sans tourner à
    vide (UsbHostLink.wait_input, TcpLink.wait_input). Une liaison qui ne sait
    pas attendre : une courte pause."""
    timeout = max(0.0, min(timeout, SERVICE_PERIOD))
    wait = getattr(link, "wait_input", None)
    if callable(wait):
        wait(timeout)
    else:
        time.sleep(min(timeout, 0.002))


class GameHost:
    """Ce que pi-sim prête à un jeu : la boucle de service et l'attente."""

    def __init__(self, server):
        self.server = server
        self.link, self.session, self.log = server.link, server.session, server.log

    def service(self) -> None:
        self.server._service()
        self.server._flush_outbox()

    def wait(self, timeout: float) -> None:
        wait_input(self.link, timeout)


def _load_catalogue(root: Path):
    """catalogue.py du dossier des jeux ; ses voisins (strates, native…)
    s'importent depuis ce dossier."""
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    path = (root / "catalogue.py").resolve()
    module = sys.modules.get("catalogue")
    if module is not None and Path(getattr(module, "__file__", "")).resolve() == path:
        return module
    spec = importlib.util.spec_from_file_location("catalogue", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["catalogue"] = module
    spec.loader.exec_module(module)
    return module


def accepts_host(function) -> bool:
    try:
        return "host" in inspect.signature(function).parameters
    except (TypeError, ValueError):
        return False


def serve(server) -> bool:
    """La partie de jeux d'une session « NUM Jeux », jusqu'à la déconnexion."""
    host = GameHost(server)
    root = games_dir()
    if root is None:
        server.log("Jeux du Pi : aucun dossier de jeux (~/NUM-jeux) ; installer avec deploy-pi.sh")
        while server.session.connected:        # l'écran d'attente reste affiché
            host.service()
            host.wait(SERVICE_PERIOD)
        return True
    if server.precalc:
        server.precalc.pause()
    server.link.always_active = True            # interroger vite pendant la partie
    try:
        catalogue = _load_catalogue(root)
        server.log(f"Jeux du Pi : catalogue de {root}")
        catalogue.serve_catalogue(server.link, server.session, host=host)
    except Exception as error:                   # un jeu cassé ne fait pas tomber pi-sim
        server.log(f"Jeux du Pi : {error!r}")
        while server.session.connected:
            host.service()
            host.wait(SERVICE_PERIOD)
    finally:
        server.link.always_active = False
        if server.precalc:
            server.precalc.resume()
    return True

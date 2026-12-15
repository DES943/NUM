"""Serveur LAN autonome. La partie survit aux départs de tous les joueurs."""

import argparse
import fcntl
import signal
import threading
import time
from .moteur import Library, SAVES, lib
from .reseau import Host


def serve(path, slot, stop, host=None):
    """Le serveur utilise ses propres fichiers et ne réserve aucun câble USB."""
    from .moteur import World

    path.mkdir(parents=True, exist_ok=True)
    with (path / f"monde-{slot}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        library = Library(path)
        world, recovered = library.load(slot)
        if world is None:
            world = World()
            library.save(slot, world)
        if recovered:
            print("Partie restaurée depuis le secours", flush=True)
        # L'emplacement zéro appartient au serveur, sans avatar dans le monde.
        world.leave(0)
        host = host or Host()
        host.start()
        try:
            if not host.ready.wait(6):
                raise RuntimeError(host.error or "Réseau indisponible")
            next_save = tick = time.monotonic()
            code = None
            while not stop.is_set():
                if host.error:
                    raise RuntimeError(host.error)
                now = time.monotonic()
                if now > host.invite.expires:
                    host.invite.renew()
                if code != host.invite.code:
                    code = host.invite.code
                    print(
                        f"Veillées / monde {slot + 1} / invitation pour 5 min   {code:04d}",
                        flush=True,
                    )
                host.tick(world, (0, 0))
                if lib.v_changed(world.ptr):
                    next_save = min(next_save, now + 2)
                if now >= next_save:
                    library.save(slot, world)
                    next_save = now + 35
                tick = max(now - 0.05, tick + 1 / 30)
                stop.wait(max(0, tick - time.monotonic()))
        finally:
            host.stop()
            host.join(3)
            try:
                library.save(slot, world)
            finally:
                world.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--monde", type=int, choices=range(1, 5), default=1)
    args = parser.parse_args()
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    serve(SAVES / "serveur", args.monde - 1, stop)


if __name__ == "__main__":
    main()

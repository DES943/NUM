"""Banc volontaire sur boucle locale. Exécuter depuis tools/strates."""

import argparse
import time
from games.veillees.moteur import World, Display
from games.veillees.reseau import Host, Guest


def measure(n):
    w = World()
    screen = Display()
    server = Host("127.0.0.1", 0, False)
    clients = []
    server.start()
    try:
        if not server.ready.wait(4):
            raise RuntimeError(server.error)
        start = time.monotonic()
        tick = start
        opened = 0
        baseline = None
        while time.monotonic() - start < 70:
            if len(clients) < n and time.monotonic() - start > 0.15 * len(clients):
                i = len(clients)
                c = Guest(i % 3, i % 8, ("127.0.0.1", server.port))
                c.code = f"{server.invite.code:04d}"
                clients.append(c)
                c.start()
            for i, c in enumerate(clients):
                if c.error:
                    raise RuntimeError(c.error)
                if c.frames >= 2 and not hasattr(c, "playing"):
                    c.keys.put(0, 256)
                    c.playing = True
                elif c.frames > 3:
                    c.keys.put((16, 32, 64, 128)[(i + int(tick)) % 4])
            server.tick(w, (0, 0))
            if len(clients) == n and all(c.frames > 5 for c in clients):
                if baseline is None:
                    opened = time.monotonic()
                    baseline = [c.frames for c in clients]
                elif time.monotonic() - opened >= 5:
                    elapsed = time.monotonic() - opened
                    rates = [
                        (c.frames - base) / elapsed
                        for c, base in zip(clients, baseline)
                    ]
                    for c in clients:
                        screen.draw(data=c.state)
                    print(
                        f"{n + 1} participants, {len(set(c.state for c in clients))} vues clientes distinctes"
                    )
                    print(
                        f"États/s reçus par client, moyenne {sum(rates) / n:.1f}, min {min(rates):.1f}"
                    )
                    return
            tick = max(time.monotonic() - 0.05, tick + 1 / 30)
            time.sleep(max(0, tick - time.monotonic()))
        raise TimeoutError("Délai de connexion dépassé")
    finally:
        server.stop()
        for c in clients:
            c.stop()
        for c in clients:
            c.join(2)
        server.join(3)
        w.close()
        screen.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--invites", type=int, choices=range(1, 64), default=15)
    measure(cli.parse_args().invites)

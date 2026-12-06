"""pi-sim : python -m pisim {tcp,usb,bench} [--echo] [--say TEXTE]

tcp : avec le simulateur (pi-sim écoute, le simulateur se connecte).
usb : avec la vraie calculatrice branchée en USB (app Discussion ouverte).
bench : mesure la latence et le débit de la liaison (USB par défaut).

Console de chat : chaque ligne tapée part sur le canal 2 (port chat). Les
messages reçus s'affichent. Commandes : /quit.
"""

import argparse
import queue
import sys
import threading
import time

from .link_tcp import DEFAULT_HOST, DEFAULT_PORT, TcpServerLink
from .link_usb import UsbHostLink
from . import bench
from .session import PORT_CHAT, Session


def _log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def _read_stdin(lines: "queue.Queue") -> None:
    for line in sys.stdin:
        lines.put(line.rstrip("\n"))
    lines.put(None)


def run_bench(args) -> int:
    link = None
    session = Session(send_bytes=lambda data: link.send(data),
                      close_link=lambda: link.close_client(), log=_log)
    if args.link == "tcp":
        link = TcpServerLink(session, args.host, args.port, log=_log)
        _log(f"pi-sim écoute sur {link.address[0]}:{link.address[1]} "
             "(lancer le simulateur et ouvrir Discussion)")
    else:
        link = UsbHostLink(session, log=_log)
        _log("pi-sim cherche la calculatrice en USB (ouvrir Discussion)")
    try:
        return bench.run(link, session, _log, pings=args.pings, duration=args.duration)
    except KeyboardInterrupt:
        return 1
    finally:
        session.close()
        link.close()


def run(args) -> int:
    link = None
    session = Session(send_bytes=lambda data: link.send(data),
                      close_link=lambda: link.close_client(), log=_log)
    if args.link == "tcp":
        link = TcpServerLink(session, args.host, args.port, log=_log)
        _log(f"pi-sim écoute sur {link.address[0]}:{link.address[1]} "
             "(lancer le simulateur et ouvrir Discussion)")
    else:
        link = UsbHostLink(session, log=_log)
        _log("pi-sim cherche la calculatrice en USB")

    lines = queue.Queue()
    if not args.no_input:
        threading.Thread(target=_read_stdin, args=(lines,), daemon=True).start()
    pending_say = list(args.say or [])
    deadline = time.monotonic() + args.duration if args.duration else None

    try:
        while deadline is None or time.monotonic() < deadline:
            link.poll()
            session.tick()
            if session.connected and pending_say:
                if session.send_chat(pending_say[0]):
                    _log(f"moi : {pending_say.pop(0)}")
            while True:
                message = session.receive_normal()
                if message is None:
                    break
                port, data = message
                text = data.decode("utf-8", errors="replace")
                if port == PORT_CHAT:
                    _log(f"calculatrice : {text}")
                    if args.echo:
                        session.send_chat(f"Echo: {text}")
                else:
                    _log(f"port {port} : {data!r}")
            while session.failed:
                port, data = session.failed.popleft()
                _log(f"non remis (port {port}) : "
                     f"{data.decode('utf-8', errors='replace')}")
            try:
                line = lines.get_nowait()
            except queue.Empty:
                line = ""
            if line is None or line == "/quit":
                break
            if line:
                if not session.connected:
                    _log("pas connecté : message non envoyé")
                elif not session.send_chat(line):
                    _log("file d'envoi pleine : message non envoyé")
            time.sleep(0.002)
    except KeyboardInterrupt:
        pass
    session.close()
    link.close()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="pisim", description=__doc__.splitlines()[0])
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--echo", action="store_true", help="répondre « Echo: … » à chaque message")
    common.add_argument("--say", action="append", help="message à envoyer dès la connexion (répétable)")
    common.add_argument("--no-input", action="store_true", help="ne pas lire le clavier")
    common.add_argument("--duration", type=float, help="s'arrêter après N secondes")
    sub = parser.add_subparsers(dest="command", required=True)
    tcp = sub.add_parser("tcp", parents=[common], help="avec le simulateur, en TCP")
    tcp.add_argument("--host", default=DEFAULT_HOST)
    tcp.add_argument("--port", type=int, default=DEFAULT_PORT)
    sub.add_parser("usb", parents=[common], help="avec la vraie calculatrice, en USB")
    measure = sub.add_parser("bench", help="mesurer latence et débit de la liaison")
    measure.add_argument("--link", choices=["usb", "tcp"], default="usb",
                         help="usb (vraie calculatrice, par défaut) ou tcp (simulateur)")
    measure.add_argument("--pings", type=int, default=100, help="nombre de PING (100)")
    measure.add_argument("--duration", type=float, default=10.0,
                         help="durée de chaque mesure de débit, en s (10)")
    measure.add_argument("--host", default=DEFAULT_HOST)
    measure.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    if args.command == "bench":
        return run_bench(args)
    args.link = args.command
    return run(args)


if __name__ == "__main__":
    sys.exit(main())

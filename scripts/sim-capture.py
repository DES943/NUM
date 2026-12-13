#!/usr/bin/env python3
"""Capture d'écran du simulateur après une suite de touches (sans fenêtre).

    scripts/sim-capture.py docs/captures/labo-code.png Settings Down*3 OK ...

Chaque touche est un nom de Ion::Keyboard::Key (OK, Back, Home, Up, Down,
Left, Right, Backspace, Zero…Nine, EXE…), éventuellement suivi de *N pour la
répéter. Les touches sont écrites dans un fichier d'état .nws rejoué par
--load-state-file ; à la fin, le simulateur enregistre l'écran dans le PNG
donné (variable NUM_SCREENSHOT, ion/src/simulator/shared/events_platform.cpp).
Les minuteries n'ont pas le temps de tourner : l'écran est celui qui suit la
dernière touche."""

import argparse
import os
import platform
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

KEYS = {
    "Left": 0, "Up": 1, "Down": 2, "Right": 3, "OK": 4, "Back": 5, "Home": 6, "OnOff": 7,
    "Shift": 12, "Alpha": 13, "XNT": 14, "Var": 15, "Toolbox": 16, "Backspace": 17,
    "Exp": 18, "Ln": 19, "Log": 20, "Imaginary": 21, "Comma": 22, "Power": 23,
    "Sine": 24, "Cosine": 25, "Tangent": 26, "Pi": 27, "Sqrt": 28, "Square": 29,
    "Seven": 30, "Eight": 31, "Nine": 32, "LeftParenthesis": 33, "RightParenthesis": 34,
    "Four": 36, "Five": 37, "Six": 38, "Multiplication": 39, "Division": 40,
    "One": 42, "Two": 43, "Three": 44, "Plus": 45, "Minus": 46,
    "Zero": 48, "Dot": 49, "EE": 50, "Ans": 51, "EXE": 52,
    # Pas une touche : 500 ms d'attente pendant le rejeu (réponse de pi-sim),
    # ion/src/shared/events_keyboard.cpp
    "Pause": 254,
}
DIGITS = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]


def events(names):
    out = []
    for name in names:
        count = 1
        if "*" in name:
            name, count = name.split("*")
            count = int(count)
        if name.isdigit():          # « 0123 » : chiffres tapés à la suite
            out += [KEYS[DIGITS[int(c)]] for c in name] * count
            continue
        if name not in KEYS:
            raise SystemExit("Touche inconnue : %s (choix : %s)" % (name, ", ".join(KEYS)))
        out += [KEYS[name]] * count
    return out


def state_file(codes):
    return b"NWSF" + b"**.**.**" + bytes(codes)


def simulator():
    return os.path.join(ROOT, "output", "release", "simulator", "macos", platform.machine(), "epsilon.bin")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("png", help="fichier PNG à écrire")
    parser.add_argument("keys", nargs="*", help="touches, ex. Down*3 OK 0123")
    parser.add_argument("--bin", default=simulator(), help="simulateur (epsilon.bin)")
    parser.add_argument("--garder", type=float, default=0, metavar="S",
                        help="laisser tourner le simulateur S secondes après la capture "
                             "(app à liaison : essais avec pi-sim, Pi virtuel) ; -1 : jusqu'à Ctrl+C")
    parser.add_argument("--port", type=int, help="port TCP de pi-sim (NUM_LINK_PORT, 5555 par défaut)")
    parser.add_argument("--attendre", type=int, default=0, metavar="MS",
                        help="app à liaison : capture MS millisecondes après la dernière touche "
                             "(réponses de pi-sim affichées)")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        nws = os.path.join(tmp, "keys.nws")
        with open(nws, "wb") as f:
            f.write(state_file(events(args.keys)))
        env = dict(os.environ, NUM_SCREENSHOT=os.path.abspath(args.png))
        if args.port:
            env["NUM_LINK_PORT"] = str(args.port)
        if args.attendre:
            env["NUM_SCREENSHOT_DELAY_MS"] = str(args.attendre)
        if os.path.exists(args.png):
            os.remove(args.png)
        process = subprocess.Popen([args.bin, "--headless", "--volatile", "--load-state-file", nws],
                                   env=env, cwd=tmp, stdout=subprocess.DEVNULL)
        # Une app à liaison (Fichiers, Discussion…) garde le simulateur en
        # vie : on l'arrête dès que la capture est écrite
        deadline = time.time() + 60
        while process.poll() is None and time.time() < deadline:
            if os.path.exists(args.png) and os.path.getsize(args.png) > 0:
                time.sleep(0.3)
                break
            time.sleep(0.05)
        if process.poll() is None and args.garder:
            try:
                process.wait(None if args.garder < 0 else args.garder)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                pass
        if process.poll() is None:
            process.kill()
            process.wait()
    if not os.path.exists(args.png):
        sys.exit("Pas de capture : %s" % args.png)
    print(args.png)


if __name__ == "__main__":
    main()

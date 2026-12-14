"""Lance le simulateur et le serveur dans le même terminal, sur localhost."""
import argparse
import os
import platform
from pathlib import Path
import runpy
import signal
import socket
import subprocess
import sys
import tempfile
import time
root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get("NUM_ROOT", root.parents[1]))
script = runpy.run_path(str(src/"scripts/sim-capture.py"))
sim = root/"dist"/("strates-sim-"+platform.machine())
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--capture",type=Path)
parser.add_argument("--delay",type=int,default=2000)
parser.add_argument("--veillees",action="store_true")
parser.add_argument("--rotation",action="store_true")
parser.add_argument("--solo",action="store_true")
parser.add_argument("--seed",type=int,default=71203)
args=parser.parse_args()
with socket.socket() as test:
    test.bind(("127.0.0.1",0))
    port=test.getsockname()[1]
command=[sys.executable,"-u",str(root/"strates.py"),"--link","tcp","--port",str(port),
         "--seed",str(args.seed)]
if args.veillees:
    command.append("--veillees")
elif args.rotation:
    command.append("--rotation")
elif args.solo:
    command.append("--solo")
if args.capture:
    command.append("--volatile")
read_fd,write_fd=os.pipe()
server=subprocess.Popen(command,cwd=root,pass_fds=(write_fd,),
                        env=dict(os.environ, STRATES_READY_FD=str(write_fd)))
os.close(write_fd)
try:
    import select
    with os.fdopen(read_fd,"rb") as readiness:
        if not select.select([readiness],[],[],10)[0] or readiness.read(1)!=b"1":
            raise SystemExit("Le serveur ne répond pas")
    with tempfile.TemporaryDirectory() as tmp:
        keys=Path(tmp)/"play.nws"
        sequence="8 8 Down*12 OK Down*4 OK OK OK Back Back Home 0 0 0 1 2 3 Right Down OK"
        keys.write_bytes(script["state_file"](script["events"](sequence.split())))
        env=dict(os.environ,NUM_LINK_PORT=str(port),STRATES_KEYS="1")
        cmd=[str(sim),"--volatile","--screen-only","--load-state-file",str(keys)]
        if args.capture:
            if args.capture.exists():
                raise SystemExit("Choisir un nouveau nom pour la capture")
            cmd.append("--headless")
            env.update(NUM_SCREENSHOT=str(args.capture.resolve()),NUM_SCREENSHOT_DELAY_MS=str(args.delay))
        with subprocess.Popen(cmd,cwd=tmp,env=env) as app:
            try:
                start=time.monotonic()
                while app.poll() is None:
                    if server.poll() is not None:
                        raise SystemExit("Le serveur Strates a quitté")
                    if args.capture:
                        if args.capture.exists() and args.capture.stat().st_size>0:
                            time.sleep(.3)
                            break
                        if time.monotonic()-start>args.delay/1000+15:
                            raise SystemExit("Capture impossible")
                    time.sleep(.05)
            finally:
                if app.poll() is None:
                    app.terminate()
finally:
    if server.poll() is None:
        server.send_signal(signal.SIGINT)
        server.wait(timeout=12)

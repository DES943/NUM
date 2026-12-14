"""Essai bout en bout, deux simulateurs NUM et deux services sur la boucle locale."""
import os
from pathlib import Path
import platform
import runpy
import subprocess
import sys
import tempfile
import threading
import time

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
import strates
from coop import Network, DIGITS
from pisim.link_tcp import TcpServerLink
from pisim.session import Hello, Session

sim=root/"dist"/("strates-sim-"+platform.machine())
script=runpy.run_path(str(strates.NUM/"scripts/sim-capture.py"))
sequence="8 8 Down*12 OK Down*4 OK OK OK Back Back Home 0 0 0 1 2 3 Right Down OK"
instances=[]
base=strates.Party


class Player(base):
    def __init__(self,*args):
        super().__init__(*args)
        instances.append(self)
        self.ticks=0

    def start_network(self,host):
        self.guest=not host
        self.network=Network(self.game,host,self.opt.data,"127.0.0.1",
                             0 if host else instances[0].network.port,
                             bind="127.0.0.1",advertise=False)
        self.mode="connect"
        self.network.start()

    def update(self,mask,press):
        # Script only the two people. The handshake, state and display use production code.
        if self.mode=="connect" and self.guest and self.network.prompt:
            code=instances[0].network.code
            index=len(self.network.code)
            if index<len(code):
                press=DIGITS[int(code[index])]
        if self.mode=="play":
            self.ticks+=1
            if self.ticks<=23:
                mask=16 if self.guest else 32
            elif self.ticks<35:
                mask=2
        super().update(mask,press)


def serve_one(opt,link,session):
    start=time.monotonic()
    try:
        while not session.connected and time.monotonic()-start<5:
            link.poll()
            session.tick()
            time.sleep(.002)
        if session.connected:
            strates.serve(link,session,opt)
    finally:
        link.close()


def run():
    strates.Party=Player
    apps=[]
    threads=[]
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            keys=tmp/"keys.nws"
            keys.write_bytes(script["state_file"](script["events"](sequence.split())))
            for i in range(2):
                session=Session(lambda data:None,hello=Hello(mtu=2036))
                link=TcpServerLink(session,port=0)
                session._send_bytes=link.send
                session._close_link=link.close_client
                opts=["--volatile","--data",str(tmp/str(i))]
                opts+=["--join","127.0.0.1"] if i else ["--host"]
                th=threading.Thread(target=serve_one,args=(strates.config(opts),link,session))
                threads.append(th)
                th.start()
                env=dict(os.environ,NUM_LINK_PORT=str(link.address[1]),NUM_SCREENSHOT_DELAY_MS="6100",
                         NUM_SCREENSHOT=str(tmp/f"duo{i}.png"))
                app=subprocess.Popen([str(sim),"--volatile","--headless","--load-state-file",str(keys)],
                                     env=env,cwd=tmp)
                apps.append(app)
                if i==0:
                    end=time.monotonic()+6
                    while not instances or not instances[0].network or not instances[0].network.listening.is_set():
                        assert time.monotonic()<end, "Hôte indisponible"
                        time.sleep(.03)
            end=time.monotonic()+10
            while not (tmp/"duo1.png").exists():
                assert time.monotonic()<end, "Pas de capture du joueur 2"
                time.sleep(.04)
            time.sleep(.35)
            assert len(instances)==2
            for i,p in enumerate(instances):
                print("Joueur",i+1,"| etats",p.network.states,"| i/s",p.display_fps)
                assert p.network.connected and p.network.states>30 and p.display_fps>0
                (root/"build"/f"duo{i}.png").write_bytes((tmp/f"duo{i}.png").read_bytes())
            assert (tmp/"duo0.png").read_bytes()!=(tmp/"duo1.png").read_bytes()
    finally:
        for app in apps:
            app.terminate()
            app.wait()
        for thread in threads:
            thread.join(6)
        strates.Party=base

if __name__=="__main__":
    run()

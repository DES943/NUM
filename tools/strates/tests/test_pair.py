import unittest
from pathlib import Path
import tempfile
import time
import zlib
import strates
from coop import Network, Keys, recv_state
from native import Engine, packets


def until(cond, timeout=6):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if cond():
            return True
        time.sleep(.02)
    return False


class TestPair(unittest.TestCase):
    def test_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            host, guest = Engine(71203),Engine(4502)
            host.rules(2)
            host.freeplay()
            a=Network(host,True,Path(tmp)/"one",bind="127.0.0.1",port=0,advertise=False)
            a.start()
            self.assertTrue(a.listening.wait(3))
            b=Network(guest,False,Path(tmp)/"two","127.0.0.1",port=a.port)
            b.start()
            try:
                self.assertTrue(until(lambda: a.code and b.prompt))
                b.code=a.code
                self.assertTrue(b.ready.wait(6),f"{a.error} / {b.error}")
                self.assertEqual(host.snapshot(),guest.snapshot())
                b.local.update(32)
                self.assertTrue(until(lambda:a.remote.take()[0]==32))
                before=host.snapshot()
                for _ in range(8):
                    host.step(1,32,True)
                # The guest takes a stack from the catalogue. Both sides must render
                # the same cursor contents and inventory after synchronisation.
                host.step(0,8192,True)
                host.step(0,512,True)
                self.assertEqual(host.mode(1),1)
                target=host.snapshot()
                self.assertNotEqual(before,target)
                self.assertTrue(until(lambda:guest.snapshot()==target))
                self.assertGreater(b.states,1)
                self.assertEqual(guest.mode(1),1)
                self.assertEqual(host.frame(1,4,2036,True),guest.frame(1,4,2036,True))
                self.assertNotEqual(host.frame(0,5,2036,True),guest.frame(1,5,2036,True))
                print(f"NUMW localhost, {b.states} etats, {b.bytes} octets")
            finally:
                a.stop();b.stop();a.join(5);b.join(5)
                host.close();guest.close()

    def test_short_cut_reconnects_without_leaving(self):
        """Coupure de la liaison en pleine partie : pas d'erreur, reconnexion
        automatique avec la clé appairée, puis état complet resynchronisé."""
        with tempfile.TemporaryDirectory() as tmp:
            host, guest = Engine(71203), Engine(4502)
            host.freeplay()
            a=Network(host,True,Path(tmp)/"one",bind="127.0.0.1",port=0,advertise=False)
            a.start()
            self.assertTrue(a.listening.wait(3))
            b=Network(guest,False,Path(tmp)/"two","127.0.0.1",port=a.port)
            b.start()
            try:
                self.assertTrue(until(lambda: a.code and b.prompt))
                b.code=a.code
                self.assertTrue(b.ready.wait(6),f"{a.error} / {b.error}")
                # Faux contact : la socket de l'invité tombe
                b.pipe.sock.shutdown(2) if hasattr(b.pipe, "sock") else b.pipe.close()
                self.assertTrue(until(lambda: b.reconnecting or b.reconnects, 6))
                self.assertTrue(until(lambda: b.reconnects >= 1 and b.connected, 15), f"{a.error} / {b.error}")
                self.assertIsNone(a.error)
                self.assertIsNone(b.error)
                for _ in range(5):
                    host.step(1,0,True)
                target=host.snapshot()
                self.assertTrue(until(lambda:guest.snapshot()==target))
            finally:
                a.stop();b.stop();a.join(5);b.join(5)
                host.close();guest.close()

    def test_keys(self):
        keys=Keys();keys.update(2);keys.update(0)
        self.assertEqual(keys.take(),(0,2))
        self.assertEqual(keys.take(),(0,0))

    def test_restore(self):
        g=Engine()
        try:
            a=g.snapshot()
            g.step(1)
            g.restore(a,True)
            self.assertEqual(a,g.snapshot())
            with self.assertRaises(ValueError):
                g.restore(a[:-2])
            with self.assertRaises(ValueError):
                g.restore(zlib.compress(b"bad"))
            with self.assertRaises(ValueError):
                g.restore(g.snapshot(False),True)
            chunks=list(packets(g.frame(0,1,2036,True)))
            self.assertEqual(len(chunks),chunks[0][4])
            self.assertTrue(all(len(c)<=2036 for c in chunks))
        finally:
            g.close()

    def test_worlds(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = strates.Party(strates.config(["--data",tmp]),2036)
            p.load()
            self.addCleanup(p.game.close)
            def tap(*keys):
                for key in keys:
                    p.update(0,key)
                    p.game.frame(0,0,2036,True,lobby=p.lobby())
            ok, down, right, back = 256,128,32,65536
            tap(ok,ok,down,right,down,down,ok)
            self.assertEqual(p.mode,"play")
            self.assertEqual(p.level,2)
            tap(1,back,down,down,ok)
            self.assertEqual(p.mode,"menu")
            original=p.path
            first=original.read_bytes()
            self.assertIn("Difficile",strates.describe(original).title)
            tap(down,ok,right,down,down,ok)
            self.assertEqual(p.mode,"play")
            self.assertNotEqual(p.path,original)
            tap(8192)
            self.assertEqual(p.game.mode(),1)
            tap(back,back,down,down,ok)
            self.assertEqual(p.mode,"menu")
            self.assertIn("Creatif",strates.describe(p.path).title)
            self.assertEqual(first,original.read_bytes())
            tap(ok)
            self.assertEqual(len(p.worlds),2)
            tap(down,ok)
            self.assertEqual(p.game.snapshot(),first)
            p.game.close()

    def test_remap(self):
        with tempfile.TemporaryDirectory() as tmp:
            opts=strates.config(["--data",tmp])
            p=strates.Party(opts,2036)
            p.load()
            self.addCleanup(p.game.close)
            for key in [64,64,256,256,2]:
                p.update(0,key)
            self.assertEqual(p.mode,"settings")
            self.assertEqual(p.controls.translate(2),1)
            self.assertEqual(p.controls.translate(1),2)
            new=strates.Party(opts,2036)
            self.assertEqual(new.controls.mapping,p.controls.mapping)
            self.assertEqual(p.controls.translate(1<<21),2048)
            self.assertEqual(p.controls.translate(1<<22),4096)
            self.assertEqual(p.controls.translate(2048),2048)
            self.assertEqual(p.controls.translate(1<<23),1<<21)
            for key in [64,256]:
                p.update(0,key)
            self.assertEqual(p.controls.translate(2),2)

    def test_invalid_world_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=strates.Party(strates.config(["--data",tmp]),2036)
            p.reset_engine(1)
            self.addCleanup(p.game.close)
            path=Path(tmp)/"monde-77.strates"
            path.write_bytes(b"bad")
            p.update(0,256)
            p.update(0,256)
            self.assertEqual(p.mode,"invalid")
            p.save()
            self.assertEqual(path.read_bytes(),b"bad")


if __name__=="__main__":
    unittest.main()

import struct
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path
from games.veillees.moteur import Library, World, Display, Keys
from games.veillees.reseau import Host, Guest
from games.veillees.session import Party, play


class TestVeillees(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.library = Library(Path(tmp.name))

    def test_slots(self):
        p = Party(512, self.library)
        self.addCleanup(p.close)

        def tap(*keys):
            for k in keys:
                p.tick(0, k)
                self.assertTrue(p.draw(2, False))

        ok, up, down, right, back = 256, 64, 128, 32, 65536
        tap(ok, ok, right, down, right, down, right, down, ok, ok)
        self.assertIn("Sentinelle", p.world.summary())
        tap(back, up, ok)
        first = self.library.file(0).read_bytes()
        tap(ok, down, ok, 16, down, down, down, ok, ok)
        self.assertIn("Courrier", p.world.summary())
        tap(back, up, ok)
        self.assertTrue(self.library.file(1).exists())
        self.assertEqual(self.library.file(0).read_bytes(), first)
        tap(ok, ok)
        self.assertIn("Sentinelle", p.world.summary())

    def test_recovery(self):
        g = World()
        self.addCleanup(g.close)
        self.library.save(0, g)
        g.step((0, 256))
        for j in range(50):
            g.step((16, 0))
        self.library.save(0, g)
        f = self.library.file(0)
        backup = f.with_suffix(".bak").read_bytes()
        f.write_bytes(b"tronque")
        world, recovered = self.library.load(0)
        self.addCleanup(world.close)
        self.assertTrue(recovered)
        self.library.save(0, world)
        self.assertEqual(f.read_bytes(), backup)
        self.assertEqual(next(f.parent.glob("*.invalide")).read_bytes(), b"tronque")
        self.library.file(1).write_bytes(b"trop court")
        with self.assertRaises(ValueError):
            self.library.load(1)
        with self.assertRaises(FileNotFoundError):
            self.library.save(1, world)
        self.assertEqual(self.library.file(1).read_bytes(), b"trop court")

    def test_archive(self):
        p = Party(512, self.library)
        self.addCleanup(p.close)
        for k in (256, 256, 128, 128, 128, 256, 256, 65536, 64, 256, 256, 2048):
            p.tick(0, k)
        self.assertEqual(p.page, "archive")
        original = self.library.file(0).read_bytes()
        p.tick(0, 512)
        self.assertFalse(self.library.file(0).exists())
        self.assertEqual(
            next(self.library.path.glob("archives/*/*.sav")).read_bytes(), original
        )

    def test_interruption(self):
        g = World()
        self.addCleanup(g.close)
        self.library.save(0, g)
        f = self.library.file(0)
        original = f.read_bytes()
        g.step((0, 256))
        g.step((16, 0))
        with patch("os.fsync", side_effect=OSError("test")):
            with self.assertRaises(OSError):
                self.library.save(0, g)
        self.assertEqual(f.read_bytes(), original)

    def test_transport(self):
        class Cable:
            connected = True
            mtu = 512
            queued_frames = 0
            sent = 0
            start = time.monotonic()

            def set_fast_latest_only(self, port):
                self.port = port

            def poll(self):
                if time.monotonic() - self.start > 2:
                    self.connected = False

            def tick(self):
                self.received = False

            def receive_fast(self):
                if self.received:
                    return None
                self.received = True
                t = time.monotonic() - self.start
                return 23, struct.pack(
                    "<cIHBB",
                    b"K",
                    256 if t < 0.08 else 65536 if t > 0.35 else 0,
                    0,
                    t < 0.05,
                    22,
                )

            def send_fast(self, port, data):
                if data[3] == 0:
                    self.sent += 1
                assert port == 23 and len(data) <= self.mtu
                return True

        link = Cable()
        play(link, link, self.library)
        self.assertTrue(link.connected)
        self.assertGreaterEqual(link.sent, 3)
        self.assertFalse(self.library.file(0).exists())

    def test_dedicated(self):
        import threading
        from games.veillees.serveur import serve

        root = self.library.path / "serveur"
        for run in range(2):
            host = Host("127.0.0.1", 0, False)
            stop = threading.Event()
            worker = threading.Thread(target=serve, args=(root, 1, stop, host))
            worker.start()
            try:
                self.assertTrue(host.ready.wait(3))
                g = Guest(0, 2, ("127.0.0.1", host.port))
                g.start()
                try:
                    g.code = f"{host.invite.code:04d}"
                    end = time.monotonic() + 6
                    while g.frames < 3 and time.monotonic() < end:
                        time.sleep(0.02)
                    self.assertGreaterEqual(g.frames, 3)
                    g.keys.put(0, 256)
                    time.sleep(0.15)
                finally:
                    g.stop()
                    g.join(3)
            finally:
                stop.set()
                worker.join(4)
            self.assertFalse(worker.is_alive())
            w, _ = Library(root).load(1)
            self.assertTrue(w)
            w.close()
        self.assertFalse(self.library.file(1).exists())

    def test_short_cut_keeps_the_guest(self):
        """Coupure de la liaison : l'invité garde sa place, se reconnecte seul
        avec le même code (sans le redemander) et la partie continue."""
        import socket
        import threading
        from games.veillees.serveur import serve

        root = self.library.path / "serveur"
        host = Host("127.0.0.1", 0, False)
        stop = threading.Event()
        worker = threading.Thread(target=serve, args=(root, 1, stop, host))
        worker.start()
        try:
            self.assertTrue(host.ready.wait(3))
            g = Guest(0, 2, ("127.0.0.1", host.port))
            g.start()
            try:
                g.code = f"{host.invite.code:04d}"
                end = time.monotonic() + 6
                while g.frames < 3 and time.monotonic() < end:
                    time.sleep(0.02)
                self.assertGreaterEqual(g.frames, 3)
                place = next(iter(host.peers))
                g.pipe.sock.shutdown(socket.SHUT_RDWR)      # faux contact
                end = time.monotonic() + 10
                while not host.away and time.monotonic() < end:
                    time.sleep(0.02)
                self.assertTrue(host.away)                   # place gardée
                end = time.monotonic() + 15
                while g.reconnects < 1 and time.monotonic() < end:
                    time.sleep(0.05)
                self.assertEqual(g.reconnects, 1, g.error)
                self.assertFalse(g.prompt)                    # code non redemandé
                frames = g.frames
                end = time.monotonic() + 4
                while g.frames < frames + 3 and time.monotonic() < end:
                    time.sleep(0.02)
                self.assertGreaterEqual(g.frames, frames + 3)
                self.assertEqual(g.error, "")
                self.assertFalse(host.away)
                self.assertIn(place, host.peers)
            finally:
                g.stop()
                g.join(3)
        finally:
            stop.set()
            worker.join(4)

    def test_keys(self):
        k = Keys()
        k.put(512)
        k.put(0)
        self.assertEqual(k.take(), (0, 512))
        self.assertEqual(k.take(), (0, 0))

    def test_realm(self):
        world = World()
        screen = Display()
        self.addCleanup(world.close)
        self.addCleanup(screen.close)
        host = Host("127.0.0.1", 0, False)
        host.start()
        guests = []

        def run_until(condition, seconds=9):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                host.tick(world, (0, 0))
                if condition():
                    return
                if host.error or any(g.error for g in guests):
                    break
                time.sleep(0.015)
            self.fail([host.error] + [g.error for g in guests])

        try:
            self.assertTrue(host.ready.wait(3), host.error)
            for i in range(4):
                g = Guest(i % 3, i, ("127.0.0.1", host.port))
                guests.append(g)
                g.start()
            run_until(lambda: all(g.prompt for g in guests))
            for g in guests:
                g.code = f"{host.invite.code:04d}"
            run_until(lambda: all(g.frames >= 3 for g in guests))
            self.assertEqual(len(set(g.state for g in guests)), 4)
            for i, g in enumerate(guests):
                screen.draw(data=g.state)
                self.assertTrue(screen.encode(i, 2036, True))
                g.keys.put(0, 256)
            run_until(lambda: all(g.frames >= 7 for g in guests))
            first = guests[0]
            first.keys.put(32)
            run_until(lambda: first.frames >= 12)
            first.keys.put(0, 65536)
            time.sleep(0.07)
            host.tick(world, (0, 0))
            time.sleep(0.1)
            first.keys.put(0, 64)
            time.sleep(0.08)
            host.tick(world, (0, 0))
            time.sleep(0.1)
            first.keys.put(0, 256)
            run_until(lambda: first.bye)
            self.assertGreater(guests[1].frames, first.frames - 5)
            with self.assertRaises(ValueError):
                screen.draw(data=b"short")
            print("NUMW, 1 hôte et 4 invités, vues distinctes et sortie individuelle")
        finally:
            for g in guests:
                g.stop()
                g.join(3)
            host.stop()
            host.join(3)


if __name__ == "__main__":
    unittest.main()

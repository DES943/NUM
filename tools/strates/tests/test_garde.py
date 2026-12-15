import threading
import time
import unittest

from garde import Keeper


class TestGarde(unittest.TestCase):
    def test_take_resumes_the_same_party(self):
        k = Keeper(keep_s=5)
        stop = threading.Event()
        worker = threading.Thread(target=stop.wait)
        worker.start()
        party = object()
        k.keep("strates", party, worker, stop.set)
        self.assertEqual(k.pending(), "strates")
        self.assertEqual(k.take("strates"), (party, worker))
        self.assertIsNone(k.pending())
        time.sleep(0.6)
        self.assertFalse(stop.is_set())     # repris : jamais arrêté
        stop.set()
        worker.join()

    def test_no_return_stops_the_party(self):
        k = Keeper(keep_s=0.2)
        stop = threading.Event()
        worker = threading.Thread(target=stop.wait)
        worker.start()
        k.keep("veillees", object(), worker, stop.set)
        self.assertTrue(stop.wait(2))
        worker.join(2)
        self.assertIsNone(k.take("veillees"))
        self.assertIsNone(k.pending())


if __name__ == "__main__":
    unittest.main()

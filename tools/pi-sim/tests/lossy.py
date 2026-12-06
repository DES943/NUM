"""Pi <-> calculatrice (deux sessions pi-sim) à travers une liaison qui
perd, double et retarde les trames du canal 1 (§5.2), dans les deux sens.
Les autres canaux passent tels quels. Tout est déterministe (graine fixe).
"""

import random

from pisim.frame import Channel
from pisim.session import ROLE_CALCULATOR, Hello, Session


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class LossyRig:
    STEP = 0.005

    def __init__(self, loss=0.10, duplicate=0.05, delay=0.05, seed=1):
        self.clock = Clock()
        self.random = random.Random(seed)
        self.loss, self.duplicate, self.delay = loss, duplicate, delay
        self.cut = False                   # câble arraché : plus rien ne passe
        self.drop_reliable_to_calc = False
        self.to_calc, self.to_pi = [], []
        self.late_to_calc, self.late_to_pi = [], []
        self.pi = Session(self._sender("to_calc"), lambda: None, clock=self.clock)
        self.calc = Session(self._sender("to_pi"), lambda: None,
                            hello=Hello(role=ROLE_CALCULATOR, name="NUM", mtu=512, window=4),
                            clock=self.clock)
        self.services = []                 # appelés à chaque pas (faux services)

    def _sender(self, box):
        def send(frame: bytes):
            if self.cut:
                return
            if frame[3] == Channel.RELIABLE:
                if box == "to_calc" and self.drop_reliable_to_calc:
                    return
                r = self.random.random()
                if r < self.loss:
                    return
                if r < self.loss + self.duplicate:
                    getattr(self, box).append(frame)
                elif r < self.loss + self.duplicate + self.delay:
                    getattr(self, "late_" + box).append(frame)   # arrivera au pas suivant
                    return
            getattr(self, box).append(frame)
        return send

    def open(self):
        self.calc.link_opened()
        self.pi.link_opened()
        self.run_until(lambda: self.pi.connected and self.calc.connected, 1.0)

    def step(self):
        self.clock.now += self.STEP
        to_calc, self.to_calc = self.late_to_calc + self.to_calc, []
        to_pi, self.to_pi = self.late_to_pi + self.to_pi, []
        self.late_to_calc, self.late_to_pi = [], []
        for data in to_calc:
            self.calc.feed(data)
        for data in to_pi:
            self.pi.feed(data)
        self.pi.tick()
        self.calc.tick()
        for service in self.services:
            service()

    def run(self, seconds):
        end = self.clock.now + seconds
        while self.clock.now < end:
            self.step()

    def run_until(self, condition, timeout=30.0):
        end = self.clock.now + timeout
        while not condition():
            assert self.clock.now < end, "délai dépassé"
            self.step()

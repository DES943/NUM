"""Canal 3 : rapide (docs/protocole.md, §5.4).

- Pas d'ACK ni de renvoi ; une numérotation pour tout le canal, dans chaque
  sens.
- Réception : une trame plus ancienne que la dernière livrée pour le même
  port est jetée (un port muet depuis 1 s est oublié) ; les trous de
  numérotation sont comptés comme pertes.
- Émission : file courte (2 trames) ; pleine, la plus ancienne est
  remplacée. Un port peut passer en mode « dernière valeur seulement » : une
  seule trame de ce port attend, chaque envoi écrase le précédent. Le même
  mode s'applique à la file de réception de ce port.
"""

from collections import deque
from dataclasses import dataclass

QUEUE = 2
FORGET_AFTER = 1.0


@dataclass
class FastStats:
    sent: int = 0
    received: int = 0
    lost: int = 0
    stale: int = 0
    replaced: int = 0


class FastQueue:
    def __init__(self, size: int = QUEUE):
        self.size = size
        self.items = deque()            # (port, données)

    def push(self, port: int, data: bytes, latest_only: bool) -> bool:
        """Ajoute ; True si une autre trame a été écrasée pour faire place."""
        if latest_only:
            for index, (other, _) in enumerate(self.items):
                if other == port:
                    self.items[index] = (port, data)
                    return True
        replaced = False
        if len(self.items) >= self.size:
            self.items.popleft()
            replaced = True
        self.items.append((port, data))
        return replaced

    def pop(self):
        return self.items.popleft() if self.items else None

    def __len__(self) -> int:
        return len(self.items)


class FastChannel:
    def __init__(self, clock):
        self._clock = clock
        self.latest_only = set()
        self.reset()

    def reset(self) -> None:
        self.tx = FastQueue()
        self.rx = FastQueue()
        self.stats = FastStats()
        self._ports = {}                # port -> (dernier seq, heure)
        self._last_seq = None           # pour les trous du canal

    def queue(self, port: int, data: bytes) -> None:
        if self.tx.push(port, bytes(data), port in self.latest_only):
            self.stats.replaced += 1

    def accept(self, frame) -> bool:
        """Trame reçue : True si elle doit être livrée."""
        if self._last_seq is not None:
            gap = (frame.seq - self._last_seq) & 0xFF
            if 1 <= gap < 128:
                self.stats.lost += gap - 1
                self._last_seq = frame.seq
        else:
            self._last_seq = frame.seq
        now = self._clock()
        last = self._ports.get(frame.port)
        if last is not None and now - last[1] < FORGET_AFTER:
            diff = (frame.seq - last[0]) & 0xFF
            if diff == 0 or diff >= 128:
                self.stats.stale += 1
                return False
        self._ports[frame.port] = (frame.seq, now)
        return True

    def deliver(self, frame) -> None:
        if self.rx.push(frame.port, bytes(frame.payload), frame.port in self.latest_only):
            self.stats.replaced += 1
        self.stats.received += 1

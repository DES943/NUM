"""Canal 1 : fiable (docs/protocole.md, §5.2).

Go-back-N avec accusés cumulés et crédit :
- émission : au plus W trames non confirmées (W = fenêtre négociée), gardées
  pour être renvoyées ; RTO 0,5 s doublé à chaque échec jusqu'à 4 s, remis à
  0,5 s dès qu'un ACK fait avancer la fenêtre ; au bout de 8 renvois sans
  progrès, le canal est réinitialisé (RESET) ;
- réception : seule la trame attendue est prise, le reste est jeté ; chaque
  trame reçue est suivie d'un ACK (seq = prochain attendu, charge = crédit) ;
- messages longs : découpés en trames FIRST ... LAST, jusqu'à 64 Ko.

Comme le reste de la session, aucune entrée-sortie : poll() rend les trames à
émettre, on_data() et on_ack() traitent ce qui arrive.
"""

from collections import deque

from .frame import FIRST, LAST, Channel, Frame, Type

RTO = 0.5
MAX_RTO = 4.0
MAX_RETRIES = 8
MAX_MESSAGE = 64 * 1024


class ReliableChannel:
    def __init__(self, clock, window: int = 4):
        self._clock = clock
        self.window = window
        self.reset()

    def reset(self) -> None:
        # Émission : trames non confirmées ou pas encore émises, la plus ancienne en tête
        self._frames = deque()
        self._base = 0               # seq de la plus ancienne
        self._sent = 0               # trames déjà émises depuis le dernier renvoi
        self._credit = self.window
        self._sent_at = self._clock()
        self._rto = RTO
        self._retries = 0
        self._probe = False
        # Réception
        self._expected = 0
        self._assembly = None        # (port, bytearray) d'un message en cours
        self.rx = deque()            # (port, message) complets, pas encore lus

    def set_window(self, window: int) -> None:
        self.window = max(1, window)
        self._credit = self.window

    @property
    def backlog(self) -> int:
        """Trames confiées au canal et pas encore confirmées."""
        return len(self._frames)

    # --- Émission ---

    def queue(self, port: int, data: bytes, mtu: int) -> bool:
        if len(data) > MAX_MESSAGE:
            return False
        data = bytes(data)
        chunks = [data[i:i + mtu] for i in range(0, len(data), mtu)] or [b""]
        for index, chunk in enumerate(chunks):
            flags = (FIRST if index == 0 else 0) | (LAST if index == len(chunks) - 1 else 0)
            self._frames.append((port, flags, chunk))
        return True

    def poll(self):
        """Renvoie (trames à émettre, True si le canal doit être réinitialisé)."""
        if not self._frames:
            return [], False
        now = self._clock()
        waiting = self._sent > 0 or self._credit == 0
        if waiting and now - self._sent_at >= self._rto:
            if self._retries >= MAX_RETRIES:
                return [], True
            # Rien de confirmé depuis un RTO : on renvoie tout depuis la plus ancienne
            self._retries += 1
            self._rto = min(self._rto * 2, MAX_RTO)
            self._sent = 0
            self._probe = self._credit == 0
            self._sent_at = now
        limit = min(self.window, self._credit, len(self._frames))
        if limit == 0 and self._probe:
            limit = 1                # crédit 0 : on sonde avec la plus ancienne
        frames = []
        while self._sent < limit:
            port, flags, payload = self._frames[self._sent]
            if self._sent == 0:
                self._sent_at = now
            frames.append(Frame(Channel.RELIABLE, Type.DATA, flags, port,
                                (self._base + self._sent) & 0xFF, payload))
            self._sent += 1
            self._probe = False
        return frames, False

    def on_ack(self, frame: Frame) -> None:
        acked = (frame.seq - self._base) & 0xFF
        if acked > min(self.window, len(self._frames)):
            return                   # ACK en retard ou incohérent
        if frame.payload:
            self._credit = frame.payload[0]
        if acked:
            for _ in range(acked):
                self._frames.popleft()
            self._base = (self._base + acked) & 0xFF
            self._sent = max(0, self._sent - acked)
            self._rto = RTO
            self._retries = 0
            self._sent_at = self._clock()
            self._probe = False

    # --- Réception ---

    def on_data(self, frame: Frame) -> Frame:
        """Prend la trame si c'est l'attendue ; renvoie l'ACK à émettre."""
        if frame.seq == self._expected:
            self._expected = (self._expected + 1) & 0xFF
            if frame.flags & FIRST:
                self._assembly = (frame.port, bytearray())
            if self._assembly is not None:
                port, data = self._assembly
                data += frame.payload
                if len(data) > MAX_MESSAGE:
                    self._assembly = None        # trop long : jeté
                elif frame.flags & LAST:
                    self.rx.append((port, bytes(data)))
                    self._assembly = None
        # pi-sim garde tout ce qu'il reçoit : le crédit est toujours plein
        return Frame(Channel.RELIABLE, Type.ACK, 0, frame.port, self._expected,
                     bytes([self.window]))

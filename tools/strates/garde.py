"""Partie gardée quand la calculatrice décroche (faux contact USB, gel).

La session NUM Link tombe, mais la partie (monde, invités Wi-Fi) continue sur
le Pi pendant KEEP_S secondes. À la reconnexion, le catalogue la rouvre tout
seul, au même état ; sans retour, elle s'arrête (et se sauvegarde) comme si
le joueur l'avait quittée.
"""
import threading
import time

KEEP_S = 60


class Keeper:
    def __init__(self, keep_s=KEEP_S):
        self.keep_s = keep_s
        self.lock = threading.Lock()
        self.kept = {}          # nom du jeu -> [partie, fil, échéance, arrêt]

    def keep(self, name, party, worker, stop):
        deadline = time.monotonic() + self.keep_s
        with self.lock:
            self.kept[name] = [party, worker, deadline, stop]
        print(f"{name} : calculatrice décrochée, partie gardée {self.keep_s} s", flush=True)
        threading.Thread(target=self._expire, args=(name, party), daemon=True).start()

    def _expire(self, name, party):
        while True:
            with self.lock:
                entry = self.kept.get(name)
                if entry is None or entry[0] is not party:
                    return              # reprise entre-temps
                left = entry[2] - time.monotonic()
                if left <= 0:
                    del self.kept[name]
                    break
            time.sleep(min(left, 0.5))
        print(f"{name} : pas de retour en {self.keep_s} s, partie arrêtée", flush=True)
        entry[3]()
        entry[1].join(5)

    def take(self, name):
        """(partie, fil) gardés pour ce jeu, ou None."""
        with self.lock:
            entry = self.kept.pop(name, None)
        if entry is None:
            return None
        print(f"{name} : calculatrice revenue, reprise de la partie", flush=True)
        return entry[0], entry[1]

    def pending(self):
        """Nom d'un jeu à reprendre (le plus récent), sinon None."""
        with self.lock:
            now = time.monotonic()
            alive = [(entry[2], name) for name, entry in self.kept.items() if entry[2] > now]
        return max(alive)[1] if alive else None


KEEPER = Keeper()

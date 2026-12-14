"""Traduction des touches physiques avant simulation et envoi en coopération."""
import json

KEYS = ("8", "5", "4", "6", "Gauche", "Droite", "Haut", "Bas", "OK", "EXE", "0",
        "-", "+", "1", "2", "3", "Retour", "7", "9", ".", "ANS", "(", ")", "DEL",
        "VAR", "Boite", "XNT", "x", "/", "sin", "cos", "tan")
ACTIONS = ("Avancer", "Reculer", "Aller a gauche", "Aller a droite",
           "Vue et curseur gauche", "Vue et curseur droite", "Vue et curseur haut",
           "Vue et curseur bas", "Saut / monter / valider", "Clic gauche / pile",
           "Clic droit / un objet", "Case precedente", "Case suivante", "Inventaire",
           "Recettes", "Guide", "Retour", "Page precedente", "Page suivante",
           "Courir / descendre", "Carte", "Jeter un objet")
DEFAULT = list(range(21)) + [23]
DEFAULT[11:13] = [21, 22]
EDITABLE = [i for i in range(len(ACTIONS)) if i != 16]


class Controls:
    def __init__(self, path):
        self.path = path
        self.mapping = DEFAULT.copy()
        try:
            values = json.loads(path.read_text())
            if (isinstance(values, list) and len(values) == len(DEFAULT)
                    and all(type(i) is int and 0 <= i < len(KEYS) for i in values)
                    and len(set(values)) == len(values) and values[16] == 16):
                self.mapping = values
        except (OSError, ValueError):
            pass
        self.compile()

    def compile(self):
        self.table = [0] * len(KEYS)
        for action, button in enumerate(self.mapping):
            self.table[button] = 1 << action
        # The previous firmware can only send bits 0 to 20.
        for button in (11, 12):
            if not self.table[button] and self.mapping[button] == DEFAULT[button]:
                self.table[button] = 1 << button

    def translate(self, mask):
        result = 0
        while mask:
            bit = mask & -mask
            result |= self.table[bit.bit_length()-1]
            mask ^= bit
        return result

    def set(self, action=None, button=None):
        values = DEFAULT.copy() if action is None else self.mapping.copy()
        if action is not None:
            if action not in EDITABLE or button == 16 or button not in range(len(KEYS)):
                return
            if button in values:
                values[values.index(button)] = values[action]
            values[action] = button
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(values))
        tmp.replace(self.path)
        self.mapping = values
        self.compile()

    def names(self):
        return [KEYS[i] for i in self.mapping]

    def rows(self):
        return [ACTIONS[i] + "|" + KEYS[self.mapping[i]] for i in EDITABLE] + ["Retablir par defaut"]

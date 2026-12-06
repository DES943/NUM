"""Priorités : l'envoi USB passe avant la conversion.

La conversion (processus de conversion, fil de conversion) prend tout le
CPU qu'on lui donne ; si elle a la même priorité que le fil d'envoi, le
système les partage et l'envoi prend du retard (images sautées). On la met
donc en dessous, et le fil d'envoi au-dessus quand le système le permet
(Windows ; ailleurs monter une priorité demande d'être root, on se
contente de baisser la conversion). Tout est sans effet si le système
refuse.
"""

import os
import sys
import threading

_BELOW_NORMAL_PRIORITY_CLASS = 0x4000
_THREAD_PRIORITY = {"basse": -1, "haute": 1, "maximale": 2}


def _kernel32():
    import ctypes
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.GetCurrentThread.restype = ctypes.c_void_p
    k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
    return k


def lower_process() -> bool:
    """Processus de conversion : après tout le reste."""
    try:
        if sys.platform == "win32":
            k = _kernel32()
            return bool(k.SetPriorityClass(k.GetCurrentProcess(), _BELOW_NORMAL_PRIORITY_CLASS))
        os.nice(10)
        return True
    except (OSError, AttributeError, ImportError):
        return False


def set_thread(level: str) -> bool:
    """Fil courant : "basse" (conversion), "haute" (envoi), "maximale"
    (fils bulk)."""
    try:
        if sys.platform == "win32":
            k = _kernel32()
            return bool(k.SetThreadPriority(k.GetCurrentThread(), _THREAD_PRIORITY[level]))
        if sys.platform.startswith("linux") and level == "basse":
            # Linux : la priorité « nice » est propre à chaque fil
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)
            return True
    except (OSError, AttributeError, ImportError):
        pass
    return False

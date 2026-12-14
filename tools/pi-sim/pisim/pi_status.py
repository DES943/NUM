"""État du Pi pour la calculatrice (Labo > Sans-fil > État du Pi) et message
MODULE (heure locale + nom NUM-xxxx, contrôle 0x19, docs/protocole.md §4.4).

Tout se lit dans /proc et /sys (root : dossier racine, pour les tests) ;
vcgencmd donne le throttling. Hors d'un Pi (Mac), ce qui manque vaut None :
le message porte alors la valeur « inconnue » du protocole."""

import os
import subprocess
import time

from . import meter

# Réponse ÉTAT DU PI (port 6, docs/protocole.md §8.8)
REP_PI_STATE = 0x86
UNKNOWN_U8 = 0xFF
UNKNOWN_U16 = 0xFFFF
UNKNOWN_U32 = 0xFFFFFFFF
UNKNOWN_TEMP = 0x7FFF

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))


MODULE_VERSION = 2
UNKNOWN_SIGNAL = 255


def module_payload(name: str = "", flags: int = 0, signal: int = None, peer: str = "") -> bytes:
    """MODULE v2 : version (2), drapeaux de connexion, signal Wi-Fi en %
    (255 : inconnu), le nom (UTF-8, 16 octets au plus) et \0, puis celui
    du pair relié (24 octets au plus) et \0 s'il y en a un. Plus d'heure :
    le Pi Zero 2 W n'a pas d'horloge temps réel (docs/pi.md)."""
    # 16 octets au plus ; un caractère coupé en deux est retiré
    encoded = (name or "").encode("utf-8")[:16].decode("utf-8", "ignore").encode("utf-8")
    level = UNKNOWN_SIGNAL if signal is None else max(0, min(100, int(signal)))
    payload = bytes([MODULE_VERSION, flags & 0xFF, level]) + encoded + b"\0"
    if peer:
        payload += peer.encode("utf-8")[:24].decode("utf-8", "ignore").encode("utf-8") + b"\0"
    return payload


def _read(root: str, path: str):
    try:
        with open(os.path.join(root, path.lstrip("/")), "rb") as f:
            return f.read().decode("utf-8", "replace")
    except OSError:
        return None


def temperature(root="/"):
    """Température du SoC (°C) ou None."""
    text = _read(root, "/sys/class/thermal/thermal_zone0/temp")
    try:
        return int(text.strip()) / 1000 if text else None
    except ValueError:
        return None


def throttled(run=subprocess.run):
    """Bits de vcgencmd get_throttled (0 : sous-tension, 1 : fréquence
    limitée, 2 : ralenti, 3 : limite de température ; +16 : depuis le
    démarrage) ou None."""
    try:
        result = run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (result.stdout or "").strip()
    if result.returncode != 0 or "=" not in text:
        return None
    try:
        return int(text.split("=", 1)[1], 16)
    except ValueError:
        return None


def memory(root="/"):
    """(total, disponible) en Mo, ou (None, None)."""
    text = _read(root, "/proc/meminfo")
    if not text:
        total, available = meter.total_memory(), meter.available_memory()
        return (total // meter.MB if total else None, available // meter.MB if available else None)
    values = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            values[key] = int(parts[0]) // 1024
    return values.get("MemTotal"), values.get("MemAvailable", values.get("MemFree"))


def uptime(root="/"):
    text = _read(root, "/proc/uptime")
    try:
        return int(float(text.split()[0])) if text else None
    except (ValueError, IndexError):
        return None


def load_average(root="/"):
    text = _read(root, "/proc/loadavg")
    try:
        return float(text.split()[0]) if text else os.getloadavg()[0]
    except (ValueError, IndexError, OSError, AttributeError):
        return None


def model(root="/"):
    text = _read(root, "/proc/device-tree/model")
    return text.strip("\0\n ") if text else ""


def version():
    """Version de pi-sim : fichier VERSION posé par deploy-pi.sh (hash et
    date), sinon le commit du dépôt."""
    text = _read("/", os.path.join(os.path.dirname(PACKAGE_DIR), "VERSION"))
    if text and text.strip():
        return text.strip()
    try:
        result = subprocess.run(["git", "-C", PACKAGE_DIR, "rev-parse", "--short", "HEAD"],
                                capture_output=True, text=True, timeout=2)
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "?"


class CpuSampler:
    """Charge de toute la machine (%) entre deux appels, d'après /proc/stat.
    Premier appel (ou hors Linux) : None."""

    def __init__(self, root="/"):
        self.root = root
        self._last = None

    def sample(self):
        text = _read(self.root, "/proc/stat")
        if not text:
            return None
        fields = text.splitlines()[0].split()
        if not fields or fields[0] != "cpu":
            return None
        values = [int(v) for v in fields[1:]]
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        total = sum(values)
        last, self._last = self._last, (idle, total)
        if last is None or total <= last[1]:
            return None
        busy = 1 - (idle - last[0]) / (total - last[1])
        return max(0, min(100, round(busy * 100)))


def state_message(root="/", sampler: CpuSampler = None, read_throttled=throttled, process_mb=None,
                  name: str = "") -> bytes:
    """Réponse 0x86 : température i16 (dixièmes de °C), CPU u8 (%), mémoire
    totale u16, disponible u16, pi-sim u16 (Mo), throttling u32, allumé
    depuis u32 (s), charge u16 (centièmes), puis version\\0, modèle\\0,
    nom\\0. Valeur inconnue : 0x7FFF, 0xFF, 0xFFFF ou 0xFFFFFFFF."""
    temp = temperature(root)
    cpu = sampler.sample() if sampler is not None else None
    total, available = memory(root)
    if process_mb is None:
        used = meter.process_memory()
        process_mb = used // meter.MB if used else None
    bits = read_throttled()
    up = uptime(root)
    load = load_average(root)

    def u16(value):
        return (UNKNOWN_U16 if value is None else max(0, min(0xFFFE, int(value)))).to_bytes(2, "little")

    def text(value, limit):
        data = (value or "").encode("utf-8")[:limit]
        return data.decode("utf-8", "ignore").encode("utf-8") + b"\0"

    temp_value = UNKNOWN_TEMP if temp is None else max(-0x7FFE, min(0x7FFE, round(temp * 10)))
    return (bytes([REP_PI_STATE])
            + temp_value.to_bytes(2, "little", signed=True)
            + bytes([UNKNOWN_U8 if cpu is None else cpu])
            + u16(total) + u16(available) + u16(process_mb)
            + (UNKNOWN_U32 if bits is None else bits & 0xFFFFFFFF).to_bytes(4, "little")
            + (UNKNOWN_U32 if up is None else min(up, 0xFFFFFFFE)).to_bytes(4, "little")
            + u16(None if load is None else round(load * 100))
            + text(version(), 48) + text(model(root), 48) + text(name, 16))

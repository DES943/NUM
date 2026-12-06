"""Mesure de la charge (meter.py) : jamais d'exception, « ? » quand une
mesure échoue (un seul avertissement), vraie mesure sous Windows."""

import ctypes
import os
import subprocess
import sys
import time

import pytest

from pisim import meter, video


@pytest.fixture
def warnings(monkeypatch):
    seen = []
    monkeypatch.setattr(meter, "warn", seen.append)
    monkeypatch.setattr(meter, "_warned", set())
    return seen


def test_failing_memory_never_raises(warnings):
    """Comme sous Windows avant correction : ctypes.ArgumentError à la
    mesure de la mémoire. La lecture continue, « ? », un avertissement."""
    def broken():
        raise ctypes.ArgumentError("argument 1: OverflowError: int too long to convert")
    m = meter.ProcessMeter(memory=broken, children=lambda: [os.getpid()])
    for _ in range(3):
        cpu, memory = m.sample()
        assert memory is None and cpu >= 0
    assert len(warnings) == 1 and "mémoire de pi-sim" in warnings[0]
    assert "?" in m.describe()


def test_guarded_functions_return_none(warnings, monkeypatch):
    """Chemin Windows sur un autre système : ctypes.WinDLL n'existe pas,
    la mesure donne None au lieu de planter."""
    if sys.platform == "win32":
        pytest.skip("vrai Windows : voir test_windows_real_measures")
    monkeypatch.setattr(meter.sys, "platform", "win32")
    monkeypatch.setattr(meter, "_WIN32", None)
    assert meter.process_memory() is None
    assert meter.process_memory() is None
    assert meter.child_usage(os.getpid()) is None
    assert meter.total_memory() is None
    assert meter.default_cache_mb() == 200      # mémoire disponible inconnue : la valeur par défaut


def test_ctypes_error_is_caught_once(warnings, monkeypatch):
    """L'erreur de Windows elle-même, levée au fond de process_memory et de
    child_usage : None et un avertissement par mesure, pas d'exception."""
    class Broken:
        def __getattr__(self, name):
            raise ctypes.ArgumentError("argument 1: OverflowError: int too long to convert")
    monkeypatch.setattr(meter.sys, "platform", "win32")
    monkeypatch.setattr(meter, "_win32", lambda: Broken())
    monkeypatch.setattr(meter.os.path, "exists", lambda path: False)
    for _ in range(2):
        assert meter.process_memory() is None
        assert meter.child_usage(1234) is None
    assert len(warnings) == 2 and all("ArgumentError" in w for w in warnings)


def test_unknown_memory_shows_question_mark():
    assert meter.show_mb(None) == "? Mo" and meter.show_mb(12.4) == "12 Mo"
    assert meter.show_mb(None, 6, "") == "     ?"
    data = video.usage_message(10.0, None, 0, 0, 0)
    assert data[3:5] == b"\xff\xff"             # CONSO : mémoire inconnue
    assert video.usage_message(10.0, 1e9, 0, 0, 0)[3:5] == b"\xfe\xff"


@pytest.mark.skipif(sys.platform != "win32", reason="mesures Win32 réelles : Windows seulement")
def test_windows_real_measures(warnings):
    """Les fonctions Win32 avec leurs types : HANDLE 64 bits, mémoire non
    nulle (la colonne « mém » affichait 0)."""
    assert meter.process_memory() > 1024 * 1024
    assert meter.total_memory() > meter.available_memory() > 0
    usage = meter.child_usage(os.getpid())
    assert usage is not None and usage[0] >= 0 and usage[1] > 1024 * 1024
    child = subprocess.Popen([sys.executable, "-c", "import time; x = bytearray(20_000_000); time.sleep(5)"])
    try:
        time.sleep(1.0)
        usage = meter.child_usage(child.pid)
        assert usage is not None and usage[1] > 10 * 1024 * 1024
    finally:
        child.kill()
        child.wait()
    m = meter.ProcessMeter(children=lambda: [os.getpid()])
    m.sample()
    assert m.memory and m.memory > 1024 * 1024
    assert warnings == []

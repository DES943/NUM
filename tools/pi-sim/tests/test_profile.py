"""Profil pi automatique sur une machine de moins de 1 Go, et nombre de
processus de conversion choisi selon la machine."""

import os

from pisim import __main__ as cli
from pisim import fastconv, meter, selftest


def _machine(monkeypatch, megabytes, cores=4):
    monkeypatch.setattr(meter, "total_memory", lambda: megabytes * meter.MB)
    monkeypatch.setattr(os, "cpu_count", lambda: cores)
    # setenv puis delenv : pytest remet l'état d'avant à la fin (apply_pi_profile l'écrit)
    monkeypatch.setenv("PISIM_PROFIL", "")
    monkeypatch.delenv("PISIM_PROFIL")


def test_small_machine_gets_pi_profile(monkeypatch):
    _machine(monkeypatch, 416)                  # Pi Zero 2 W : 512 Mo, 416 visibles
    assert cli.resolve_profile("auto") == "pi"
    assert cli.resolve_profile(None) == "pi"
    assert cli.resolve_profile("pc") == "pc"    # imposé : gardé
    assert fastconv.default_workers() == 1


def test_big_machine_keeps_pc_profile(monkeypatch):
    _machine(monkeypatch, 16384, cores=8)
    assert cli.resolve_profile("auto") == "pc"
    assert cli.resolve_profile("pi") == "pi"
    assert fastconv.default_workers() == 3
    monkeypatch.setenv("PISIM_PROFIL", "pi")
    assert cli.resolve_profile("auto") == "pi"


def test_auto_profile_fills_cache_and_workers(monkeypatch):
    _machine(monkeypatch, 416)
    args = cli.build_parser().parse_args(["library", "--link", "tcp"])
    assert args.profil == "auto"
    cli._apply_engine(args)
    assert args.cache_mo == cli.PI_CACHE_MB and args.workers == cli.PI_WORKERS
    assert os.environ["PISIM_PROFIL"] == "pi"
    explicit = cli.build_parser().parse_args(["library", "--cache-mo", "20", "--workers", "2"])
    cli._apply_engine(explicit)
    assert explicit.cache_mo == 20 and explicit.workers == 2


def test_unknown_total_memory_keeps_pc(monkeypatch):
    _machine(monkeypatch, 0)
    monkeypatch.setattr(meter, "total_memory", lambda: None)
    assert cli.resolve_profile("auto") == "pc"


def test_worker_candidates(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    # 0 : conversion directe, toujours comparée (P8)
    assert selftest.worker_candidates(1) == [0, 1, 2]
    assert selftest.worker_candidates(3) == [0, 1, 2, 3]
    assert selftest.worker_candidates(0) == [0, 1, 2]
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    assert selftest.worker_candidates(1) == [0, 1]


def test_calibration_picks_and_remembers_the_fastest_mode(tmp_path, monkeypatch):
    """P8 : le selftest retient le mode le plus rapide du Pi ; le profil pi
    le prend ensuite par défaut. La conversion directe n'est retenue que si
    elle va nettement plus vite qu'avec un processus."""
    from pisim import fastconv
    monkeypatch.setenv("PISIM_CALIBRATION_DIR", str(tmp_path))
    monkeypatch.setenv("PISIM_PROFIL", "pi")
    assert fastconv.best_workers({0: 52.5, 1: 21.0, 2: 38.7}) == 0      # mesures du Pi avant P8
    assert fastconv.best_workers({0: 52.5, 1: 48.0, 2: 40.0}) == 1      # 1 processus presque aussi vite
    assert fastconv.best_workers({0: 30.0, 1: 31.0, 2: 45.0}) == 2
    assert fastconv.load_calibration() is None
    fastconv.save_calibration(0, {0: 52.5, 1: 21.0}, "160x120-16bits")
    assert fastconv.default_workers() == 0
    assert cli.pi_workers() == 0
    # Une autre machine (ou un autre Python) ne reprend pas ce choix
    monkeypatch.setattr(fastconv, "machine_key", lambda: "autre")
    assert fastconv.load_calibration() is None


def test_linux_pss_parsed(tmp_path, monkeypatch):
    rollup = tmp_path / "smaps_rollup"
    rollup.write_text("00400000-ffff [rollup]\nRss:  80000 kB\nPss:  51234 kB\n")
    real_open = open
    monkeypatch.setattr("builtins.open", lambda path, *a, **k: real_open(rollup, *a, **k)
                        if str(path).endswith("smaps_rollup") else real_open(path, *a, **k))
    assert meter._linux_pss(123) == 51234 * 1024

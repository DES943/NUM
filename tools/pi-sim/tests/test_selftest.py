"""pisim selftest : rapport lisible, code de sortie."""

import pytest

from pisim import selftest


def test_selftest_quick():
    lines = []
    code = selftest.run(lines.append, quick=True)
    text = "\n".join(lines)
    for title in ("Python et modules", "Moteurs", "Mémoire", "USB"):
        assert title in text
    bad = [line for line in lines if line.lstrip().startswith("!! ")]
    assert code == (1 if bad else 0)
    assert "bilan selftest : " in text and f", {len(bad)} !!," in text


def test_selftest_conversion_lines():
    pytest.importorskip("av")
    report = selftest.Report(lambda _: None)
    lines = []
    report.log = lines.append
    selftest.check_conversion(report, workers=0, seconds=2.0, formats=("160x120-16bits",))
    text = "\n".join(lines)
    assert "décodage" in text and "160x120-16bits" in text and "i/s" in text


def test_selftest_skips_the_1080p_memory_test_unless_asked(monkeypatch):
    """Le test 1080p (plusieurs minutes sur le Pi) n'est lancé qu'avec
    --complet ; sans, une ligne « -- » dit comment le lancer."""
    called = []
    monkeypatch.setattr(selftest, "make_test_video", lambda *a, **k: called.append(1) or (_ for _ in ()).throw(
        RuntimeError("pas d'encodage ici")))
    lines = []
    report = selftest.Report(lines.append)
    selftest.check_memory(report)
    assert not called and any("--complet" in line for line in lines)
    selftest.check_memory(selftest.Report(lambda _: None), big=True)
    assert called or selftest.video.decoders().av is None


def test_selftest_checks_the_swap(tmp_path):
    """Point 24 : un Pi sans swap est un « !! »."""
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "swaps").write_text("Filename\tType\tSize\tUsed\tPriority\n/dev/zram0 partition 424956 0 100\n")
    lines = []
    report = selftest.Report(lines.append)
    selftest.check_swap(report, root=str(tmp_path))
    assert report.problems == 0 and any("zram0 414 Mo" in line for line in lines)
    (proc / "swaps").write_text("Filename\tType\tSize\tUsed\tPriority\n")
    selftest.check_swap(report, root=str(tmp_path))
    assert report.problems == 1 and any("aucun swap" in line for line in lines)
    selftest.check_swap(report, root=str(tmp_path / "ailleurs"))   # hors Linux : rien
    assert report.problems == 1


def test_memory_guard_stops_the_1080p_measure():
    """Point 25 : sous le seuil de mémoire disponible, la mesure 1080p est
    arrêtée (processus et sous-processus), pas le Pi."""
    import time
    levels = iter([500, 400, 90] + [90] * 100)
    begin = time.monotonic()
    code = "import time\nfrom concurrent.futures import ProcessPoolExecutor\ntime.sleep(30)\n"
    result = selftest.load_in_fresh_process(
        "x.mp4", guard=lambda: selftest.guard_memory(available=lambda: next(levels) * selftest.meter.MB),
        code=code)
    assert result["aborted"] and "sous 100 Mo" in result["error"]
    assert time.monotonic() - begin < 5


def test_memory_guard_stops_the_encoding(tmp_path):
    pytest.importorskip("av")
    calls = [0]

    def guard():
        calls[0] += 1
        if calls[0] > 3:
            raise selftest.MemoryLow("mémoire disponible 90 Mo, sous 100 Mo")
    with pytest.raises(selftest.MemoryLow):
        selftest.make_test_video(str(tmp_path / "v.mp4"), seconds=2, fps=10, size=(160, 96), guard=guard)
    assert calls[0] == 4


def test_selftest_option_complet():
    from pisim.__main__ import build_parser
    assert build_parser().parse_args(["selftest", "--complet"]).memoire
    assert build_parser().parse_args(["selftest", "--memoire"]).memoire
    assert not build_parser().parse_args(["selftest"]).memoire


def _fake_proc(tmp_path, processes):
    for pid, ppid, cmd in processes:
        folder = tmp_path / "proc" / str(pid)
        folder.mkdir(parents=True)
        (folder / "cmdline").write_bytes(b"\0".join(part.encode() for part in cmd) + b"\0")
        (folder / "stat").write_text(f"{pid} (python3) S {ppid} {pid} 0 0")
    return str(tmp_path)


def test_find_num_link_and_its_workers(tmp_path):
    """Point 26 : le service (python -m pisim library) et ses processus de
    conversion ; jamais le selftest lui-même."""
    root = _fake_proc(tmp_path, [
        (1, 0, ["/sbin/init"]),
        (100, 1, ["/home/pi/NUM/.venv/bin/python", "-m", "pisim", "library", "--profil", "pi"]),
        (101, 100, ["/home/pi/NUM/.venv/bin/python", "-c", "from multiprocessing.spawn import spawn_main"]),
        (102, 100, ["/home/pi/NUM/.venv/bin/python", "-c", "from multiprocessing.spawn import spawn_main"]),
        (200, 1, ["bash"]),
        (201, 200, ["/home/pi/NUM/.venv/bin/python", "-m", "pisim", "selftest"]),
    ])
    found = [pid for pid, _ in selftest.find_num_link(root, me=201)]
    assert found == [100, 101, 102]
    assert selftest.find_num_link(str(tmp_path / "rien")) == []


def test_num_link_paused_then_resumed(tmp_path, monkeypatch):
    import signal
    root = _fake_proc(tmp_path, [
        (100, 1, ["python", "-m", "pisim", "library"]),
        (101, 100, ["python", "-c", "worker"]),
    ])
    sent, guards, lines = [], [], []

    class Guard:
        def terminate(self):
            guards.append("fin")
    pause = selftest.NumLinkPause(lines.append, root=root, kill=lambda pid, sig: sent.append((pid, sig)),
                                  spawn=lambda argv: guards.append(argv) or Guard())
    with pause:
        assert sent == [(100, signal.SIGSTOP), (101, signal.SIGSTOP)]
        assert guards[0][-2:] == ["100", "101"]          # la garde relancera ces deux-là
    assert sent[2:] == [(100, signal.SIGCONT), (101, signal.SIGCONT)]
    assert guards[-1] == "fin" and "num-link relancé" in lines[-1]


def test_guard_resumes_when_the_selftest_dies():
    """La garde envoie SIGCONT quand son parent n'existe plus."""
    import signal
    import subprocess
    import sys
    import time
    if not hasattr(signal, "SIGSTOP"):
        pytest.skip("pas de SIGSTOP")
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.3)"])
    try:
        sleeper.send_signal(signal.SIGSTOP)
        guard = subprocess.Popen([sys.executable, "-c", selftest.GUARD_CODE, str(parent.pid), str(sleeper.pid)])
        parent.wait()
        guard.wait(timeout=5)
        assert sleeper.poll() is None          # toujours là, et relancé (SIGCONT ne le tue pas)
    finally:
        sleeper.kill()

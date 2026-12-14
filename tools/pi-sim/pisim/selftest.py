"""`python -m pisim selftest` : vérifie une installation (Pi, PC, clé
portable) sans calculatrice, en une minute environ.

1. Python et modules : pillow, lz4, pyusb + libusb (obligatoires), PyAV et
   numpy (facultatifs).
2. Moteurs : module natif des tuiles (compilé au premier usage), numpy,
   décodage H.264 matériel (h264_v4l2m2m) essayé sur une vraie vidéo.
3. Conversion : une vidéo de test (10 s, générée), chaque format converti
   par le chemin de la lecture ; images/s atteintes sur un cœur et avec
   les processus de conversion, comparées aux 15 images/s par défaut.
   Puis le nombre de processus de conversion : 1, 2 et le choix par
   défaut comparés (Pi : 1, deux allaient moins vite).
4. Mémoire du système et de pi-sim, cache choisi, coût de chaque module ;
   avec --memoire seulement, le pic pendant la conversion d'une vidéo
   1080p générée (processus de conversion compris ; profil pi : 150 Mo au
   plus). Long sur le Pi (400 images 1080p à encoder) : à lancer après un
   changement de la conversion, pas à chaque vérification.
5. USB : libusb trouvé, calculatrice branchée ou non (et, sous Linux,
   l'accès sans root : règle udev).

Chaque ligne commence par « ok », « !! » (à corriger) ou « -- »
(facultatif absent). Code de sortie 0 si rien n'est à corriger.
"""

import os
import platform
import sys
import tempfile
import time

from . import meter, native, video

OK, BAD, SKIP = "ok", "!!", "--"


class Report:
    def __init__(self, log):
        self.log = log
        self.problems = 0
        self.counts = {OK: 0, BAD: 0, SKIP: 0}

    def line(self, state, text):
        if state == BAD:
            self.problems += 1
        self.counts[state] = self.counts.get(state, 0) + 1
        self.log(f"  {state} {text}")

    def tally(self) -> str:
        """Ligne finale lue par install-pi.sh (les lignes du journal portent
        une heure devant, d'où un compte explicite plutôt qu'un grep)."""
        return (f"bilan selftest : {self.counts[OK]} ok, {self.counts[BAD]} !!, "
                f"{self.counts[SKIP]} --")

    def title(self, text):
        self.log("")
        self.log(text)


# --- num-link pendant le selftest (point 26) ---

def _proc_entries(root="/"):
    """[(pid, ppid, uid, cmdline)] d'après /proc ; [] hors Linux."""
    folder = os.path.join(root, "proc")
    try:
        names = [n for n in os.listdir(folder) if n.isdigit()]
    except OSError:
        return []
    entries = []
    for name in names:
        base = os.path.join(folder, name)
        try:
            with open(os.path.join(base, "cmdline"), "rb") as f:
                cmdline = [part.decode("utf-8", "replace") for part in f.read().split(b"\0") if part]
            with open(os.path.join(base, "stat"), encoding="ascii", errors="replace") as f:
                stat = f.read()
            ppid = int(stat[stat.rindex(")") + 2:].split()[1])
            uid = os.stat(base).st_uid
        except (OSError, ValueError, IndexError):
            continue
        entries.append((int(name), ppid, uid, cmdline))
    return entries


def find_num_link(root="/", me=None):
    """Processus du service num-link (python -m pisim library) et leurs
    descendants (processus de conversion) : [(pid, uid)], le service
    d'abord ; jamais ce processus-ci ni ses parents."""
    me = os.getpid() if me is None else me
    entries = _proc_entries(root)
    by_pid = {pid: (ppid, uid, cmd) for pid, ppid, uid, cmd in entries}
    mine = set()
    pid = me
    while pid in by_pid and pid not in mine:
        mine.add(pid)
        pid = by_pid[pid][0]
    roots = sorted(pid for pid, (ppid, uid, cmd) in by_pid.items()
             if pid not in mine and "pisim" in cmd and "library" in cmd and "-m" in cmd)
    found, todo = [], list(roots)
    while todo:
        pid = todo.pop(0)
        if any(pid == p for p, _ in found):
            continue
        found.append((pid, by_pid[pid][1]))
        todo += sorted(child for child, (ppid, _, _) in by_pid.items() if ppid == pid and child not in mine)
    return found


GUARD_CODE = """import os, signal, sys, time
parent, pids = int(sys.argv[1]), [int(p) for p in sys.argv[2:]]
while True:
    try:
        os.kill(parent, 0)
    except OSError:
        break
    time.sleep(0.5)
for pid in pids:
    try:
        os.kill(pid, signal.SIGCONT)
    except OSError:
        pass
"""


class NumLinkPause:
    """Met num-link en pause (SIGSTOP, lui et ses processus de conversion)
    pendant les mesures : il prenait sa part du processeur (320x240 16
    bits mesuré à 7 i/s au lieu de 16). Un petit processus de garde le
    relance (SIGCONT) si le selftest meurt sans le faire. Seulement les
    processus du même compte (ou en root)."""

    def __init__(self, log, root="/", kill=os.kill if hasattr(os, "kill") else None, spawn=None):
        self.log, self.root, self._kill = log, root, kill
        self._spawn = spawn
        self.paused = []
        self.refused = []
        self._guard = None

    def __enter__(self):
        import signal
        found = find_num_link(self.root)
        if not found or self._kill is None or not hasattr(signal, "SIGSTOP"):
            return self
        uid = os.getuid() if hasattr(os, "getuid") else None
        allowed = [pid for pid, owner in found if uid == 0 or owner == uid]
        self.refused = [pid for pid, owner in found if pid not in allowed]
        if not allowed:
            return self
        self._start_guard(allowed)
        for pid in allowed:
            try:
                self._kill(pid, signal.SIGSTOP)
                self.paused.append(pid)
            except OSError:
                self.refused.append(pid)
        return self

    def _start_guard(self, pids):
        import subprocess
        argv = [sys.executable, "-c", GUARD_CODE, str(os.getpid())] + [str(p) for p in pids]
        spawn = self._spawn or (lambda a: subprocess.Popen(a, start_new_session=True,
                                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        try:
            self._guard = spawn(argv)
        except OSError:
            self._guard = None

    def __exit__(self, *exc):
        import signal
        for pid in self.paused:
            try:
                self._kill(pid, signal.SIGCONT)
            except OSError:
                pass
        if self.paused:
            self.log("num-link relancé (fin de la pause)")
        guard, self._guard = self._guard, None
        if guard is not None:
            try:
                guard.terminate()
            except OSError:
                pass
        return False


def _module(name):
    try:
        return __import__(name)
    except Exception as error:      # ImportError, DLL refusée…
        return error


def check_modules(report):
    report.title("Python et modules")
    version = sys.version.split()[0]
    report.line(OK if sys.version_info >= (3, 9) else BAD,
                f"Python {version} ({platform.machine()}, {platform.system()} {platform.release()})")
    for name, label, required in (("PIL", "Pillow", True), ("lz4", "lz4", True), ("usb", "pyusb", True),
                                  ("av", "PyAV (vraies vidéos)", False), ("numpy", "numpy", False)):
        module = _module(name)
        if isinstance(module, Exception):
            report.line(BAD if required else SKIP, f"{label} : absent ({module})")
        else:
            report.line(OK, f"{label} {getattr(module, '__version__', '')}".rstrip())
    report.line(OK, f"décodeurs : {video.decoders().describe()}")


def check_engines(report):
    report.title("Moteurs")
    try:
        lib = native.native()
        report.line(OK, f"module natif des tuiles : {lib.path}"
                    + ("" if lib.lz4_ok else " (LZ4 par python-lz4 : version différente)"))
    except native.NativeUnavailable as error:
        report.line(SKIP, f"module natif indisponible ({error}) : numpy ou Python, même sortie")
    report.line(OK, native.describe())


MEMORY_FLOOR_MB = 100       # test 1080p : interrompu sous cette mémoire disponible (point 25)
MEMORY_START_MB = 180       # … et pas lancé sous celle-ci


class MemoryLow(Exception):
    """Mémoire disponible sous le seuil : test interrompu."""


def memory_left_mb(available=None):
    value = (available or meter.available_memory)()
    return None if value is None else value / meter.MB


def guard_memory(floor_mb=MEMORY_FLOOR_MB, available=None) -> None:
    left = memory_left_mb(available)
    if left is not None and left < floor_mb:
        raise MemoryLow(f"mémoire disponible {left:.0f} Mo, sous {floor_mb} Mo")


def make_test_video(path, seconds=10, fps=30, size=(640, 360), progress=None, guard=None):
    """Vidéo de test : H.264 si un encodeur existe (le décodeur matériel
    du Pi s'essaie dessus), sinon MPEG-4 ; fond qui change, carré qui
    bouge, bandes noires."""
    av = video.decoders().av
    Image = video._pil()
    container = av.open(path, "w")
    codec = None
    for name in ("libx264", "h264_v4l2m2m", "libopenh264", "mpeg4"):
        try:
            stream = container.add_stream(name, rate=fps)
            stream.width, stream.height, stream.pix_fmt = size[0], size[1], "yuv420p"
            stream.codec_context.gop_size = fps * 2
            if name == "mpeg4":
                stream.codec_context.bit_rate = 2_000_000
            if name == "libx264":
                stream.options = {"preset": "ultrafast"}    # 1080p : quelques secondes sur le Pi
            codec = name
            break
        except Exception:
            continue
    if codec is None:
        container.close()
        raise video.VideoError("aucun encodeur vidéo dans ce PyAV")
    band = size[1] // 8
    from PIL import ImageChops
    # Texture qui défile (toutes les tuiles changent, comme un travelling)
    noise = Image.effect_noise((size[0] // 4, (size[1] - 2 * band) // 4), 40).resize(
        (size[0], size[1] - 2 * band), Image.BILINEAR)
    gradient = Image.linear_gradient("L").resize(noise.size)
    texture = Image.merge("RGB", (ImageChops.add(noise, gradient, 2.0), noise, gradient))
    frame_count = seconds * fps
    try:
        if progress is not None:
            progress(0, frame_count)
        for i in range(frame_count):
            image = Image.new("RGB", size, (0, 0, 0))
            image.paste(ImageChops.offset(texture, 3 * i, i), (0, band))
            for k in range(3):
                x = (17 * k + 6 * i) % (size[0] - 60)
                image.paste(Image.new("RGB", (48, 48), (250, 200 - 60 * k, 60 * k)), (x, band + 20 + 70 * k))
            for packet in stream.encode(av.VideoFrame.from_image(image)):
                container.mux(packet)
            if guard is not None:
                guard()                     # MemoryLow : arrêt propre (le fichier est refermé)
            done = i + 1
            if progress is not None and done < frame_count and done % max(1, fps // 2) == 0:
                progress(done, frame_count)
        for packet in stream.encode():
            container.mux(packet)
    finally:
        container.close()
    if progress is not None:
        progress(frame_count, frame_count)
    return codec


def pool_rate(path, name, fps, seconds, workers):
    """Images/s converties par le chemin de la lecture (Cache) avec ce
    nombre de processus de conversion ; (images/s, erreur)."""
    from . import convert
    cache = convert.Cache(200, workers=workers, log=lambda _: None)
    try:
        cache.start_workers()
        began = time.perf_counter()
        entry, _ = cache.open(path, name, fps, True, "bayer")
        end_ms = seconds * 1000
        while not entry.complete and entry.error is None and entry.converted_ms < end_ms:
            with entry.lock:
                entry.lock.wait(0.05)
        wall = time.perf_counter() - began
        rate = sum(1 for r in entry.records if r[0] < end_ms) / max(wall, 1e-6)
        return rate, entry.error
    finally:
        cache.close()


def worker_candidates(default):
    """Modes comparés : 0 (conversion directe, dans le processus principal),
    1 et 2 processus (sans dépasser cœurs - 1), et le choix par défaut."""
    most = max(1, (os.cpu_count() or 1) - 1)
    return sorted({0} | {n for n in (1, 2) if n <= most} | {default})


# Le lien vers la calculatrice ne porte pas plus : en 320x240, l'USB plafonne
# vers 14 i/s (mesuré sur le Pi : 7,3 à 13,8 i/s, 556 à 579 Ko/s)
LINK_LIMIT_FPS = {"320x240-16bits": 12, "320x240-yuv420": 12, "320x240-palette": 15}


def calibrate(report, path, default, fps=15, seconds=10.0, name="160x120-16bits", imposed=False):
    """P8 : le mode de conversion le plus rapide ici (direct, 1 ou 2
    processus), mesuré par le chemin de la lecture ; retenu pour cette
    machine (fastconv.save_calibration) sauf si --workers l'impose.
    Renvoie le mode à utiliser, ou None si la mesure a échoué."""
    rates = {}
    for n in worker_candidates(default):
        rate, error = pool_rate(path, name, fps, seconds, n)
        if error:
            report.line(BAD, f"{name} en {fastconv_describe(n)} : {error}")
            return None
        rates[n] = rate
    best = _best(rates)
    text = ", ".join(f"{'direct' if n == 0 else f'{n} processus'} {rate:.1f} i/s" for n, rate in rates.items())
    if imposed:
        if rates[default] >= 0.9 * rates[best]:
            report.line(OK, f"mode de conversion ({name}) : {text} ; {fastconv_describe(default)} imposé, le bon choix")
        else:
            report.line(SKIP, f"mode de conversion ({name}) : {text} ; {fastconv_describe(default)} imposé, "
                              f"mais {fastconv_describe(best)} va plus vite ici (--workers {best})")
        return default
    from . import fastconv
    if os.environ.get("PISIM_PROFIL") != "pi":
        # Profil pc : le choix par défaut (cœurs - 1) vaut pour les grosses
        # vidéos ; la petite vidéo de test ne le départage pas
        report.line(OK, f"mode de conversion ({name}) : {text} ; {fastconv_describe(default)} par défaut "
                        "(profil pc ; le profil pi retient le plus rapide)")
        return default
    try:
        where = fastconv.save_calibration(best, rates, name)
        saved = f" ; retenu pour ce Pi ({where})"
    except OSError as error:
        saved = f" ; pas enregistré ({error})"
    report.line(OK, f"mode de conversion ({name}) : {text} -> {fastconv_describe(best)}{saved}")
    return best


def _best(rates):
    from . import fastconv
    return fastconv.best_workers(rates)


def fastconv_describe(workers):
    from . import fastconv
    return fastconv.describe_workers(workers)


def check_conversion(report, workers=None, seconds=10.0, fps=15, formats=None, source=None, imposed=False):
    from . import convert, fastconv
    report.title("Conversion (" + (os.path.basename(source) if source else "vidéo de test générée") + ")")
    if video.decoders().av is None:
        report.line(SKIP, "PyAV absent : seuls les GIF, PNG animés, dossiers d'images et .numv sont lus")
        return
    folder = tempfile.mkdtemp(prefix="pisim-selftest-")
    path = source or os.path.join(folder, "test.mp4")
    try:
        if source is None:
            try:
                codec = make_test_video(path, seconds=int(seconds))
            except Exception as error:
                report.line(BAD, f"vidéo de test impossible : {error}")
                return
        else:
            codec = "fichier donné"
        decoder = fastconv.describe_decoder(path)
        hardware = decoder.startswith("matériel")
        on_pi = platform.machine() in ("aarch64", "armv7l") and os.path.exists("/proc/device-tree/model")
        report.line(OK, f"vidéo : {codec}, {seconds:g} s mesurées ; décodage {decoder} ; "
                        f"processus démarrés en {fastconv.pool_context().get_start_method()}")
        if on_pi and not hardware and codec != "mpeg4":
            report.line(BAD, "Raspberry Pi sans décodage H.264 matériel : vérifier ffmpeg (h264_v4l2m2m) "
                             "et /dev/video10")
        # workers : celui du profil (pi : calibration, sinon 1), ou --workers (imposé)
        workers = fastconv.default_workers() if workers is None else workers
        chosen = calibrate(report, path, workers, fps=fps, seconds=seconds, imposed=imposed)
        if chosen is None:
            return
        rows = []
        for name in formats or ("160x120-16bits", "320x240-16bits", "320x240-yuv420", "160x120-palette"):
            job = {"path": path, "format": name, "fps": fps, "delta": True, "dither": "bayer", "crop": None,
                   "n0": 0, "n1": int(seconds * fps), "threads": 1, "tolerance": 3.0, "hc": True}
            began = time.perf_counter()
            try:
                result = fastconv.convert_chunk(job)
            except Exception as error:
                report.line(BAD, f"{name} : conversion impossible ({error})")
                continue
            one = len(result["records"]) / max(1e-6, time.perf_counter() - began)
            rate, error = pool_rate(path, name, fps, seconds, chosen)
            rows.append((name, one, rate, error))
        for name, one, rate, error in rows:
            if error:
                report.line(BAD, f"{name} : {error}")
                continue
            need = min(fps, LINK_LIMIT_FPS.get(name, fps))
            limited = need < fps
            if rate >= fps * 1.2:
                state, verdict = OK, "jouable"
            elif rate >= fps:
                state, verdict = SKIP, "juste"
            elif rate >= need:
                state, verdict = OK, f"au-dessus des ~{need} i/s que l'USB porte en 320x240"
            else:
                state, verdict = BAD, "préparation pendant la lecture"
            report.line(state, f"{name:<16} {one:6.1f} i/s sur un cœur, {rate:6.1f} i/s en "
                               f"{fastconv_describe(chosen)} (besoin : {need if limited else fps}) : {verdict}")
    finally:
        for name in os.listdir(folder):
            try:
                os.unlink(os.path.join(folder, name))
            except OSError:
                pass
        try:
            os.rmdir(folder)
        except OSError:
            pass


MEMORY_TARGET_MB = 150          # profil pi : pi-sim en tout, processus de conversion compris
MODULES = (("Pillow", "PIL.Image"), ("lz4", "lz4.frame"), ("numpy", "numpy"), ("PyAV (FFmpeg)", "av"),
           ("pyusb", "usb.core"), ("pi-sim (lecture)", "pisim.library"))


def module_costs():
    """Mémoire ajoutée par chaque module, importé seul dans un Python neuf
    (Mo) ; None si la mesure est impossible. Python seul : clé « Python »."""
    import subprocess
    code = ("import importlib, sys\n"
            "from pisim import meter\n"
            "base = meter.process_memory()\n"
            "if sys.argv[1] != '-':\n"
            "    importlib.import_module(sys.argv[1])\n"
            "print(base, meter.process_memory())\n")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    costs = {}
    for label, module in (("Python", "-"),) + MODULES:
        try:
            out = subprocess.run([sys.executable, "-c", code, module], cwd=root, capture_output=True,
                                 text=True, timeout=60).stdout.split()
            base, after = int(out[0]), int(out[1])
        except Exception:
            costs[label] = None
            continue
        costs[label] = (base if module == "-" else after - base) / meter.MB
    return costs


def measure_load(path, fmt_name="320x240-16bits", fps=15, cache_mb=None, workers=None, period=0.1,
                 timeout=120.0):
    """Convertit path comme pendant une lecture (Cache, processus de
    conversion) jusqu'à remplir le cache ou finir, en relevant la mémoire
    toutes les period s. Rend le pic : total, processus principal, processus
    de conversion et cache (Mo), et le nombre d'images converties."""
    from . import convert
    cache_mb = cache_mb or meter.default_cache_mb()
    cache = convert.Cache(cache_mb, workers=workers, log=lambda _: None)
    probe = meter.ProcessMeter(children=cache.worker_pids)
    peak = {"total": 0.0, "main": 0.0, "workers": 0.0, "cache": 0.0}
    try:
        cache.start_workers()
        entry, _ = cache.open(path, fmt_name, fps, True, "bayer")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            main = meter.process_memory() or 0
            probe.sample()
            children = probe._child_rss
            total = main + children
            if total / meter.MB > peak["total"]:
                peak = {"total": total / meter.MB, "main": main / meter.MB, "workers": children / meter.MB,
                        "cache": cache.bytes / meter.MB}
            if entry.complete or entry.error is not None or cache.bytes >= cache.limit_bytes * 0.98:
                break
            time.sleep(period)
        peak["images"] = entry.images
        peak["error"] = entry.error
        peak["workers_count"] = cache.workers
        peak["limit"] = cache_mb
        return peak
    finally:
        cache.close()


def check_memory(report, quick=False, seconds=16.0, big=False):
    report.title("Mémoire")
    total, available = meter.total_memory(), meter.available_memory()
    pi = os.environ.get("PISIM_PROFIL") == "pi"
    report.line(OK if total else SKIP, f"système : {meter.show_mb(total / meter.MB if total else None)}, "
                                       f"disponible {meter.show_mb(available / meter.MB if available else None)}"
                                       + (" ; profil pi" if pi else " ; profil pc"))
    from . import fastconv
    from .__main__ import PI_CACHE_MB
    if pi:
        from .__main__ import pi_workers
        report.line(OK, f"profil pi : cache {PI_CACHE_MB} Mo, {fastconv.describe_workers(pi_workers())} "
                        f"(automatique sous 1 Go de mémoire)")
    else:
        report.line(OK, f"cache par défaut : {meter.default_cache_mb()} Mo, "
                        f"{fastconv.describe_workers(fastconv.default_workers())} (profil pi : {PI_CACHE_MB} Mo ; "
                        f"automatique sous 1 Go de mémoire)")
    check_swap(report)
    used = meter.process_memory()
    report.line(OK, f"pi-sim maintenant : {meter.show_mb(used / meter.MB if used else None)}"
                    + (" (Pss : bibliothèques partagées divisées entre processus)"
                       if sys.platform.startswith("linux") else ""))
    costs = module_costs()
    if costs.get("Python") is not None:
        report.line(OK, "modules, chacun seul : " + ", ".join(
            f"{label} {meter.show_mb(cost)}" for label, cost in costs.items()))
    if not big:
        report.line(SKIP, "pic de mémoire d'une conversion 1080p : non mesuré (pisim selftest --complet, "
                          "plusieurs minutes sur le Pi)")
        return
    if video.decoders().av is None:
        report.line(SKIP, "pic de mémoire d'une conversion 1080p : PyAV absent")
        return
    left = memory_left_mb()
    if left is not None and left < MEMORY_START_MB:
        report.line(SKIP, f"pic de mémoire d'une conversion 1080p : pas lancé, {left:.0f} Mo disponibles "
                          f"(il en faut {MEMORY_START_MB} ; num-link ou une autre conversion tourne ?)")
        return
    folder = tempfile.mkdtemp(prefix="pisim-memoire-")
    path = os.path.join(folder, "test-1080p.mp4")
    try:
        try:
            # Assez d'images pour remplir le cache du profil pi en 320x240
            # 16 bits (~77 Ko par image de cette vidéo bruitée)
            make_test_video(
                path, seconds=int(seconds), fps=25, size=(1920, 1080),
                progress=lambda done, total: report.log(f"Test 1080p : encodage {done}/{total} images"),
                guard=guard_memory,
            )
        except MemoryLow as error:
            report.line(BAD, f"test 1080p interrompu pendant l'encodage : {error}")
            return
        except Exception as error:
            report.line(SKIP, f"vidéo 1080p de test impossible : {error}")
            return
        report.log("Test 1080p : mesure de la mémoire")
        load = load_in_fresh_process(path)
        if load is not None and load.get("aborted"):
            report.line(BAD, f"test 1080p interrompu pendant la conversion : {load['error']} (pic trop haut "
                             "pour ce Pi ; num-link tourne ?)")
            return
        if load is None or load.get("error"):
            report.line(BAD, f"conversion 1080p : {(load or {}).get('error') or 'mesure impossible'}")
            return
        text = (f"1080p ({load['decoder']}) vers 320x240-16bits, {load['images']} images : pic "
                f"{load['total']:.0f} Mo = principal {load['main']:.0f} (dont cache {load['cache']:.0f} sur "
                f"{load['limit']}) + {load['workers_count']} processus de conversion {load['workers']:.0f}")
        if pi:
            state = OK if load["total"] <= MEMORY_TARGET_MB else BAD
            report.line(state, text + f" (objectif profil pi : {MEMORY_TARGET_MB} Mo)")
        else:
            report.line(OK, text)
    finally:
        import shutil
        shutil.rmtree(folder, ignore_errors=True)


def load_in_fresh_process(path, fps=30, guard=guard_memory, timeout=600.0, code=None):
    """measure_load dans un Python neuf, avec les réglages du profil
    courant (comme le service num-link : rien d'autre n'a encore tourné
    dans ce processus) ; dict ou None. guard() est appelé 5 fois par
    seconde : MemoryLow arrête le processus et ses processus de conversion
    (point 25) et rend {"error", "aborted": True}."""
    import json
    import subprocess
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = code or ("import json, sys\n"
                    "from pisim import selftest\n"
                    "print(json.dumps(selftest.load_report(sys.argv[1], int(sys.argv[2]))))\n")
    import signal
    try:
        process = subprocess.Popen([sys.executable, "-c", code, path, str(fps)], cwd=root,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                   start_new_session=os.name != "nt")
    except OSError:
        return None

    def stop():
        # Le processus et ses processus de conversion (même groupe)
        try:
            if os.name != "nt":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        except OSError:
            pass
        process.wait()
    deadline = time.monotonic() + timeout
    while process.poll() is None:
        try:
            guard()
        except MemoryLow as error:
            stop()
            return {"error": str(error), "aborted": True}
        if time.monotonic() > deadline:
            stop()
            return None
        time.sleep(0.2)
    try:
        return json.loads(process.stdout.read().strip().splitlines()[-1])
    except Exception:
        return None


def load_report(path, fps=30) -> dict:
    """Pic de mémoire d'une conversion avec les réglages du profil courant
    (PISIM_PROFIL hérité ; sur une machine de moins de 1 Go : profil pi)."""
    from . import fastconv
    from .__main__ import PI_CACHE_MB
    pi = os.environ.get("PISIM_PROFIL") == "pi" or meter.low_memory_machine()
    if pi:
        os.environ["PISIM_PROFIL"] = "pi"
    from .__main__ import pi_workers
    load = measure_load(path, fps=fps, cache_mb=PI_CACHE_MB if pi else None,
                        workers=pi_workers() if pi else fastconv.default_workers())
    load["decoder"] = fastconv.describe_decoder(path)
    return load


def read_swaps(root="/"):
    """[(périphérique, Mo)] d'après /proc/swaps ; None hors Linux."""
    try:
        with open(os.path.join(root, "proc/swaps"), encoding="ascii") as f:
            lines = f.read().splitlines()[1:]
    except OSError:
        return None
    swaps = []
    for line in lines:
        fields = line.split()
        if len(fields) >= 3 and fields[2].isdigit():
            swaps.append((fields[0], int(fields[2]) // 1024))
    return swaps


def check_swap(report, root="/"):
    """Point 24 : le Pi doit avoir un swap (zram) ; sans lui, une grosse
    conversion remplit la mémoire et le Pi se fige."""
    swaps = read_swaps(root)
    if swaps is None:
        return
    if swaps:
        report.line(OK, "swap : " + ", ".join(f"{name} {size} Mo" for name, size in swaps))
    else:
        report.line(BAD, "aucun swap : la mémoire pleine fige le Pi (sudo systemctl start num-swap, "
                         "ou relancer install-pi.sh)")


def check_usb(report):
    from . import link_usb
    report.title("USB")
    try:
        import usb.core
    except Exception as error:
        report.line(BAD, f"pyusb absent ({error})")
        return
    backend = link_usb._backend()
    try:
        device = usb.core.find(idVendor=link_usb.VENDOR_ID, idProduct=link_usb.PRODUCT_ID, backend=backend)
    except usb.core.NoBackendError:
        report.line(BAD, "libusb introuvable (pip install -r requirements.txt, ou apt install libusb-1.0-0)")
        return
    except Exception as error:
        report.line(BAD, f"recherche USB impossible : {error}")
        return
    report.line(OK, "libusb trouvé")
    if device is None:
        report.line(SKIP, "pas de calculatrice NUM Link branchée (ouvrir Discussion, Fichiers ou Vidéo "
                          "sur la calculatrice pour la voir)")
        return
    version = f"{device.bcdDevice >> 8}.{device.bcdDevice & 0xFF:02x}"
    report.line(OK, f"calculatrice NUM Link branchée (bcdDevice {version})")
    if sys.platform.startswith("linux"):
        try:
            device.get_active_configuration()
            report.line(OK, "accès sans root")
        except Exception as error:
            report.line(BAD, f"accès refusé ({error}) : règle udev manquante "
                             "(tools/pi-sim/pi/99-num-link.rules, voir install-pi.sh)")


def check_bluetooth(report, root="/"):
    """Adaptateur Bluetooth du Pi débloqué (rfkill) ; rien à dire ailleurs."""
    from . import ble
    state = ble.rfkill_state(root)
    if state is None:
        return
    report.title("Bluetooth")
    reason = ble.blocked_reason(root)
    if reason:
        report.line(BAD, reason)
    else:
        report.line(OK, "adaptateur débloqué (rfkill)")
    try:
        import bless  # noqa: F401
        report.line(OK, "bless présent (le Pi peut annoncer le service NUM Link)")
    except Exception:
        report.line(SKIP, "bless absent : Bluetooth indisponible (Wi-Fi seulement)")


def run(log=print, workers=None, seconds=10.0, quick=False, source=None, imposed=False, memory=False) -> int:
    report = Report(log)
    log("pisim selftest")
    with NumLinkPause(log) as pause:
        return _run(report, log, pause, workers, seconds, quick, source, imposed, memory)


def _run(report, log, pause, workers, seconds, quick, source, imposed, memory) -> int:
    if pause.paused:
        report.title("num-link")
        report.line(OK, f"num-link tournait : mis en pause pendant les mesures ({len(pause.paused)} processus ; "
                        "la calculatrice perd le module jusqu'à la fin, puis il reprend)")
    if pause.refused:
        report.title("num-link")
        report.line(SKIP, "attention : num-link tourne et n'a pas pu être mis en pause (autre compte) : "
                          "mesures de conversion et de mémoire faussées (sudo systemctl stop num-link, "
                          "ou lancer num selftest avec le compte du service)")
    check_modules(report)
    check_engines(report)
    if quick:
        report.title("Conversion")
        report.line(SKIP, "sautée (--rapide)")
    else:
        check_conversion(report, workers=workers, seconds=seconds, source=source, imposed=imposed)
    check_memory(report, quick=quick, big=memory)
    check_usb(report)
    check_bluetooth(report)
    log("")
    log(report.tally())
    log("tout est prêt" if report.problems == 0 else
        f"{report.problems} point{'s' if report.problems > 1 else ''} à corriger (lignes « !! »)")
    return 0 if report.problems == 0 else 1

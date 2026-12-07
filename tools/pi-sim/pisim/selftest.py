"""`python -m pisim selftest` : vérifie une installation (Pi, PC, clé
portable) sans calculatrice, en une minute environ.

1. Python et modules : pillow, lz4, pyusb + libusb (obligatoires), PyAV et
   numpy (facultatifs).
2. Moteurs : module natif des tuiles (compilé au premier usage), numpy,
   décodage H.264 matériel (h264_v4l2m2m) essayé sur une vraie vidéo.
3. Conversion : une vidéo de test (10 s, générée), chaque format converti
   par le chemin de la lecture ; images/s atteintes sur un cœur et avec
   les processus de conversion, comparées aux 15 images/s par défaut.
4. Mémoire du système et de pi-sim, cache choisi.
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

    def line(self, state, text):
        if state == BAD:
            self.problems += 1
        self.log(f"  {state} {text}")

    def title(self, text):
        self.log("")
        self.log(text)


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


def make_test_video(path, seconds=10, fps=30, size=(640, 360)):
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
    try:
        for i in range(seconds * fps):
            image = Image.new("RGB", size, (0, 0, 0))
            image.paste(ImageChops.offset(texture, 3 * i, i), (0, band))
            for k in range(3):
                x = (17 * k + 6 * i) % (size[0] - 60)
                image.paste(Image.new("RGB", (48, 48), (250, 200 - 60 * k, 60 * k)), (x, band + 20 + 70 * k))
            for packet in stream.encode(av.VideoFrame.from_image(image)):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    finally:
        container.close()
    return codec


def check_conversion(report, workers=None, seconds=10.0, fps=15, formats=None, source=None):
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
        report.line(OK, f"vidéo : {codec}, {seconds:g} s mesurées ; décodage {decoder}")
        if on_pi and not hardware and codec != "mpeg4":
            report.line(BAD, "Raspberry Pi sans décodage H.264 matériel : vérifier ffmpeg (h264_v4l2m2m) "
                             "et /dev/video10")
        workers = fastconv.default_workers() if workers is None else workers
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
                error = entry.error
            finally:
                cache.close()
            rows.append((name, one, rate, error))
        for name, one, rate, error in rows:
            if error:
                report.line(BAD, f"{name} : {error}")
                continue
            state = OK if rate >= fps * 1.2 else (SKIP if rate >= fps else BAD)
            verdict = "jouable" if rate >= fps * 1.2 else ("juste" if rate >= fps else "préparation pendant la lecture")
            report.line(state, f"{name:<16} {one:6.1f} i/s sur un cœur, {rate:6.1f} i/s avec {workers} "
                               f"processus (besoin : {fps}) : {verdict}")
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


def check_memory(report):
    report.title("Mémoire")
    total, available = meter.total_memory(), meter.available_memory()
    report.line(OK if total else SKIP, f"système : {meter.show_mb(total / meter.MB if total else None)}, "
                                       f"disponible {meter.show_mb(available / meter.MB if available else None)}")
    report.line(OK, f"cache par défaut : {meter.default_cache_mb()} Mo "
                    f"(--profil pi : 64 Mo, 2 processus de conversion)")
    used = meter.process_memory()
    report.line(OK, f"pi-sim maintenant : {meter.show_mb(used / meter.MB if used else None)}")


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


def run(log=print, workers=None, seconds=10.0, quick=False, source=None) -> int:
    report = Report(log)
    log("pisim selftest")
    check_modules(report)
    check_engines(report)
    if quick:
        report.title("Conversion")
        report.line(SKIP, "sautée (--rapide)")
    else:
        check_conversion(report, workers=workers, seconds=seconds, source=source)
    check_memory(report)
    check_usb(report)
    log("")
    log("tout est prêt" if report.problems == 0 else
        f"{report.problems} point{'s' if report.problems > 1 else ''} à corriger (lignes « !! »)")
    return 0 if report.problems == 0 else 1

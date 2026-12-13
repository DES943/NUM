"""Conversion rapide des vraies vidéos (PyAV), sur plusieurs processus.

Avant (convert.Converter, un fil) : décodage PyAV, `to_image` (swscale vers
RGB24 à 2 fois la taille), recadrage et agrandissement par Pillow, couleurs
par Pillow (RGB565 par `point` et `merge`, YUV par `convert("YCbCr")`), puis
tuiles, delta et LZ4 en Python, le tout dans un seul fil (le GIL : un cœur
au plus).

Maintenant :
- Recadrage, mise à l'échelle et conversion de couleurs en une passe par
  le moteur C de ffmpeg (graphe de filtres libavfilter/libswscale via
  PyAV) : `crop`, `scale` (proportions gardées, moyenne « area » ; plage
  complète pour le YUV, comme JPEG), `pad` (bandes noires), puis `format`
  (`rgb565le`, `yuv420p`, ou `rgb24` pour les formats palette, quantifiés
  ensuite par Pillow en C). Les octets sortent tels que la calculatrice
  les attend.
- La vidéo est découpée en morceaux de 2 s convertis par plusieurs
  processus (concurrent.futures, « spawn » : même comportement sous
  Windows, macOS et Linux) ; chaque morceau commence par une image clé, le
  processus principal les remet dans l'ordre. Le fil USB reste dans le
  processus principal.

`python -m pisim profile FICHIER` mesure chaque étape, avant et après.
"""

import math
import os
import sys
import time

from .video import (FORMATS, LAST_OF_IMAGE, IMAGE_EXTENSIONS, PilConverter, Tiler, VideoError, _fit, _pil,
                    decoders)

CHUNK_SECONDS = 2.0
# Images clés espacées (enregistrement d'écran : parfois une seule) : un
# morceau est coupé à MAX_CHUNK_SECONDS même entre deux images clés, tant
# que le processus n'a pas plus de MAX_GOP_DECODE_SECONDS à décoder pour
# rien depuis l'image clé qui précède (sinon tout partait en un morceau,
# converti par un seul cœur, et la lecture attendait)
MAX_CHUNK_SECONDS = 4.0
MAX_GOP_DECODE_SECONDS = 20.0
STAGES = ("décodage", "filtre", "palette", "tuiles", "lz4")
OLD_STAGES = ("décodage", "vers RGB", "recadrage", "échelle", "couleurs", "tuiles", "lz4")

_OUT_FORMATS = {"16bits": ("rgb565le", (2,)), "yuv420": ("yuv420p", (1, 1, 1)), "palette": ("rgb24", (3,))}


def default_workers() -> int:
    """Processus de conversion : un cœur reste au fil USB, 3 au plus
    (chacun garde 60 à 110 Mo : mémoire bornée sous 600 Mo ; 3 suffisent
    largement, 100 i/s et plus sur un PC). Machine de moins de 1 Go (Pi
    Zero 2 W) : un seul. Mesuré sur le Pi, 2 processus convertissent moins
    vite qu'un (160x120-16bits : 31,1 i/s contre 44,6 ; palette : 28,8
    contre 35,0) : un seul décodeur matériel, 512 Mo et une seule voie
    mémoire pour 4 cœurs, et le processus principal qui envoie en USB.
    `pisim selftest` mesure les modes sur la machine (0 : conversion
    directe dans le processus principal, 1, 2 processus) et retient le
    meilleur (calibration, P8) : il sert ensuite par défaut, service
    compris. PISIM_WORKERS l'impose."""
    forced = os.environ.get("PISIM_WORKERS")
    if forced and forced.isdigit():
        return int(forced)
    from . import meter
    pi = os.environ.get("PISIM_PROFIL") == "pi" or meter.low_memory_machine()
    calibrated = load_calibration() if pi else None
    if calibrated is not None:
        return calibrated["workers"]
    if meter.low_memory_machine():
        return 1
    return max(1, min(3, (os.cpu_count() or 1) - 1))


# --- Calibration : le mode de conversion le plus rapide sur cette machine ---

CALIBRATION_VERSION = 1
# La conversion directe (dans le processus principal) partage le GIL avec
# l'envoi USB : elle n'est retenue que si elle va nettement plus vite
DIRECT_MARGIN = 1.15


def calibration_path() -> str:
    folder = os.environ.get("PISIM_CALIBRATION_DIR") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), "pisim")
    return os.path.join(folder, "calibration.json")


def machine_key() -> str:
    """La calibration ne vaut que pour cette machine et ce Python."""
    import platform
    from . import meter
    total = meter.total_memory() or 0
    return (f"{platform.node()}|{platform.machine()}|{os.cpu_count()}|{total // (64 << 20)}|"
            f"{sys.version_info.major}.{sys.version_info.minor}")


def best_workers(rates: dict) -> int:
    """rates : {processus: images/s} (0 : direct). Le plus rapide, mais un
    mode à processus s'il atteint 1 / DIRECT_MARGIN de la conversion directe."""
    best = max(rates, key=rates.get)
    if best == 0:
        pooled = {n: r for n, r in rates.items() if n > 0}
        if pooled:
            n = max(pooled, key=pooled.get)
            if pooled[n] * DIRECT_MARGIN >= rates[0]:
                return n
    return best


def load_calibration():
    import json
    try:
        with open(calibration_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if data.get("version") != CALIBRATION_VERSION or data.get("machine") != machine_key():
        return None
    workers = data.get("workers")
    return data if isinstance(workers, int) and 0 <= workers <= 8 else None


def save_calibration(workers: int, rates: dict, name: str) -> str:
    import json
    path = calibration_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {"version": CALIBRATION_VERSION, "machine": machine_key(), "workers": workers, "format": name,
            "rates": {str(n): round(r, 1) for n, r in rates.items()}, "date": time.strftime("%Y-%m-%d %H:%M")}
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(temporary, path)
    return path


def describe_workers(workers: int) -> str:
    return "conversion directe (processus principal)" if workers == 0 else (
        f"{workers} processus de conversion")


# Lissage d'une source tramée (GIF « bayer » ou Floyd-Steinberg) : la trame
# est un motif de 2 à 8 pixels qui change d'une image à l'autre ; ni LZ4 ni
# le delta n'y trouvent rien. Un flou gaussien léger la fond dans l'image
# (sans flou visible à l'écran de la calculatrice). Pas de débruitage
# dans le temps par ffmpeg : hqdn3d n'est pas dans PyAV (GPL), atadenoise
# et tmedian retiennent des images ; c'est la tolérance du delta (Tiler)
# qui ignore ce qui scintille encore d'une image à l'autre.
SMOOTH_FILTERS = (("gblur", "sigma=0.8"),)
ANIMATED_EXTENSIONS = (".gif", ".png", ".apng", ".webp")


def usable(path: str, smooth: bool = False, fmt=None) -> bool:
    """Vraie vidéo, et PyAV marche ici. Aussi les GIF et PNG animés (lus
    par ffmpeg) : avec lissage (les filtres s'appliquent), ou vers un format
    donné qui n'est pas une palette tirée d'un GIF (un GIF vers un format
    palette garde ses index et sa palette par Pillow). Ils sont alors
    convertis dans le processus de conversion, pas par le fil Pillow du
    processus principal, qui partageait le verrou de Python avec l'envoi
    USB (Pi : un cœur à 91 %, 60 à 80 ms par image en 320x240)."""
    lower = path.lower()
    if os.path.isdir(path) or lower.endswith(".numv"):
        return False
    if lower.endswith(IMAGE_EXTENSIONS):
        if not lower.endswith(ANIMATED_EXTENSIONS):
            return False
        keeps_indices = fmt is not None and _kind(fmt) == "palette" and lower.endswith(".gif")
        if not smooth and (fmt is None or keeps_indices):
            return False
    return decoders().av is not None


def _kind(fmt) -> str:
    return "yuv420" if fmt.yuv else ("16bits" if fmt.bpp == 2 else "palette")


def scale_crop(box, sample_size, source_size):
    """Boîte trouvée sur une image réduite -> pixels de la source (pairs)."""
    if box is None:
        return None
    sx = source_size[0] / sample_size[0]
    sy = source_size[1] / sample_size[1]
    left, top = int(box[0] * sx) // 2 * 2, int(box[1] * sy) // 2 * 2
    right = min(source_size[0], int(math.ceil(box[2] * sx / 2)) * 2)
    bottom = min(source_size[1], int(math.ceil(box[3] * sy / 2)) * 2)
    return left, top, right, bottom


def build_graph(av, stream, fmt, crop, smooth=False, frame=None):
    """Graphe crop -> [lissage] -> scale -> pad -> format, au format de la
    calculatrice. Avec frame : entrée décrite par cette image (décodeur
    matériel, dont le format de sortie n'est connu qu'à la première image)."""
    from av.filter import Graph
    width, height = fmt.width, fmt.height
    graph = Graph()
    if frame is None:
        nodes = [graph.add_buffer(template=stream)]
    else:
        nodes = [graph.add_buffer(width=frame.width, height=frame.height, format=frame.format.name,
                                  time_base=frame.time_base or stream.time_base)]
    if crop is not None:
        left, top, right, bottom = crop
        nodes.append(graph.add("crop", f"{right - left}:{bottom - top}:{left}:{top}"))
    if smooth:
        for name, args in SMOOTH_FILTERS:
            nodes.append(graph.add(name, args))
    full = ":out_range=full" if fmt.yuv else ""
    # « area » : moyenne des pixels source (une vidéo HD réduite 4 ou 8 fois
    # crénelée par « bilinear » donne du bruit, qui coûte en LZ4 et en delta)
    nodes.append(graph.add("scale", f"{width}:{height}:force_original_aspect_ratio=decrease:"
                                    f"force_divisible_by=2:flags=area{full}"))
    nodes.append(graph.add("pad", f"{width}:{height}:trunc((ow-iw)/4)*2:trunc((oh-ih)/4)*2:color=black"))
    if _kind(fmt) == "16bits":
        # YUV -> RGB565 en direct, swscale trame (motif 2 × 2 imposé, sans
        # option pour l'enlever) : +12 à 25 % d'octets. RGB24 d'abord, puis
        # RGB565 par troncature (sans trame), comme l'ancien chemin.
        nodes.append(graph.add("format", "rgb24"))
        nodes.append(graph.add("scale", "flags=neighbor"))
    nodes.append(graph.add("format", _OUT_FORMATS[_kind(fmt)][0]))
    nodes.append(graph.add("buffersink"))
    graph.link_nodes(*nodes).configure()
    return graph


def frame_bytes(frame, fmt) -> bytes:
    """Plans de l'image filtrée, sans le bourrage de fin de ligne."""
    sizes = _OUT_FORMATS[_kind(fmt)][1]
    parts = []
    for plane, bpp in zip(frame.planes, sizes):
        row = plane.width * bpp
        data = memoryview(plane)
        if plane.line_size == row:
            parts.append(bytes(data[:row * plane.height]))
        else:
            step = plane.line_size
            parts.append(b"".join(data[r * step:r * step + row] for r in range(plane.height)))
    return b"".join(parts)


class _TimedLz4:
    """Compte le temps passé dans LZ4 (à part des tuiles)."""

    def __init__(self, lz4, times):
        self._lz4, self._times = lz4, times

    def compress(self, data, **options):
        began = time.perf_counter()
        try:
            return self._lz4.compress(data, **options)
        finally:
            self._times["lz4"] += time.perf_counter() - began


class FrameSelector:
    """Images du flux aux instants n / fps (n de n0 à n1 - 1) : la dernière
    image décodée qui commence au plus une demi-période après (comme
    FileSource.frame_at). Une image déjà donnée n'est pas redonnée
    (source plus lente que les images/s demandées)."""

    def __init__(self, container, stream, fps, times, frames=None):
        self.frames = container.decode(stream) if frames is None else frames
        self.fps, self.times = fps, times
        self.decoded = 0
        self.current = None
        self.pending = self._next()
        self.ended = False

    def _next(self):
        began = time.perf_counter()
        frame = next(self.frames, None)
        self.times["décodage"] += time.perf_counter() - began
        if frame is not None:
            self.decoded += 1
        return frame

    def at(self, n):
        """Image à montrer pour n, None si c'est la même qu'avant ou s'il
        n'y en a pas encore ; self.ended à la fin de la vidéo."""
        t = n / self.fps
        limit = t + 0.5 / self.fps + 1e-6     # une image pile à la limite est prise (arrondis)
        while self.pending is not None and (self.pending.time is None or self.pending.time <= limit):
            if self.pending.time is not None:
                self.current = self.pending
            self.pending = self._next()
        if self.current is None:
            return None
        if self.pending is None and t > self.current.time + 0.5:
            self.ended = True
            return None
        return self.current


def _open(path, threads):
    av = decoders().av
    if av is None:
        raise VideoError("PyAV n'est pas utilisable ici")
    container = av.open(path)
    stream = container.streams.video[0]
    stream.thread_type = "AUTO"
    stream.codec_context.thread_count = threads      # 0 : automatique (un seul processus)
    return av, container, stream


# --- Décodage matériel ---
#
# Le Pi Zero 2 W décode le H.264 dans le VideoCore (décodeur V4L2
# « mémoire à mémoire », h264_v4l2m2m) : le CPU ne fait plus que les
# filtres et les tuiles. Choisi quand ffmpeg le propose et qu'un essai sur
# le fichier donne des images datées ; sinon décodage logiciel, comme
# avant. PISIM_MATERIEL=auto|oui|non (--materiel), hérité par les
# processus de conversion ; « oui » le signale s'il manque.

HARDWARE_DECODERS = {"h264": "h264_v4l2m2m"}
_hardware_checked = {}                  # (chemin, décodeur) -> bool, par processus


def hardware_preference() -> str:
    value = os.environ.get("PISIM_MATERIEL", "auto").strip().lower()
    return value if value in ("auto", "oui", "non") else "auto"


def hardware_codec(av, stream):
    """Décodeur matériel disponible pour ce flux, ou None."""
    if hardware_preference() == "non":
        return None
    name = HARDWARE_DECODERS.get(stream.codec_context.name)
    if name is None:
        return None
    try:
        av.codec.Codec(name, "r")
    except Exception:
        return None
    return name


def hardware_frames(av, container, stream, codec):
    """Images décodées par le décodeur « codec » (paquets lus par
    container), datées sur la base de temps du flux."""
    context = av.CodecContext.create(codec, "r")
    source = stream.codec_context
    if source.extradata:
        context.extradata = source.extradata
    context.width, context.height = source.width, source.height
    for packet in container.demux(stream):
        for frame in context.decode(packet):        # paquet vide à la fin : vidange
            if frame.time_base is None:
                frame.time_base = stream.time_base
            yield frame


def hardware_works(path, codec) -> bool:
    """Le décodeur matériel donne des images datées et filtrables sur ce
    fichier (essai sur les premières images, mémorisé par processus)."""
    key = (path, codec)
    if key not in _hardware_checked:
        ok = False
        av, container, stream = _open(path, 1)
        try:
            frames = []
            for frame in hardware_frames(av, container, stream, codec):
                if frame.pts is None:
                    break
                frames.append(frame)
                if len(frames) == 2:
                    break
            if len(frames) == 2:
                graph = build_graph(av, stream, FORMATS["160x120-16bits"], None, frame=frames[0])
                graph.push(frames[0])
                ok = graph.pull() is not None
        except Exception:
            ok = False
        finally:
            container.close()
        _hardware_checked[key] = ok
    return _hardware_checked[key]


def choose_decoder(path, av, stream):
    """Nom du décodeur matériel à utiliser pour ce fichier, ou None
    (logiciel)."""
    codec = hardware_codec(av, stream)
    return codec if codec is not None and hardware_works(path, codec) else None


def describe_decoder(path) -> str:
    """« matériel (h264_v4l2m2m) » ou « logiciel (h264) » pour ce fichier."""
    av, container, stream = _open(path, 1)
    try:
        name = stream.codec_context.name
        codec = choose_decoder(path, av, stream)
    finally:
        container.close()
    if codec is not None:
        return f"matériel ({codec})"
    wanted = HARDWARE_DECODERS.get(name)
    why = ""
    if wanted is not None and hardware_preference() != "non":
        why = f", {wanted} absent ou refusé"
    return f"logiciel ({name}{why})"


class KeyframeProbe:
    """Images clés de la source, sans rien décoder (un seek, un paquet) :
    les morceaux commencent sur une image clé, sinon chaque processus
    décoderait aussi tout ce qui la sépare du début de son morceau."""

    def __init__(self, path):
        av, self.container, self.stream = _open(path, 1)

    def next_after(self, t):
        """Instant de la première image clé à partir de t (s), None après la
        dernière."""
        try:
            self.container.seek(int(t * 1_000_000), backward=False)
            for packet in self.container.demux(self.stream):
                if packet.pts is None:
                    continue
                time_s = float(packet.pts * self.stream.time_base)
                return time_s if packet.is_keyframe and time_s >= t - 1e-3 else None
        except Exception:               # au-delà de la fin
            return None
        return None

    def close(self):
        self.container.close()


def plan_chunk(n0, fps, last_n, gop_start, next_key, min_seconds=CHUNK_SECONDS):
    """(n1, début du groupe d'images de n1) du morceau qui commence à n0 :
    jusqu'à la première image clé à min_seconds au moins (next_key(t),
    None après la dernière), coupé à MAX_CHUNK_SECONDS (ou min_seconds s'il
    est plus grand) si elle est plus loin et que le décodage depuis
    gop_start (s) reste raisonnable."""
    key = next_key(n0 / fps + min_seconds)
    n_key = first_frame_at(key, fps) if key is not None else last_n
    n_key = max(n_key, n0 + 1)
    cut = n0 + max(1, int(round(max(MAX_CHUNK_SECONDS, min_seconds) * fps)))
    if n_key > cut and cut < last_n and n0 / fps - gop_start <= MAX_GOP_DECODE_SECONDS:
        return cut, gop_start
    return n_key, (key if key is not None else gop_start)


def first_frame_at(time_s, fps) -> int:
    """Premier n (n / fps) qui montre l'image de l'instant time_s."""
    return max(0, int(math.ceil(time_s * fps - 0.5 - 1e-6)))


def convert_chunk(job: dict, emit=None, stop=None) -> dict:
    """Images n0 à n1 - 1 (n / fps) d'une vidéo, en tuiles (comme un
    .numv) ; la première est une image clé. Tourne dans un processus de
    conversion (ou dans le fil de conversion : emit reçoit alors chaque
    image dès qu'elle est prête, stop() l'interrompt)."""
    fmt = FORMATS[job["format"]]
    fps, n0, n1 = job["fps"], job["n0"], job["n1"]
    spool = None
    if emit is None and job.get("spool"):
        # Processus de conversion : chaque image part dans un fichier dès
        # qu'elle est prête, au lieu d'un gros résultat sérialisé d'un bloc
        # (pickle d'un morceau de 10 à 30 Mo : l'allocateur gardait ces
        # tampons, +10 Mo par morceau et par processus)
        import pickle
        spool = open(job["spool"], "wb")

        def emit(record):
            pickle.dump(record, spool, protocol=pickle.HIGHEST_PROTOCOL)
    times = dict.fromkeys(STAGES, 0.0)
    av, container, stream = _open(job["path"], job.get("threads", 1))
    records = []
    selector = None
    codec = None
    try:
        if not job.get("hardware", True):
            codec = None
        elif "decoder" in job:
            # Choix déjà fait par un morceau précédent : pas de nouvel essai
            # du décodeur matériel dans ce processus (P8 : ~0,3 s sur le Pi)
            codec = job["decoder"]
        else:
            codec = choose_decoder(job["path"], av, stream)
        if n0 > 0:
            container.seek(int(n0 / fps * 1_000_000))    # image clé qui précède
        frames = hardware_frames(av, container, stream, codec) if codec is not None else None
        graph = None if codec is not None else build_graph(av, stream, fmt, job["crop"], job.get("smooth", False))
        tiler = Tiler(fmt, delta=job["delta"], refresh=False, tolerance=job.get("tolerance", 0.0),
                      measure=True, hc=job.get("hc", False), engine=job.get("engine"))
        if tiler._lz4 is not None:
            tiler._lz4 = _TimedLz4(tiler._lz4, times)
        converter = PilConverter(fmt, job["dither"]) if _kind(fmt) == "palette" else None
        Image = _pil()
        selector = FrameSelector(container, stream, fps, times, frames)
        last_frame = None
        last_key = None
        palette = None
        limit_cpu = job.get("limit_cpu", 1.0)
        for n in range(n0, n1):
            if stop is not None and stop():
                break
            frame = selector.at(n)
            if selector.ended:
                break
            if frame is None or frame is last_frame:
                continue
            began = time.perf_counter()
            last_frame = frame
            if graph is None:
                graph = build_graph(av, stream, fmt, job["crop"], job.get("smooth", False), frame=frame)
            graph.push(frame)
            data = frame_bytes(graph.pull(), fmt)
            filtered = time.perf_counter()
            times["filtre"] += filtered - began
            colors = None
            if converter is not None:
                data = converter.convert(Image.frombuffer("RGB", (fmt.width, fmt.height), data, "raw", "RGB", 0, 1))
                colors = data.palette
                times["palette"] += time.perf_counter() - filtered
            ms = int(n * 1000 / fps + 1e-6)
            key = not job["delta"] or last_key is None or ms - last_key >= 1000
            if colors is not palette:
                key = True
                palette = colors
            if key:
                tiler.request_keyframe()
                last_key = ms
            tiled = time.perf_counter()
            lz4_before = times["lz4"]
            bodies = []
            for payload in tiler.tiles(data):
                body = bytearray(payload[5:])
                body[6] &= ~LAST_OF_IMAGE & 0xFF
                bodies.append(bytes(body))
            times["tuiles"] += time.perf_counter() - tiled - (times["lz4"] - lz4_before)
            record = (ms, 1 if key else 0, bodies, palette if key else None, bytes(tiler.scores))
            if emit is not None:
                emit(record)
            else:
                records.append(record)
            if limit_cpu > 1.0:
                time.sleep((time.perf_counter() - began) * (limit_cpu - 1.0))
    finally:
        container.close()
        if spool is not None:
            spool.close()
            from . import meter
            meter.release_memory()          # processus de conversion : rien ne reste d'un morceau à l'autre
    # Fin : le décodeur n'a plus rien (les instants suivants montreraient la même image)
    ended = selector is not None and (selector.ended or selector.pending is None)
    return {"records": records, "ended": ended, "n1": n1, "times": times, "spool": job.get("spool") if spool else None,
            "decoded": selector.decoded if selector else 0, "pid": os.getpid(),
            "decoder": codec if selector is not None else None}


def read_spool(path):
    """Images écrites par un processus de conversion (puis le fichier est
    effacé)."""
    import pickle
    records = []
    try:
        with open(path, "rb") as f:
            while True:
                try:
                    records.append(pickle.load(f))
                except EOFError:
                    break
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    return records


# Un processus de conversion est remplacé après ce nombre de morceaux :
# borne la mémoire que l'allocateur garde (fragmentation), pour ~0,5 s de
# démarrage (Pi : 1 à 2 s) toutes les ~30 s de vidéo
WORKER_TASKS = 8
WORKER_TASKS_LEAN = 4                   # profil pi


def worker_init():
    """Au démarrage de chaque processus de conversion : priorité basse
    (l'envoi USB, dans le processus principal, passe avant), et Ctrl+C
    ignoré : le terminal l'envoie à tous les processus, mais c'est le
    processus principal qui les arrête (Cache.close), sans une trace
    KeyboardInterrupt par processus."""
    import signal
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    from . import priority
    priority.lower_process()


# Modules chargés une fois par le serveur de processus (forkserver, Linux) :
# un processus de conversion neuf ou recyclé (max_tasks_per_child) en hérite
# au lieu de les réimporter (Pi Zero 2 W : 1 à 3 s par processus, P8)
PRELOAD = ["pisim.fastconv", "pisim.convert", "pisim.video", "av", "numpy", "PIL.Image", "lz4.block"]


def pool_context(method=None):
    """Contexte multiprocessing des processus de conversion : forkserver
    avec PRELOAD sous Linux (démarrage en quelques ms), spawn ailleurs
    (macOS, Windows). PISIM_DEMARRAGE=spawn|forkserver|fork pour comparer."""
    import multiprocessing
    method = method or os.environ.get("PISIM_DEMARRAGE") or (
        "forkserver" if sys.platform.startswith("linux") else "spawn")
    if method not in multiprocessing.get_all_start_methods():
        method = "spawn"
    context = multiprocessing.get_context(method)
    if method == "forkserver":
        preload = []
        for name in PRELOAD:
            try:
                __import__(name)
                preload.append(name)
            except Exception:
                pass                        # module absent : importé à la demande
        context.set_forkserver_preload(preload)
    return context


def start_method(executor) -> str:
    context = getattr(executor, "_mp_context", None)
    return context.get_start_method() if context is not None else "?"


def ping() -> int:
    """Démarre un processus de conversion à l'avance : tout ce que le premier
    morceau charge (PyAV, Pillow, lz4, module natif des tuiles)."""
    from . import video
    import av  # noqa: F401
    try:
        _pil()
        video.Tiler(FORMATS["160x120-16bits"], delta=False, refresh=False, hc=True)
    except Exception:
        pass
    return os.getpid()


# Profil pi : au-delà de 1280x720 décodé par logiciel, un décodeur garde
# ~60 Mo d'images : un seul morceau à la fois (moins de 150 Mo en tout)
HEAVY_SOURCE_PIXELS = 1280 * 720


def heavy_source(path) -> bool:
    """Source plus grande que 720p sans décodeur matériel (sans rien
    décoder ici : le processus principal du profil pi ne décode pas)."""
    try:
        av, container, stream = _open(path, 0)
    except Exception:
        return False
    try:
        width, height = stream.codec_context.width, stream.codec_context.height
        return width * height > HEAVY_SOURCE_PIXELS and hardware_codec(av, stream) is None
    finally:
        container.close()


def source_size(path):
    av, container, stream = _open(path, 0)
    try:
        return stream.codec_context.width, stream.codec_context.height
    finally:
        container.close()


# --- Profilage ---

def profile_old(path, fmt, fps, seconds, crop_native, native_converter):
    """Ancien chemin, étape par étape (un fil)."""
    times = dict.fromkeys(OLD_STAGES, 0.0)
    av, container, stream = _open(path, 1)         # un cœur, comme « après » (comparable)
    Image = _pil()
    converter = PilConverter(fmt, "bayer")
    tiler = Tiler(fmt, delta=True, refresh=False)
    if tiler._lz4 is not None:
        tiler._lz4 = _TimedLz4(tiler._lz4, times)
    images = 0
    try:
        selector = FrameSelector(container, stream, fps, times)
        last = None
        for n in range(int(seconds * fps)):
            frame = selector.at(n)
            if selector.ended:
                break
            if frame is None or frame is last:
                continue
            last = frame
            t = time.perf_counter()
            w, h = native_converter.prescale(frame.width, frame.height)
            image = frame.to_image(width=w, height=h)
            t1 = time.perf_counter()
            times["vers RGB"] += t1 - t
            if crop_native is not None:
                image = image.crop(crop_native)
            t2 = time.perf_counter()
            times["recadrage"] += t2 - t1
            image = _fit(image, fmt.width, fmt.height, Image)
            t3 = time.perf_counter()
            times["échelle"] += t3 - t2
            data = converter.convert(image)
            t4 = time.perf_counter()
            times["couleurs"] += t4 - t3
            lz4_before = times["lz4"]
            tiler.tiles(data)
            times["tuiles"] += time.perf_counter() - t4 - (times["lz4"] - lz4_before)
            images += 1
    finally:
        container.close()
    return times, images


def profile(path, formats, fps=15, seconds=10.0, workers=None, log=print) -> int:
    """Où part le temps de conversion, par format : ancien chemin et
    nouveau étape par étape (ms par image, un cœur), puis le débit réel du
    nouveau sur plusieurs processus, comparé aux images/s visées."""
    from . import convert, meter
    if not usable(path):
        log(f"{path} : pas une vidéo lisible par PyAV ici ({decoders().describe()})")
        return 1
    workers = default_workers() if workers is None else workers
    log(f"{os.path.basename(path)} : {seconds:g} s à {fps} images/s ; {os.cpu_count()} cœurs, "
        f"{workers} processus de conversion ; décodage {describe_decoder(path)}")
    rows = []
    crops = {}
    for name in formats:
        fmt = FORMATS[name]
        native = convert.NativeConverter(fmt)
        # Recadrage décidé comme pendant la lecture
        entry = convert.Converted(("profil", name), path, fmt, fps)
        probe = convert.Converter(entry, None, 0.0, 1.0, lambda _: None)
        probe._decide_crop(convert.analyse_source(path, name))
        crop_native = entry.crop
        crop_source = entry.crop_source
        crops[name] = crop_source
        old, old_images = profile_old(path, fmt, fps, seconds, crop_native, native)
        began = time.perf_counter()
        result = convert_chunk({"path": path, "format": name, "fps": fps, "delta": True, "dither": "bayer",
                                "crop": crop_source, "n0": 0, "n1": int(seconds * fps), "threads": 1})
        one = time.perf_counter() - began
        new_images = len(result["records"])
        # Plusieurs processus : la vraie conversion à la demande
        cache = convert.Cache(500, workers=workers, log=lambda _: None)
        try:
            cache.start_workers()
            began = time.perf_counter()
            converted, _ = cache.open(path, name, fps, True, "bayer")
            end_ms = seconds * 1000
            while not converted.complete and converted.error is None and converted.converted_ms < end_ms:
                with converted.lock:
                    converted.lock.wait(0.05)
            wall = time.perf_counter() - began
            parallel_images = sum(1 for r in converted.records if r[0] < end_ms)
        finally:
            cache.close()       # Ctrl+C compris : les processus de conversion s'arrêtent ici
        rows.append((name, old, old_images, result["times"], new_images, one, wall, parallel_images,
                     converted.error))
        log(f"{name} : fait")
    log("")
    log("ms par image, sur un cœur (avant : un fil, Pillow ; après : filtres ffmpeg)")
    for name, old, old_images, new, new_images, one, wall, parallel_images, error in rows:
        log(f"  {name}")
        log("    avant : " + ", ".join(f"{k} {old[k] * 1000 / max(1, old_images):.1f}" for k in OLD_STAGES)
            + f"  = {sum(old.values()) * 1000 / max(1, old_images):.1f}")
        log("    après : " + ", ".join(f"{k} {new[k] * 1000 / max(1, new_images):.1f}" for k in STAGES)
            + f"  = {sum(new.values()) * 1000 / max(1, new_images):.1f}")
    log("")
    log(f"{'format':<17}{'avant':>7}{'après':>7}{'gain':>6}{'i/s 1 cœur':>12}{f'i/s {workers} proc.':>12}"
        f"{'besoin':>8}  jouable ?")
    for name, old, old_images, new, new_images, one, wall, parallel_images, error in rows:
        before = sum(old.values()) * 1000 / max(1, old_images)
        after = sum(new.values()) * 1000 / max(1, new_images)
        single = new_images / one if one > 0 else 0.0
        rate = parallel_images / wall if wall > 0 else 0.0
        verdict = "erreur : " + error if error else (
            "oui" if rate >= fps * 1.2 else ("juste" if rate >= fps else "non : préparation"))
        log(f"{name:<17}{before:>7.1f}{after:>7.1f}{before / max(after, 1e-6):>5.1f}×{single:>12.1f}{rate:>12.1f}"
            f"{fps:>8}  {verdict}")
    log("avant/après : ms par image sur un cœur (décodage compris : chaque image montrée coûte aussi les "
        "images de la source qu'elle saute) ; i/s : images converties par seconde, sur un cœur puis avec "
        "tous les processus (démarrage compris) ; il faut dépasser « besoin » pour lire sans préparation")
    compare_engines(path, formats, fps, seconds, log, crops)
    memory = meter.process_memory()
    log(f"mémoire de pi-sim : {meter.show_mb(memory / meter.MB if memory else None)}")
    return 0


def compare_engines(path, formats, fps, seconds, log=print, crops=None) -> list:
    """Tableau Python / numpy / natif : même conversion (un cœur, filtres
    ffmpeg), seul le moteur de tuiles change ; la sortie est vérifiée
    identique. Rend les lignes (format, {moteur: (ms tuiles, ms total)})."""
    from . import native
    engines = ["python"]
    if native.numpy_engine() is not None:
        engines.append("numpy")
    try:
        native.native()
        engines.append("natif")
    except native.NativeUnavailable as e:
        log(f"natif indisponible : {e}")
    rows = []
    for name in formats:
        results, outputs = {}, {}
        for engine in engines:
            job = {"path": path, "format": name, "fps": fps, "delta": True, "dither": "bayer",
                   "crop": (crops or {}).get(name), "n0": 0, "n1": int(seconds * fps), "threads": 1,
                   "tolerance": 3.0, "hc": True, "engine": engine}
            cpu = time.process_time()
            result = convert_chunk(job)
            cpu = time.process_time() - cpu
            images = max(1, len(result["records"]))
            t = result["times"]
            results[engine] = ((t["tuiles"] + t["lz4"]) * 1000 / images, cpu * 1000 / images)
            outputs[engine] = [(r[0], r[1], r[2], r[4]) for r in result["records"]]
        same = all(outputs[e] == outputs["python"] for e in engines)
        rows.append((name, results, same))
    log("")
    log("moteur de tuiles : ms de CPU par image sur un cœur (tuiles + LZ4 / conversion complète, décodage compris)")
    log(f"{'format':<17}" + "".join(f"{e:>16}" for e in engines) + f"{'gain':>8}  sortie")
    for name, results, same in rows:
        cells = "".join(f"{results[e][0]:>7.2f} /{results[e][1]:>6.2f}" for e in engines)
        best = engines[-1]
        gain_tiles = results["python"][0] / max(results[best][0], 1e-6)
        gain_total = results["python"][1] / max(results[best][1], 1e-6)
        log(f"{name:<17}{cells}{gain_tiles:>5.1f}×/{gain_total:.1f}×  {'identique' if same else 'DIFFÉRENTE'}")
    log(f"gain : {engines[-1]} face à python (tuiles / total) ; {native.describe()}")
    return rows

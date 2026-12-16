"""Conversion à la demande pour la bibliothèque (§8.7) : une seule vidéo
source par film, convertie au moment de LIRE selon les réglages de la
calculatrice, pendant la lecture.

- Un fil (thread) convertit : décodage, recadrage des bandes noires,
  agrandissement maximal sans déformer (comme scripts/make-videos.sh),
  taille, couleurs, images/s, delta, tramage ; il découpe en tuiles comme
  `prepare` (image clé chaque seconde et à chaque palette, puis seulement
  ce qui change). L'envoi USB reste dans le fil principal (et le fil
  d'écriture de link_usb) : la conversion ne le bloque pas, sinon à
  chaque prise du GIL (5 ms au plus) ; le gros du travail (décodage,
  Pillow, LZ4) se fait en C, GIL relâché.
- La lecture commence dès que ~3 s sont prêtes ; si la conversion prend du
  retard, le Streamer suspend la vidéo et envoie PRÉPARATION au lieu de
  sauter des images.
- Les vidéos converties restent en mémoire seulement (jamais sur le
  disque), dans un cache de taille limitée (--cache-mo ; par défaut 200 Mo
  ou le quart de la mémoire disponible) : la plus ancienne est jetée
  d'abord. Relire avec les mêmes réglages part tout de suite. Une vidéo
  plus grosse que tout le cache est lue en fenêtre glissante (les images
  déjà vues sont jetées) et n'est pas gardée.
- --limiter-cpu N : la conversion dort N-1 fois le temps qu'elle a pris,
  pour voir sur un PC ce que ferait un processeur N fois plus lent (Pi Zero
  2 W : 4 cœurs A53 à 1 GHz, de l'ordre de 6 à 10 fois plus lent qu'un PC
  récent par cœur).
"""

import math
import os
import sys
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import TimeoutError as FutureTimeout

from . import fastconv, meter, priority
from .numv import NumvTiles
from .video import (FORMATS, LAST_OF_IMAGE, FileSource, PilConverter, Tiler, VideoError, _pil, display_name)

BUFFER_SECONDS = 3.0            # avance de la conversion avant de lire (et de reprendre)
KEEP_BEHIND_SECONDS = 5.0       # fenêtre glissante : ce qui reste derrière la lecture
AHEAD_WHEN_FULL_SECONDS = 10.0  # vidéo plus grosse que le cache : avance gardée au plus
# Pendant la lecture, la conversion ne prend pas tout le CPU : au-delà de
# LEAD_EASY_SECONDS d'avance, un seul morceau à la fois ; au-delà de
# LEAD_MAX_SECONDS, elle attend (le fil d'envoi passe avant)
LEAD_EASY_SECONDS = 10.0
LEAD_MAX_SECONDS = 30.0
CROP_SAMPLE_SECONDS = 2.0       # bandes noires cherchées sur ce début
CROP_THRESHOLD = 24             # en dessous (luminance 0-255) : noir
DITHER_RATIO = 1.3              # au-dessus : source tramée (voir dither_score)
# Réglages de conversion communs à toute la bibliothèque (Cache) :
# tolerance : écart (0-255) sous lequel une tuile changée n'est pas renvoyée
# (Tiler) ; smooth : lissage des sources tramées, "auto" (si détectée),
# "oui", "non" ; hc : LZ4 HC
DEFAULT_OPTIONS = {"tolerance": 3.0, "smooth": "auto", "hc": True}
PALETTE_BYTES = 512


class NativeConverter:
    """Images de la source à peine réduites (au plus 2 fois la taille du
    format), sans bandes ajoutées : le recadrage se fait ensuite. Une image
    en palette (GIF) le reste."""

    def __init__(self, fmt):
        self.Image = _pil()
        if self.Image is None:
            raise VideoError("Pillow manque : python -m pip install pillow")
        self.max_size = (2 * fmt.width, 2 * fmt.height)

    def prescale(self, width, height):
        """PyAV : taille demandée au décodeur (swscale, en C)."""
        scale = min(1.0, self.max_size[0] / width, self.max_size[1] / height)
        return max(2, int(width * scale) // 2 * 2), max(2, int(height * scale) // 2 * 2)

    def convert(self, image):
        if image.mode == "P":
            return image.copy()
        image = image.convert("RGB")
        if image.width > self.max_size[0] or image.height > self.max_size[1]:
            image = image.copy()
            image.thumbnail(self.max_size, self.Image.BILINEAR)
        return image


def crop_box(images):
    """Bandes noires incrustées : la plus petite boîte qui contient tout ce
    qui n'est pas noir sur ces images (None : rien à retirer)."""
    if not images:
        return None
    width, height = images[0].size
    box = None
    for image in images:
        if image.size != (width, height):
            return None
        mask = image.convert("L").point(lambda v: 255 if v > CROP_THRESHOLD else 0)
        found = mask.getbbox()
        if found is None:
            continue
        box = found if box is None else (min(box[0], found[0]), min(box[1], found[1]),
                                         max(box[2], found[2]), max(box[3], found[3]))
    if box is None:
        return None
    left, top, right, bottom = box[0] // 2 * 2, box[1] // 2 * 2, min(width, (box[2] + 1) // 2 * 2), \
        min(height, (box[3] + 1) // 2 * 2)
    kept = (right - left) * (bottom - top)
    if kept >= 0.97 * width * height or right - left < width // 4 or bottom - top < height // 4:
        return None
    return left, top, right, bottom


def dither_score(gray) -> float:
    """Trame (GIF « bayer », Floyd-Steinberg) : beaucoup d'énergie aux plus
    hautes fréquences. Rapport entre ce qu'enlève un flou 3 × 3 et ce
    qu'enlève ensuite un flou plus large : ~0,6 pour une vraie vidéo,
    2 à 3 pour un GIF tramé."""
    from PIL import ImageChops, ImageFilter, ImageStat
    near = gray.filter(ImageFilter.BoxBlur(1))
    far = gray.filter(ImageFilter.BoxBlur(3))
    high = ImageStat.Stat(ImageChops.difference(gray, near)).mean[0]
    low = ImageStat.Stat(ImageChops.difference(near, far)).mean[0]
    return high / max(low, 0.3)


class Converted:
    """Une vidéo convertie (ou en cours) : les images en tuiles, comme dans
    un .numv, mais en mémoire. records[i] = (instant ms, drapeaux, corps des
    tuiles, palette ou None) ; base : n° absolu de records[0] (fenêtre
    glissante) ; keys : (instant ms, n° absolu) des images clés."""

    def __init__(self, key, path, fmt, fps, delta=True, dither="bayer"):
        self.key, self.path, self.fmt, self.fps = key, path, fmt, fps
        self.delta, self.dither = delta, dither
        self.name = display_name(path)
        self.lock = threading.Condition()
        self.records = []
        self.keys = []
        self.base = 0
        self.bytes = 0
        self.start_ms = 0               # instant du premier enregistrement (reprise après une avance)
        self.converted_ms = 0           # tout est prêt jusqu'ici
        self.complete = False
        self.duration = None            # s, connue de la source (ou à la fin)
        self.error = None
        self.partial = False            # fenêtre glissante, ou pas depuis le début : pas gardée
        self.play_ms = 0                # où en est la lecture (fenêtre glissante, avance)
        self.readers = 0                # MemoryTiles ouverts dessus (conversion modérée pendant la lecture)
        self.images = 0
        self.convert_ms = 0.0           # décodage + conversion d'une image, moyenne glissante
        self.crop = None                # sur les images réduites (NativeConverter)
        self.crop_source = None         # en pixels de la source (filtres ffmpeg)
        self.crop_decided = False
        self.dithered = False           # source tramée (détectée avec le recadrage)
        self.smooth = False             # lissée avant conversion
        self.stage_s = dict.fromkeys(fastconv.STAGES, 0.0)   # temps par étape (s, tous processus)
        self.stage_images = 0
        self.workers = 0                # processus de conversion (0 : ce fil)
        self.throughput = 0.0           # images converties par seconde, tous processus
        self.started = time.monotonic()
        self.finished = None

    def add(self, record, key_frame):
        with self.lock:
            if key_frame:
                self.keys.append((record[0], self.base + len(self.records)))
            self.records.append(record)
            self.bytes += _record_bytes(record)
            self.converted_ms = max(self.converted_ms, record[0] + int(1000 / self.fps))
            self.images += 1
            self.lock.notify_all()

    def advance(self, ms):
        """Images identiques à la précédente : rien à garder, mais c'est prêt."""
        with self.lock:
            if ms > self.converted_ms:
                self.converted_ms = ms
                self.lock.notify_all()

    def trim(self, before_ms):
        """Fenêtre glissante : jette ce qui précède la dernière image clé
        d'avant before_ms."""
        with self.lock:
            cut = None
            for time_ms, index in self.keys:
                if time_ms <= before_ms and index > self.base:
                    cut = index
            if cut is None:
                return
            dropped = self.records[:cut - self.base]
            self.records = self.records[cut - self.base:]
            self.base = cut
            self.keys = [k for k in self.keys if k[1] >= cut]
            self.bytes -= sum(_record_bytes(r) for r in dropped)
            self.start_ms = self.records[0][0] if self.records else self.start_ms
            self.partial = True

    def record(self, index):
        with self.lock:
            i = index - self.base
            return self.records[i] if 0 <= i < len(self.records) else None

    def end_ms(self):
        if self.complete:
            return self.converted_ms
        return int(self.duration * 1000) if self.duration else None

    def available(self, ms) -> bool:
        """Les images jusqu'à ms sont-elles prêtes ?"""
        return self.complete or self.error is not None or self.converted_ms > ms

    def ahead_seconds(self, ms) -> float:
        if self.complete:
            return math.inf
        return max(0.0, (self.converted_ms - ms) / 1000)

    def describe(self) -> str:
        state = "complète" if self.complete else ("partielle" if self.partial else "en cours")
        return f"{self.name} ({self.fmt.name}, {self.fps} images/s) : {self.images} images, " \
               f"{self.bytes / meter.MB:.1f} Mo, {state}"


def _record_bytes(record) -> int:
    return sum(len(body) for body in record[2]) + 8 + (PALETTE_BYTES if record[3] else 0)


def _smooth_filter():
    from PIL import ImageFilter
    return ImageFilter.GaussianBlur(0.8)


def analyse_source(path, fmt_name, start=0.0, stop=None, log=None):
    """Bandes noires et trame d'une source : 8 images des 2 premières
    secondes (à partir de start), regardées en niveaux de gris, rien de gros
    gardé ; un seul fil de décodage. Renvoie {crop, crop_source, dithered,
    duration}, ou None si stop() l'a interrompue. Tourne dans le fil de
    conversion ou (profil pi) dans un processus de conversion."""
    fmt = FORMATS[fmt_name]
    source = FileSource(path, fmt, log or (lambda _: None), converter=NativeConverter(fmt),
                        ffmpeg_size=(2 * fmt.width, 2 * fmt.height), threads=1)
    samples = []
    try:
        duration = source.duration
        if start > 0:
            source.seek(start)
        step = CROP_SAMPLE_SECONDS / 8
        for k in range(8):
            if stop is not None and stop():
                return None
            image = source.frame_at(start + k * step)
            if image is None:
                break
            if not samples or image is not samples[-1][0]:
                samples.append((image, image.convert("L")))
    finally:
        source.close()                  # le décodeur ne reste pas ouvert pendant la conversion
    crop = crop_box([gray for _, gray in samples])
    dithered = False
    if samples:
        scores = sorted(dither_score(gray) for _, gray in samples)
        dithered = scores[len(scores) // 2] >= DITHER_RATIO
    crop_source = None
    if crop is not None and samples:
        try:
            crop_source = fastconv.scale_crop(crop, samples[0][0].size, fastconv.source_size(path))
        except Exception:               # pas PyAV : recadrage par Pillow seulement
            crop_source = None
    del samples
    meter.release_memory()
    return {"crop": crop, "crop_source": crop_source, "dithered": dithered, "duration": duration}


class Converter(threading.Thread):
    """Le fil qui remplit un Converted, à partir de start_s."""

    def __init__(self, entry: Converted, cache=None, start_s=0.0, limit_cpu=1.0, log=print,
                 max_inflight=None, inline_first=True):
        super().__init__(daemon=True, name=f"conversion {entry.name}")
        self.entry, self.cache = entry, cache
        # Précalcul : un morceau à la fois (les autres processus restent à
        # la lecture) et jamais dans ce processus (pas de concurrence avec
        # l'envoi pour le verrou de Python)
        self.max_inflight, self.inline_first = max_inflight, inline_first
        self.start_s, self.limit_cpu, self.log = start_s, max(1.0, limit_cpu), log
        self.stop_event = threading.Event()
        self._last_key_ms = None
        self.options = dict(DEFAULT_OPTIONS, **(cache.options if cache is not None else {}))

    def stop(self):
        self.stop_event.set()
        with self.entry.lock:
            self.entry.lock.notify_all()

    def run(self):
        entry = self.entry
        priority.set_thread("basse")
        try:
            self._convert()
        except Exception as error:      # fichier abîmé, décodeur refusé : la lecture s'arrête proprement
            entry.error = str(error) or type(error).__name__
            self.log(f"conversion de {entry.name} : {entry.error}")
        finally:
            with entry.lock:
                if entry.error is None and not self.stop_event.is_set():
                    entry.complete = True
                    if entry.duration:
                        entry.converted_ms = min(entry.converted_ms, int(entry.duration * 1000))
                    else:
                        entry.duration = entry.converted_ms / 1000
                entry.finished = time.monotonic()
                entry.lock.notify_all()

    def _wait_room(self):
        """Vidéo plus grosse que le cache : on n'avance pas trop loin devant
        la lecture (la fenêtre derrière est jetée)."""
        entry, cache = self.entry, self.cache
        if cache is None:
            return
        while not self.stop_event.is_set():
            cache.make_room(entry)
            if entry.bytes < cache.limit_bytes:
                return
            entry.trim(entry.play_ms - KEEP_BEHIND_SECONDS * 1000)
            if entry.bytes < cache.limit_bytes or \
                    entry.converted_ms - entry.play_ms < AHEAD_WHEN_FULL_SECONDS * 1000:
                return
            with entry.lock:
                entry.lock.wait(0.1)

    def _lead_ms(self, until_ms):
        """Avance sur la lecture (en ms) si on convertissait jusqu'à
        until_ms ; None si personne ne lit."""
        entry = self.entry
        if not entry.readers:
            return None
        return until_ms - entry.play_ms

    def _wait_lead(self, from_ms):
        """Lecture en cours : pas plus de LEAD_MAX_SECONDS d'avance."""
        entry = self.entry
        while not self.stop_event.is_set():
            lead = self._lead_ms(from_ms)
            if lead is None or lead < LEAD_MAX_SECONDS * 1000:
                return
            with entry.lock:
                entry.lock.wait(0.1)

    def _source(self, native, threads=0):
        fmt = self.entry.fmt
        return FileSource(self.entry.path, fmt, self.log, converter=native,
                          ffmpeg_size=(2 * fmt.width, 2 * fmt.height), threads=threads)

    def _decide_crop(self, analysis):
        """Applique analyse_source() : bandes noires, trame, lissage."""
        entry = self.entry
        if analysis is None:            # arrêtée pendant l'analyse
            return
        if analysis["duration"] and not entry.duration:
            entry.duration = analysis["duration"]
        entry.crop = analysis["crop"]
        entry.crop_source = analysis["crop_source"]
        entry.dithered = analysis["dithered"]
        smooth = self.options["smooth"]
        entry.smooth = smooth == "oui" or (smooth == "auto" and entry.dithered)
        entry.crop_decided = True
        if entry.crop:
            self.log(f"{entry.name} : bandes noires retirées, image gardée {entry.crop}")
        if entry.smooth:
            self.log(f"{entry.name} : " + ("source tramée, " if entry.dithered else "")
                     + "lissée avant conversion")

    def _convert(self):
        entry = self.entry
        if not entry.crop_decided:
            # Bandes noires et trame, avant de choisir le chemin (une source
            # tramée lissée passe par les filtres ffmpeg, GIF compris). Profil
            # pi : dans un processus de conversion (le processus principal ne
            # décode rien : sa mémoire reste celle du cache)
            executor = self.cache.executor() if self.cache is not None and self.cache.lean else None
            if executor is not None:
                future = executor.submit(analyse_source, entry.path, entry.fmt.name, self.start_s)
                while True:
                    try:
                        analysis = future.result(timeout=0.1)
                        break
                    except FutureTimeout:
                        if self.stop_event.is_set():
                            return
            else:
                analysis = analyse_source(entry.path, entry.fmt.name, self.start_s, self.stop_event.is_set,
                                          self.log)
            self._decide_crop(analysis)
            if not entry.crop_decided:
                return
        if fastconv.usable(entry.path, entry.smooth, entry.fmt):
            try:
                self._convert_chunks()
                return
            except Exception as error:      # filtre refusé, DLL… : l'ancien chemin
                if self.stop_event.is_set() or entry.images > 0:
                    raise
                self.log(f"conversion rapide impossible ({error}) : conversion par Pillow")
        self._convert_frames()

    def _convert_chunks(self):
        """Vraie vidéo : filtres ffmpeg (fastconv), morceaux d'une image clé
        de la source à une autre (2 s au moins). Le premier est converti ici,
        image par image (la lecture part vite) ; les suivants en même temps
        par les processus de conversion, remis dans l'ordre."""
        entry, fps = self.entry, self.entry.fps
        start = self.start_s
        executor = self.cache.executor() if self.cache is not None else None
        workers = self.cache.workers if executor is not None else 0
        if self.max_inflight is not None:
            workers = min(workers, self.max_inflight)
        if workers > 1 and self.cache.lean and fastconv.heavy_source(entry.path):
            workers = 1                 # profil pi : un seul gros décodeur à la fois
        entry.workers = workers
        number = int(round(start * fps))
        first_n = number
        with entry.lock:
            entry.start_ms = entry.converted_ms = int(number * 1000 / fps)
        last_n = int(math.ceil((entry.duration + 1.0) * fps)) if entry.duration else 1 << 30
        probe = fastconv.KeyframeProbe(entry.path)
        decoder = {}                    # {"decoder": …} une fois choisi par le premier morceau
        began = time.perf_counter()

        gop = [start]                   # début (s) du groupe d'images du prochain morceau

        def plan(n0):
            """Fin du morceau qui commence à n0 : la première image clé à
            2 s au moins, ou 4 s plus loin si les images clés sont trop
            espacées (fastconv.plan_chunk). Profil pi, après le premier :
            4 s au moins (moitié moins d'ouvertures du décodeur, P8)."""
            seconds = fastconv.CHUNK_SECONDS
            if self.cache is not None and self.cache.lean and n0 > first_n:
                seconds = LEAN_CHUNK_SECONDS
            n1, gop[0] = fastconv.plan_chunk(n0, fps, last_n, gop[0], probe.next_after, seconds)
            return n1

        def job(n0, n1, threads, spool=False):
            return dict({"spool": self.cache.spool_path() if spool and self.cache is not None else None,
                         "path": entry.path, "format": entry.fmt.name, "fps": fps, "delta": entry.delta,
                         "dither": entry.dither, "crop": entry.crop_source, "n0": n0, "n1": n1,
                         "threads": threads, "limit_cpu": self.limit_cpu, "smooth": entry.smooth,
                         "tolerance": self.options["tolerance"], "hc": self.options["hc"]}, **decoder)

        # Un morceau d'avance dans la file des processus : celui qui finit
        # enchaîne aussitôt, sans attendre que ce fil lise ses images et en
        # soumette un autre (P8 : avec 1 processus sur le Pi, il restait
        # inactif entre deux morceaux)
        # (seulement si le pool n'a pas plus de processus que workers : sinon
        # ce morceau partirait en même temps, malgré la limite de mémoire)
        depth = workers + 1 if executor is not None and workers >= self.cache.workers else workers

        def account(result):
            for stage, seconds in result["times"].items():
                entry.stage_s[stage] += seconds
            entry.stage_images += result.get("images", len(result["records"]))
            if entry.stage_images:
                # Coût d'une image sur un cœur (CONSO), et débit réel de tous les processus
                entry.convert_ms = sum(entry.stage_s.values()) * 1000 / entry.stage_images
                entry.throughput = entry.stage_images / max(1e-6, time.perf_counter() - began)

        inflight = deque()              # (futur, n1)
        try:
            n1 = plan(number)
            first = (number, n1)
            number = n1
            # Profil pi, précalcul : le premier morceau aussi dans un processus
            inline = not (executor is not None and (self.cache.lean or not self.inline_first))
            # Les processus commencent les morceaux suivants pendant que ce fil fait le premier
            while executor is not None and number < last_n and len(inflight) < depth - 1:
                n1 = plan(number)
                inflight.append((executor.submit(fastconv.convert_chunk, job(number, n1, 1, spool=True)), n1))
                number = n1
            emitted = [0]

            def emit(record):
                entry.add(record, bool(record[1] & 1))
                emitted[0] += 1
                self._wait_room()
            if not inline:
                # Profil pi : le premier morceau aussi dans un processus de
                # conversion (le processus principal ne garde ni décodeur ni
                # tampons : sa mémoire reste celle du cache)
                inflight.appendleft((executor.submit(fastconv.convert_chunk, job(*first, 1, spool=True)),
                                     first[1]))
                ended = False
            else:
                result = fastconv.convert_chunk(job(*first, 0 if executor is None else 2), emit=emit,
                                                stop=self.stop_event.is_set)
                result["images"] = emitted[0]
                entry.advance(int(first[1] * 1000 / fps))
                account(result)
                ended = result["ended"]
                decoder["decoder"] = result.get("decoder")
                meter.release_memory()
            while not self.stop_event.is_set() and not ended:
                if executor is None:
                    if number >= last_n:
                        break
                    self._wait_lead(int(number * 1000 / fps))
                    n1 = plan(number)
                    mark = emitted[0]
                    result = fastconv.convert_chunk(job(number, n1, 0), emit=emit, stop=self.stop_event.is_set)
                    result["images"] = emitted[0] - mark
                    number = n1
                else:
                    if not inflight:
                        break
                    future, n1 = inflight.popleft()
                    while True:
                        try:
                            result = future.result(timeout=0.1)
                            break
                        except FutureTimeout:
                            if self.stop_event.is_set():
                                return
                    if "decoder" not in decoder and "decoder" in result:
                        decoder["decoder"] = result["decoder"]
                    records = fastconv.read_spool(result["spool"]) if result.get("spool") else result["records"]
                    result["images"] = len(records)
                    for record in records:
                        entry.add(record, bool(record[1] & 1))
                        self._wait_room()       # vidéo plus grosse que le cache : on glisse
                        if self.stop_event.is_set():
                            return
                    del records
                    meter.release_memory()
                    # Le suivant part dès qu'une place se libère ; pendant la
                    # lecture, avec assez d'avance, un seul à la fois
                    while number < last_n and not self.stop_event.is_set():
                        lead = self._lead_ms(int(number * 1000 / fps))
                        easy = lead is not None and lead >= LEAD_EASY_SECONDS * 1000
                        if inflight and (easy or len(inflight) >= depth):
                            break
                        self._wait_room()
                        self._wait_lead(int(number * 1000 / fps))
                        n_next = plan(number)
                        inflight.append((executor.submit(fastconv.convert_chunk, job(number, n_next, 1, spool=True)), n_next))
                        number = n_next
                entry.advance(int(n1 * 1000 / fps))
                account(result)
                ended = result["ended"]
        finally:
            probe.close()
            for future, _ in inflight:
                if not future.cancel():
                    future.add_done_callback(_drop_spool)
        if self.stop_event.is_set():
            return
        if entry.duration and entry.converted_ms > entry.duration * 1000:
            entry.converted_ms = int(entry.duration * 1000)

    def _convert_frames(self):
        source = self._source(NativeConverter(self.entry.fmt))
        try:
            self._convert_source(source)
        finally:
            source.close()

    def _convert_source(self, source):
        entry, fmt, fps = self.entry, self.entry.fmt, self.entry.fps
        if source.duration and not entry.duration:
            entry.duration = source.duration
        start = self.start_s
        if start > 0:
            source.seek(start)
        converter = PilConverter(fmt, entry.dither)
        tiler = Tiler(fmt, delta=entry.delta, refresh=False, tolerance=self.options["tolerance"],
                      measure=True, hc=self.options["hc"])
        number = int(round(start * fps))
        with entry.lock:
            entry.start_ms = entry.converted_ms = int(number * 1000 / fps)
        last_frame = None
        palette = None
        while not self.stop_event.is_set():
            began = time.perf_counter()
            cpu_began = time.thread_time()
            t = number / fps
            image = source.frame_at(t + 0.5 / fps)
            if image is None:
                break
            number += 1
            if image is last_frame:
                entry.advance(int(number * 1000 / fps))     # même image (source plus lente)
                continue
            last_frame = image
            if entry.crop is not None:
                image = image.crop(entry.crop)
            if entry.smooth:
                # Sans PyAV : flou léger par Pillow (pas de débruitage dans le temps)
                image = image.convert("RGB").filter(_smooth_filter())
            palette = self._emit(tiler, converter, t, image, palette)
            self._account(began, cpu_began)
            self._wait_room()
            self._wait_lead(int(number * 1000 / fps))
        if source.duration and not entry.duration:
            entry.duration = source.duration

    def _emit(self, tiler, converter, t, image, palette):
        entry = self.entry
        frame = converter.convert(image)
        colors = getattr(frame, "palette", None)
        ms = int(t * 1000 + 1e-6)       # par défaut : 66 ms, pas 67, pour qu'elle parte à 1/15 s
        key = not entry.delta or self._last_key_ms is None or ms - self._last_key_ms >= 1000
        if colors is not palette:
            key = True                  # autres couleurs : tout l'écran
            palette = colors
        if key:
            tiler.request_keyframe()
            self._last_key_ms = ms
        bodies = []
        for payload in tiler.tiles(frame):
            body = bytearray(payload[5:])
            body[6] &= ~LAST_OF_IMAGE & 0xFF
            bodies.append(bytes(body))
        entry.add((ms, 1 if key else 0, bodies, palette if key else None, bytes(tiler.scores)), key)
        return palette

    def _account(self, began, cpu_began):
        entry = self.entry
        if self.limit_cpu > 1.0:
            # Processeur plus lent : la conversion dure limit_cpu fois plus
            spent = time.perf_counter() - began
            cpu = time.thread_time() - cpu_began
            self.stop_event.wait(max(cpu, spent) * (self.limit_cpu - 1.0))
        per_image = (time.perf_counter() - began) * 1000
        entry.convert_ms = per_image if entry.images <= 1 else 0.9 * entry.convert_ms + 0.1 * per_image


def _drop_spool(future):
    """Morceau abandonné (arrêt, saut) : son fichier d'images est effacé."""
    try:
        result = future.result()
    except BaseException:
        return
    if result.get("spool"):
        try:
            os.unlink(result["spool"])
        except OSError:
            pass


LEAN_CHUNK_SECONDS = 4.0        # profil pi : morceaux après le premier (P8)


class Cache:
    """Vidéos converties, en mémoire, de la plus ancienne à la plus récente
    (lecture = la plus récente). Une seule conversion à la fois."""

    def __init__(self, limit_mb=None, limit_cpu=1.0, log=print, workers=None, **options):
        self.limit_mb = limit_mb or meter.default_cache_mb()
        self.limit_bytes = self.limit_mb * meter.MB
        self.limit_cpu = limit_cpu
        self.log = log
        self.lock = threading.RLock()
        self.entries = OrderedDict()    # clé -> Converted
        self.converter = None
        # Processus de conversion (vraies vidéos) ; 0 : tout dans le fil de conversion
        self.workers = fastconv.default_workers() if workers is None else max(0, workers)
        self._executor = None
        unknown = set(options) - set(DEFAULT_OPTIONS)
        if unknown:
            raise TypeError(f"réglages inconnus : {sorted(unknown)}")
        self.options = dict(DEFAULT_OPTIONS, **options)
        self._spool_dir = None
        self._spool_count = 0
        # Profil pi (PISIM_PROFIL=pi) : mémoire au plus juste (voir _convert_chunks)
        self.lean = os.environ.get("PISIM_PROFIL") == "pi"

    def executor(self):
        """Les processus de conversion, démarrés à la première vidéo (ou par
        start_workers) ; None s'il n'en faut pas ou s'ils ne démarrent pas."""
        if self.workers < 1:
            return None
        broken = getattr(self._executor, "_broken", False) if self._executor is not None else False
        if broken:
            # Un processus est mort (le 16/12 sur un Pi : sémaphore du pool
            # effacé, SemLock._rebuild) : le pool ne sert plus jamais ;
            # on en démarre un neuf au lieu d'échouer à chaque essai
            self.pool_restarts = getattr(self, "pool_restarts", 0) + 1
            self.log(f"processus de conversion cassés ({broken}) : relancés")
            self._shutdown(wait_s=0)
        if self._executor is None:
            try:
                import multiprocessing
                from concurrent.futures import ProcessPoolExecutor
                options = {}
                if sys.version_info >= (3, 11):
                    options["max_tasks_per_child"] = fastconv.WORKER_TASKS_LEAN if self.lean else fastconv.WORKER_TASKS
                self._executor = ProcessPoolExecutor(max_workers=self.workers,
                                                     mp_context=fastconv.pool_context(),
                                                     initializer=fastconv.worker_init, **options)
            except (OSError, ImportError, ValueError) as error:
                self.log(f"processus de conversion impossibles ({error}) : un seul fil")
                self.workers = 0
                return None
        return self._executor

    def start_workers(self):
        """Démarre les processus tout de suite (Python, PyAV : ~0,5 s chacun
        sur un Pi), pour que la première vidéo n'attende pas."""
        executor = self.executor()
        if executor is None:
            return
        try:
            for future in [executor.submit(fastconv.ping) for _ in range(self.workers)]:
                future.result(timeout=60)
        except Exception as error:
            self.log(f"processus de conversion indisponibles ({error}) : un seul fil")
            self._shutdown()
            self.workers = 0

    def worker_pids(self):
        """Pid des processus de conversion (pour la charge : CPU, mémoire)."""
        executor = self._executor
        processes = getattr(executor, "_processes", None) if executor is not None else None
        try:
            return list(processes.keys()) if processes else []
        except RuntimeError:
            return []

    def _shutdown(self, wait_s=1.0):
        """Arrête les processus de conversion : chacun finit l'image en
        cours et s'en va ; au-delà de wait_s, il est terminé."""
        executor, self._executor = self._executor, None
        if executor is None:
            return
        processes = list((getattr(executor, "_processes", None) or {}).values())
        # shutdown(wait=True) dans un fil, jamais wait=False : avec
        # wait=False, le pool oublie ses processus (_processes = None) alors
        # que son fil de gestion tourne encore ; s'il remplace alors un
        # processus (max_tasks_per_child) ou en démarre un, Python 3.13 avant
        # 3.13.4 (gh-132969, Raspberry Pi OS) plantait dans ce fil :
        # « TypeError: object of type 'NoneType' has no len() »
        done = threading.Event()

        def stop():
            try:
                executor.shutdown(wait=True, cancel_futures=True)
            except Exception:
                pass
            finally:
                done.set()
        threading.Thread(target=stop, daemon=True, name="arrêt des processus de conversion").start()
        if not done.wait(wait_s):
            # Un morceau trop long à finir : les processus sont terminés, le
            # fil de gestion voit le pool cassé et s'arrête
            for process in list((getattr(executor, "_processes", None) or {}).values()) + processes:
                if process.is_alive():
                    process.terminate()
            done.wait(2.0)

        def wait_until(deadline):
            # Pas join : le fil de gestion du pool attend aussi ces processus,
            # et join peut rendre la main avant que is_alive() le voie
            while time.monotonic() < deadline and any(p.is_alive() for p in processes):
                time.sleep(0.01)
        wait_until(time.monotonic() + 0.5)

    @property
    def bytes(self):
        with self.lock:
            return sum(entry.bytes for entry in self.entries.values())

    @property
    def convert_ms(self):
        converter = self.converter
        return converter.entry.convert_ms if converter is not None else 0.0

    def make_room(self, keep):
        """Jette les plus anciennes jusqu'à tenir dans la limite (sauf keep)."""
        with self.lock:
            for key in list(self.entries):
                if self.bytes <= self.limit_bytes:
                    return
                if self.entries[key] is not keep:
                    dropped = self.entries.pop(key)
                    self.log(f"cache : {dropped.name} ({dropped.fmt.name}) jetée")

    def _stop_converter(self):
        converter = self.converter
        if converter is None:
            return
        converter.stop()
        converter.join(5.0)
        entry = converter.entry
        with self.lock:
            if not entry.complete and self.entries.get(entry.key) is entry:
                del self.entries[entry.key]       # inachevée : pas gardée
            self.converter = None

    @staticmethod
    def key(path, fmt_name, fps, delta, dither):
        stat = os.stat(path)
        return (os.path.abspath(path), stat.st_size, stat.st_mtime, fmt_name, fps, bool(delta),
                dither if FORMATS[fmt_name].bpp == 1 and not FORMATS[fmt_name].yuv else None)

    def open(self, path, fmt_name, fps, delta, dither, duration=None):
        """(vidéo convertie selon ces réglages, True si sa conversion
        commence) : du cache s'il l'a, sinon une nouvelle conversion."""
        key = self.key(path, fmt_name, fps, delta, dither)
        with self.lock:
            entry = self.entries.get(key)
            converting = self.converter is not None and self.converter.entry is entry
            if entry is not None and entry.error is None and not entry.partial and (entry.complete or converting):
                self.entries.move_to_end(key)
                return entry, False
        entry = Converted(key, path, FORMATS[fmt_name], fps, delta, dither)
        entry.duration = duration       # connue de la liste : POSITION la donne dès le début
        return self._start(entry), True

    def _start(self, entry, start_s=0.0):
        self._stop_converter()
        with self.lock:
            self.entries[entry.key] = entry
            self.entries.move_to_end(entry.key)
            self.converter = Converter(entry, self, start_s, self.limit_cpu, self.log)
        self.converter.start()
        return entry

    def restart(self, entry, start_s):
        """Avance hors de ce qui est converti : on reconvertit à partir de
        start_s (l'ancienne conversion est abandonnée, le recadrage gardé)."""
        new = Converted(entry.key, entry.path, entry.fmt, entry.fps, entry.delta, entry.dither)
        new.partial = start_s > 0       # ne commence pas au début : pas gardée telle quelle
        new.duration = entry.duration
        new.crop, new.crop_decided, new.crop_source = entry.crop, entry.crop_decided, entry.crop_source
        new.dithered, new.smooth = entry.dithered, entry.smooth
        new.play_ms = int(start_s * 1000)
        new.start_ms = new.converted_ms = int(int(round(start_s * entry.fps)) * 1000 / entry.fps)
        with self.lock:
            if self.entries.get(entry.key) is entry:
                del self.entries[entry.key]
        return self._start(new, start_s)

    def release(self, entry):
        """Fin de lecture. Une conversion commencée au début continue (la
        relire ensuite part tout de suite) ; une vidéo partielle (fenêtre
        glissante, reprise après une avance) ou en erreur n'est pas gardée."""
        if entry.partial or entry.error is not None:
            if self.converter is not None and self.converter.entry is entry:
                self._stop_converter()
            with self.lock:
                if self.entries.get(entry.key) is entry:
                    del self.entries[entry.key]
        self.make_room(entry if not entry.complete else None)

    def describe(self) -> str:
        with self.lock:
            count = len(self.entries)
        return f"cache : {count} vidéo{'s' if count > 1 else ''}, {self.bytes / meter.MB:.1f} Mo " \
               f"sur {self.limit_mb} Mo"

    def spool_path(self) -> str:
        """Fichier temporaire pour les images d'un morceau converti par un
        processus (dossier du cache, effacé par close)."""
        import tempfile
        with self.lock:
            if self._spool_dir is None:
                self._spool_dir = tempfile.mkdtemp(prefix="pisim-")
            self._spool_count += 1
            return os.path.join(self._spool_dir, f"morceau-{self._spool_count}.bin")

    def close(self):
        self._stop_converter()
        self._shutdown()
        if self._spool_dir is not None:
            import shutil
            shutil.rmtree(self._spool_dir, ignore_errors=True)
            self._spool_dir = None


class MemoryTiles(NumvTiles):
    """Lecture d'une vidéo convertie (même interface que numv.NumvTiles,
    plus ready/ahead/prepare_percent pour le Streamer)."""

    adaptive = True                     # écarts mesurés à la conversion (Tiler.scores)

    def __init__(self, cache: Cache, entry: Converted):
        self.cache = cache
        self.entry = entry
        self.fmt = entry.fmt
        self.name = entry.name
        self.frame_period = 1 / entry.fps
        self.skipped = 0
        self._image = 0
        self._serial = 0
        self._screen = OrderedDict()
        self._pending = OrderedDict()
        self._next = None
        self.palette = None
        self._init_sending()
        self._position = entry.base
        self._last_ms = 0
        with entry.lock:
            entry.readers += 1

    @property
    def duration(self):
        return self.entry.duration

    def close(self):
        with self.entry.lock:
            self.entry.readers -= 1
            self.entry.lock.notify_all()
        self.cache.release(self.entry)

    def __del__(self):
        pass

    def _read_image(self):
        record = self.entry.record(self._position)
        if record is None:
            return None
        self._position += 1
        self._last_ms = record[0]
        self.entry.play_ms = record[0]
        return record

    def _seek_to(self, index):
        self._position = index
        self._screen.clear()
        self._pending.clear()
        self._shown.clear()
        self._waiting.clear()
        self._next = self._read_image()

    def _at_end(self, ms):
        if self.entry.error is not None:
            return True
        end = self.entry.end_ms()
        return self.entry.complete and end is not None and ms >= end

    # --- Pour le Streamer ---

    def ready(self, t) -> bool:
        return self.entry.available(t * 1000)

    def ahead(self, t) -> float:
        return self.entry.ahead_seconds(t * 1000)

    def prepare_percent(self, t) -> int:
        return min(100, int(100 * self.ahead(t) / BUFFER_SECONDS))

    @property
    def error(self):
        return self.entry.error

    def seek(self, t: float) -> float:
        """Repart de t si c'est converti (depuis l'image clé qui précède) ;
        au-delà (ou avant la fenêtre glissante), la conversion repart de t."""
        entry = self.entry
        duration = entry.duration
        if duration:
            t = max(0.0, min(t, duration - 0.5))
        ms = max(0, int(t * 1000))
        with entry.lock:
            in_window = entry.keys and entry.keys[0][0] <= ms and \
                (entry.complete or ms <= entry.converted_ms + BUFFER_SECONDS * 1000)
            target = None
            if in_window:
                for time_ms, index in entry.keys:
                    if time_ms <= ms:
                        target = (time_ms, index)
        if target is None:
            # La lecture attend (PRÉPARATION) que la conversion reparte d'ici
            new = self.cache.restart(entry, t)
            with entry.lock:
                entry.readers -= 1
            with new.lock:
                new.readers += 1
            self.entry = entry = new
            self._seek_to(entry.base)
            return entry.start_ms / 1000
        # De l'image clé jusqu'à t : appliquées sans être envoyées (l'écran
        # entier part ensuite, tel qu'il est à t)
        self._seek_to(target[1])
        while self._next is not None and self._next[0] <= ms:
            self._apply(self._next)
            self._next = self._read_image()
        return ms / 1000

    def restart(self):
        self.seek(0.0)

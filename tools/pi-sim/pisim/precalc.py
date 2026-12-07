"""Précalcul de la bibliothèque (`library --precalc`) : chaque vidéo est
convertie d'avance, sur le disque, avec les réglages par défaut de l'app
Vidéo (PlaySettings() : 160x120, 16 bits, 15 images/s, delta). Une
lecture avec ces réglages part alors tout de suite, sans conversion ni
processus de conversion occupés (le Pi garde son CPU pour l'envoi).

- Fichiers : DOSSIER/.precalc/NOM.CLÉ.numv (.numv version 3 : avec les
  écarts des tuiles, la qualité peut baisser à la lecture comme pour une
  conversion à la demande). CLÉ résume la source (taille, date) et les
  réglages : une source modifiée est reconvertie, les fichiers périmés
  sont effacés.
- Un fil d'arrière-plan convertit une vidéo après l'autre, par le même
  chemin que la conversion à la demande (convert.Converter, filtres
  ffmpeg, processus de conversion du cache) ; il se met en pause pendant
  une lecture (pause()/resume()) et reprend ensuite.
- Les .numv et les fichiers déjà au bon format ne sont pas précalculés.
"""

import hashlib
import os
import threading

from . import convert, numv
from .video import FORMATS, VideoError

FOLDER = ".precalc"


def settings_key(settings, options) -> tuple:
    """Ce qui change le fichier précalculé : réglages de lecture et de
    conversion (tolérance, lissage, LZ4)."""
    return settings.key() + (options.get("tolerance"), options.get("smooth"), options.get("hc"))


def path_for(source_path: str, settings, options) -> str:
    stat = os.stat(source_path)
    digest = hashlib.sha1(repr((stat.st_size, int(stat.st_mtime), settings_key(settings, options)))
                          .encode()).hexdigest()[:12]
    folder = os.path.join(os.path.dirname(os.path.abspath(source_path)), FOLDER)
    return os.path.join(folder, f"{os.path.basename(source_path)}.{digest}.numv")


class _DiskConverted(convert.Converted):
    """Converted qui écrit chaque image dans un .numv au lieu de la garder
    en mémoire (rien ne reste dans le cache)."""

    def __init__(self, key, path, fmt, fps, delta, dither, writer, gate, stop):
        super().__init__(key, path, fmt, fps, delta, dither)
        self.writer, self.gate, self.stop_event = writer, gate, stop

    def add(self, record, key_frame):
        # Lecture en cours : on attend (le Converter n'envoie pas d'autre
        # morceau aux processus de conversion pendant ce temps)
        while not self.gate.wait(0.2):
            if self.stop_event.is_set():
                return
        self.writer.write(record)
        with self.lock:
            self.converted_ms = max(self.converted_ms, record[0] + int(1000 / self.fps))
            self.images += 1
            self.lock.notify_all()


class Precalc:
    """Le fil qui précalcule la bibliothèque, et ce qui est prêt."""

    def __init__(self, library, cache, settings, log=print):
        self.library, self.cache, self.settings, self.log = library, cache, settings, log
        self.options = dict(cache.options)
        self._gate = threading.Event()
        self._gate.set()                # ouvert : la conversion avance
        self._stop = threading.Event()
        self._converter = None
        self.done = 0
        self.failed = 0
        self.thread = None

    # --- Ce qui est prêt ---

    def ready_path(self, item, settings):
        """Fichier précalculé pour cette vidéo et ces réglages, ou None."""
        if settings is None or settings.key() != self.settings.key() or item.path.lower().endswith(".numv"):
            return None
        try:
            path = path_for(item.path, settings, self.options)
        except OSError:
            return None
        return path if os.path.isfile(path) else None

    # --- Le fil ---

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True, name="précalcul")
        self.thread.start()

    def pause(self):
        self._gate.clear()

    def resume(self):
        self._gate.set()

    def stop(self, wait_s=5.0):
        self._stop.set()
        self._gate.set()
        converter = self._converter
        if converter is not None:
            converter.stop()
        if self.thread is not None:
            self.thread.join(wait_s)

    def _wanted(self):
        """(item, fichier) à convertir, et les fichiers à garder."""
        todo, keep = [], set()
        for item in self.library.scan():
            if not item.playable or item.path.lower().endswith(".numv"):
                continue
            try:
                path = path_for(item.path, self.settings, self.options)
            except OSError:
                continue
            keep.add(path)
            if not os.path.isfile(path):
                todo.append((item, path))
        return todo, keep

    def clean(self, keep):
        """Efface les fichiers précalculés périmés (source changée ou
        disparue, autres réglages) et les .part interrompus."""
        removed = 0
        for folder in self.library.folders:
            directory = os.path.join(folder, FOLDER)
            if not os.path.isdir(directory):
                continue
            for name in os.listdir(directory):
                path = os.path.abspath(os.path.join(directory, name))
                if path in keep or not (name.endswith(".numv") or name.endswith(".numv.part")):
                    continue
                try:
                    os.unlink(path)
                    removed += 1
                except OSError:
                    pass
        return removed

    def _run(self):
        try:
            todo, keep = self._wanted()
            removed = self.clean({os.path.abspath(p) for p in keep})
            if removed:
                self.log(f"précalcul : {removed} fichier{'s' if removed > 1 else ''} périmé{'s' if removed > 1 else ''} effacé{'s' if removed > 1 else ''}")
            ready = len(keep) - len(todo)
            self.log(f"précalcul ({self.settings.describe()}) : {ready} prête{'s' if ready > 1 else ''}, "
                     f"{len(todo)} à convertir")
            for item, path in todo:
                if self._stop.is_set():
                    return
                self.convert(item, path)
            if todo:
                self.log(f"précalcul terminé : {self.done} convertie{'s' if self.done > 1 else ''}"
                         + (f", {self.failed} en échec" if self.failed else ""))
        except Exception as error:      # jamais la bibliothèque arrêtée pour ça
            self.log(f"précalcul interrompu : {error}")

    def convert(self, item, path) -> bool:
        """Une vidéo, de bout en bout (dans le fil appelant)."""
        settings = self.settings
        fmt = FORMATS[settings.format_name]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        writer = numv.Writer(path, fmt, settings.fps, item.name)
        entry = _DiskConverted(("précalcul", path), item.path, fmt, settings.fps, settings.delta,
                               settings.dither_name, writer, self._gate, self._stop)
        entry.duration = item.duration
        converter = convert.Converter(entry, self.cache, 0.0, self.cache.limit_cpu, self.log,
                                      max_inflight=1, inline_first=False)
        self._converter = converter
        try:
            converter.run()                 # ici, pas un fil de plus
        finally:
            self._converter = None
        if self._stop.is_set() or entry.error is not None or not entry.complete:
            writer.abort()
            if entry.error is not None:
                self.failed += 1
                self.log(f"précalcul de {item.name} : échec ({entry.error})")
            return False
        try:
            header = writer.close(int(entry.duration * 1000) if entry.duration else None)
        except (VideoError, OSError) as error:
            self.failed += 1
            self.log(f"précalcul de {item.name} : échec ({error})")
            return False
        self.done += 1
        size = os.path.getsize(path)
        self.log(f"précalculée : {item.name} ({header.images} images, {size / 1024 / 1024:.1f} Mo)")
        return True

"""Charge de pi-sim, sans dépendance native (pas de psutil) : CPU par
time.process_time (tous les fils du processus : plus de 100 % sur
plusieurs cœurs) ; mémoire par ctypes sous Windows, /proc sous Linux (le
Pi), mach (ctypes) sous macOS, sinon resource (pic). Chaque fonction
renvoie None si elle ne sait pas.

Une mesure ne fait jamais planter pi-sim : toute erreur (y compris
ctypes.ArgumentError) donne None, affiché « ? », avec un seul
avertissement par mesure dans la console (warn, remplacé par le journal
de pi-sim au lancement)."""

import functools
import os
import sys
import time

MB = 1024 * 1024


def _default_warn(message):
    print(f"pi-sim : {message}", file=sys.stderr, flush=True)


warn = _default_warn
_warned = set()


def _report(name, error):
    if name not in _warned:
        _warned.add(name)
        warn(f"mesure {name} impossible ({type(error).__name__} : {error}) ; « ? » à la place")


def _guarded(name):
    """La fonction mesure : None (et un avertissement, une fois) au lieu
    d'une exception."""
    def wrap(function):
        @functools.wraps(function)
        def guarded(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except Exception as error:      # ctypes.ArgumentError, OSError, ValueError…
                _report(name, error)
                return None
        return guarded
    return wrap


def show_mb(value, width=0, unit=" Mo") -> str:
    """Mo, ou « ? » si la mesure n'a rien donné."""
    text = "?" if value is None else f"{value:.0f}"
    return f"{text:>{width}}{unit}" if width else f"{text}{unit}"


_WIN32 = None


def _win32():
    """kernel32 et psapi avec les types de chaque fonction déclarés : sans
    argtypes/restype, ctypes passe un HANDLE 64 bits comme un int 32 bits
    (« int too long to convert », ou un handle tronqué : mémoire à 0). Nos
    propres WinDLL : les réglages des autres modules (priority) n'y
    touchent pas."""
    global _WIN32
    if _WIN32 is None:
        import ctypes
        from ctypes import wintypes
        from types import SimpleNamespace

        class MemoryStatus(ctypes.Structure):
            _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        class Counters(ctypes.Structure):           # PROCESS_MEMORY_COUNTERS
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        HANDLE, DWORD, BOOL = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
        FILETIME_P = ctypes.POINTER(wintypes.FILETIME)
        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetCurrentProcess.restype = HANDLE
        kernel32.OpenProcess.argtypes = [DWORD, BOOL, DWORD]
        kernel32.OpenProcess.restype = HANDLE
        kernel32.CloseHandle.argtypes = [HANDLE]
        kernel32.CloseHandle.restype = BOOL
        kernel32.GetProcessTimes.argtypes = [HANDLE, FILETIME_P, FILETIME_P, FILETIME_P, FILETIME_P]
        kernel32.GetProcessTimes.restype = BOOL
        kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MemoryStatus)]
        kernel32.GlobalMemoryStatusEx.restype = BOOL
        psapi.GetProcessMemoryInfo.argtypes = [HANDLE, ctypes.POINTER(Counters), DWORD]
        psapi.GetProcessMemoryInfo.restype = BOOL
        _WIN32 = SimpleNamespace(ctypes=ctypes, wintypes=wintypes, kernel32=kernel32, psapi=psapi,
                                 MemoryStatus=MemoryStatus, Counters=Counters)
    return _WIN32


def _windows_working_set(handle):
    w = _win32()
    counters = w.Counters()
    counters.cb = w.ctypes.sizeof(w.Counters)
    if not w.psapi.GetProcessMemoryInfo(handle, w.ctypes.byref(counters), counters.cb):
        return None
    return counters.WorkingSetSize


def _windows_memory_status():
    w = _win32()
    status = w.MemoryStatus()
    status.dwLength = w.ctypes.sizeof(w.MemoryStatus)
    if not w.kernel32.GlobalMemoryStatusEx(w.ctypes.byref(status)):
        return None
    return status


def _proc_meminfo():
    values = {}
    with open("/proc/meminfo") as f:
        for line in f:
            key, _, rest = line.partition(":")
            parts = rest.split()
            if parts:
                values[key] = int(parts[0]) * 1024
    return values


@_guarded("de la mémoire de la machine")
def total_memory():
    """Mémoire physique de la machine (octets)."""
    try:
        if sys.platform == "win32":
            status = _windows_memory_status()
            return status.ullTotalPhys if status else None
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError):
        return None


@_guarded("de la mémoire disponible")
def available_memory():
    """Mémoire encore disponible (octets) ; sous macOS, faute de mieux, la
    moitié de la mémoire physique."""
    try:
        if sys.platform == "win32":
            status = _windows_memory_status()
            return status.ullAvailPhys if status else None
        if os.path.exists("/proc/meminfo"):
            info = _proc_meminfo()
            return info.get("MemAvailable", info.get("MemFree"))
        total = total_memory()
        return total // 2 if total else None
    except (OSError, ValueError, AttributeError):
        return None


# Machine à peu de mémoire (Raspberry Pi Zero 2 W : 512 Mo, ~416 Mo
# visibles) : profil pi automatique, un seul processus de conversion
LOW_MEMORY_BYTES = 1024 * MB


def low_memory_machine() -> bool:
    """Moins de 1 Go de mémoire physique (le Pi Zero 2 W)."""
    total = total_memory()
    return bool(total) and total < LOW_MEMORY_BYTES


def _linux_pss(pid="self"):
    """Linux : part proportionnelle de la mémoire résidente (Pss, octets) :
    une page partagée par n processus (bibliothèques de FFmpeg, numpy,
    Pillow, Python) compte pour 1/n dans chacun. La somme sur pi-sim et ses
    processus de conversion est donc la mémoire qu'ils occupent vraiment ;
    VmRSS compte ces bibliothèques une fois par processus. None si le noyau
    ne la donne pas (avant 4.14 : pas de smaps_rollup)."""
    try:
        with open(f"/proc/{pid}/smaps_rollup") as f:
            for line in f:
                if line.startswith("Pss:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        return None
    return None


def _linux_rss(pid="self"):
    with open(f"/proc/{pid}/status") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    return None


@_guarded("de la mémoire de pi-sim")
def process_memory():
    """Mémoire utilisée par ce processus (octets) : ensemble de travail sous
    Windows, Pss (sinon VmRSS) sous Linux, empreinte physique sous macOS."""
    try:
        if sys.platform == "win32":
            return _windows_working_set(_win32().kernel32.GetCurrentProcess())
        if os.path.exists("/proc/self/status"):
            return _linux_pss() or _linux_rss()
        if sys.platform == "darwin":
            used = _mac_footprint(os.getpid()) or _mach_resident_size()
            if used:
                return used
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024
    except (OSError, ValueError, AttributeError, ImportError):
        return None


def _mac_footprint(pid):
    """macOS : empreinte physique d'un processus (ri_phys_footprint, ce que
    montre le Moniteur d'activité). La mémoire résidente compte aussi les
    pages libérées que le système reprendra (souvent des centaines de Mo de
    trop après une conversion)."""
    import ctypes
    import ctypes.util

    class RusageInfoV2(ctypes.Structure):
        _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(name, ctypes.c_uint64) for name in (
            "user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins", "wired_size",
            "resident_size", "phys_footprint", "proc_start_abstime", "proc_exit_abstime",
            "child_user_time", "child_system_time", "child_pkg_idle_wkups", "child_interrupt_wkups",
            "child_pageins", "child_elapsed_abstime", "diskio_bytesread", "diskio_byteswritten")]
    libproc = ctypes.CDLL(ctypes.util.find_library("proc"))
    info = RusageInfoV2()
    RUSAGE_INFO_V2 = 2
    if libproc.proc_pid_rusage(pid, RUSAGE_INFO_V2, ctypes.byref(info)) != 0:
        return None
    return info.phys_footprint or None


def _mach_resident_size():
    """macOS : mémoire résidente actuelle (task_info, MACH_TASK_BASIC_INFO)."""
    import ctypes
    import ctypes.util

    class TaskBasicInfo(ctypes.Structure):
        _fields_ = [("virtual_size", ctypes.c_uint64), ("resident_size", ctypes.c_uint64),
                    ("resident_size_max", ctypes.c_uint64), ("user_time", ctypes.c_int32 * 2),
                    ("system_time", ctypes.c_int32 * 2), ("policy", ctypes.c_int32),
                    ("suspend_count", ctypes.c_int32)]
    libc = ctypes.CDLL(ctypes.util.find_library("c"))
    libc.mach_task_self.restype = ctypes.c_uint32
    info = TaskBasicInfo()
    count = ctypes.c_uint32(ctypes.sizeof(TaskBasicInfo) // 4)
    MACH_TASK_BASIC_INFO = 20
    if libc.task_info(libc.mach_task_self(), MACH_TASK_BASIC_INFO, ctypes.byref(info), ctypes.byref(count)) != 0:
        return None
    return info.resident_size


def _mach_timebase():
    import ctypes
    import ctypes.util

    class Timebase(ctypes.Structure):
        _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]
    libc = ctypes.CDLL(ctypes.util.find_library("c"))
    info = Timebase()
    libc.mach_timebase_info(ctypes.byref(info))
    return info.numer / info.denom if info.denom else 1.0


_TIMEBASE = None


@_guarded("des processus de conversion")
def child_usage(pid):
    """(secondes de CPU, mémoire résidente en octets) d'un autre processus
    (les processus de conversion), ou None."""
    global _TIMEBASE
    try:
        if os.path.exists(f"/proc/{pid}/stat"):
            with open(f"/proc/{pid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            ticks = os.sysconf("SC_CLK_TCK")
            cpu = (int(fields[11]) + int(fields[12])) / ticks          # utime, stime
            memory = _linux_pss(pid)
            if memory is None:
                with open(f"/proc/{pid}/statm") as f:
                    memory = int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
            return cpu, memory
        import ctypes
        if sys.platform == "win32":
            w = _win32()
            handle = w.kernel32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED_INFORMATION, VM_READ
            if not handle:
                return None
            try:
                times = [w.wintypes.FILETIME() for _ in range(4)]
                if not w.kernel32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                    return None
                cpu = sum((t.dwHighDateTime << 32 | t.dwLowDateTime) for t in times[2:]) / 1e7
                return cpu, _windows_working_set(handle)
            finally:
                w.kernel32.CloseHandle(handle)
        if sys.platform == "darwin":
            import ctypes.util

            class TaskInfo(ctypes.Structure):
                _fields_ = [("virtual_size", ctypes.c_uint64), ("resident_size", ctypes.c_uint64),
                            ("total_user", ctypes.c_uint64), ("total_system", ctypes.c_uint64),
                            ("threads_user", ctypes.c_uint64), ("threads_system", ctypes.c_uint64),
                            ("policy", ctypes.c_int32), ("faults", ctypes.c_int32),
                            ("pageins", ctypes.c_int32), ("cow_faults", ctypes.c_int32),
                            ("messages_sent", ctypes.c_int32), ("messages_received", ctypes.c_int32),
                            ("syscalls_mach", ctypes.c_int32), ("syscalls_unix", ctypes.c_int32),
                            ("csw", ctypes.c_int32), ("threadnum", ctypes.c_int32),
                            ("numrunning", ctypes.c_int32), ("priority", ctypes.c_int32)]
            libproc = ctypes.CDLL(ctypes.util.find_library("proc"))
            info = TaskInfo()
            PROC_PIDTASKINFO = 4
            if libproc.proc_pidinfo(pid, PROC_PIDTASKINFO, ctypes.c_uint64(0), ctypes.byref(info),
                                    ctypes.sizeof(info)) != ctypes.sizeof(info):
                return None
            if _TIMEBASE is None:
                _TIMEBASE = _mach_timebase()
            return ((info.total_user + info.total_system) * _TIMEBASE / 1e9,
                    _mac_footprint(pid) or info.resident_size)
    except (OSError, ValueError, AttributeError, IndexError):
        return None
    return None


class ProcessMeter:
    """CPU et mémoire de pi-sim, mesurés à chaque sample() depuis le
    précédent ; garde moyenne et maximums pour le bilan."""

    def __init__(self, clock=time.monotonic, cpu=time.process_time, memory=None, children=None):
        """children : fonction qui donne les pid des processus de conversion,
        comptés avec pi-sim (CPU et mémoire)."""
        self._clock = clock
        self._own_cpu = cpu
        self._memory = memory or process_memory
        self._children = children
        self._child_cpu = {}            # pid -> dernières secondes de CPU vues
        self._child_total = 0.0         # CPU cumulé des processus de conversion
        self._child_rss = 0
        self._cpu = lambda: self._own_cpu() + self._child_total
        self._wall0 = self._last_wall = clock()
        self._cpu0 = self._last_cpu = cpu()
        self.cpu_percent = 0.0          # dernier échantillon
        self.cpu_max = 0.0
        self.memory = None              # octets, dernier échantillon
        self.memory_max = 0

    def _poll_children(self):
        if self._children is None:
            return
        rss = 0
        try:
            pids = list(self._children() or ())
        except Exception as error:      # le pool s'arrête : pas de processus à compter
            _report("des processus de conversion", error)
            pids = []
        for pid in pids:
            usage = child_usage(pid)
            if usage is None:
                continue
            cpu, memory = usage
            previous = self._child_cpu.get(pid)
            if previous is not None and cpu >= previous:
                self._child_total += cpu - previous
            self._child_cpu[pid] = cpu
            rss += memory or 0
        self._child_rss = rss

    def sample(self):
        """(CPU % depuis l'échantillon précédent, mémoire en octets ou None) ;
        processus de conversion compris."""
        self._poll_children()
        wall, cpu = self._clock(), self._cpu()
        span = wall - self._last_wall
        if span > 0:
            self.cpu_percent = max(0.0, (cpu - self._last_cpu) * 100 / span)
            self.cpu_max = max(self.cpu_max, self.cpu_percent)
        self._last_wall, self._last_cpu = wall, cpu
        try:
            self.memory = self._memory()
        except Exception as error:      # une mesure ne fait jamais planter pi-sim
            _report("de la mémoire de pi-sim", error)
            self.memory = None
        if self.memory and self._child_rss:
            self.memory += self._child_rss
        if self.memory:
            self.memory_max = max(self.memory_max, self.memory)
        return self.cpu_percent, self.memory

    @property
    def cpu_mean(self) -> float:
        span = self._last_wall - self._wall0
        return (self._last_cpu - self._cpu0) * 100 / span if span > 0 else 0.0

    def describe(self) -> str:
        memory = f", mémoire {show_mb(self.memory_max / MB if self.memory_max else None)} au plus"
        return f"CPU {self.cpu_mean:.0f} % en moyenne (max {self.cpu_max:.0f} %){memory}"


_release = None


def release_memory() -> None:
    """Rend au système la mémoire libérée que l'allocateur C garde (images
    décodées, morceaux convertis : des Mo par morceau, jamais rendus sans
    cela) : malloc_trim (Linux, glibc ; le Pi), pression mémoire (macOS),
    _heapmin (Windows). Sans effet si l'appel n'existe pas."""
    global _release
    if _release is None:
        _release = False
        try:
            import ctypes
            if sys.platform.startswith("linux"):
                libc = ctypes.CDLL(None)
                trim = libc.malloc_trim
                trim.argtypes, trim.restype = [ctypes.c_size_t], ctypes.c_int
                _release = lambda: trim(0)
            elif sys.platform == "darwin":
                libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
                relief = libc.malloc_zone_pressure_relief
                relief.argtypes, relief.restype = [ctypes.c_void_p, ctypes.c_size_t], ctypes.c_size_t
                _release = lambda: relief(None, 0)
            elif os.name == "nt":
                crt = ctypes.CDLL("ucrtbase")
                heapmin = crt._heapmin
                heapmin.restype = ctypes.c_int
                _release = heapmin
        except (OSError, AttributeError):
            _release = False
    if _release:
        try:
            _release()
        except Exception:
            pass


def default_cache_mb(limit_mb: int = 200) -> int:
    """Cache des vidéos converties : 200 Mo au plus, et pas plus du quart de
    la mémoire disponible (Pi Zero 2 W : 512 Mo en tout), 16 Mo au moins."""
    available = available_memory()
    if not available:
        return limit_mb
    return max(16, min(limit_mb, int(available / MB / 4)))

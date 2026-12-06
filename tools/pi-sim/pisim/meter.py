"""Charge de pi-sim, sans dépendance native (pas de psutil) : CPU par
time.process_time (tous les fils du processus : plus de 100 % sur
plusieurs cœurs) ; mémoire par ctypes sous Windows, /proc sous Linux (le
Pi), mach (ctypes) sous macOS, sinon resource (pic). Chaque fonction
renvoie None si elle ne sait pas."""

import os
import sys
import time

MB = 1024 * 1024


def _windows_memory_status():
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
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


def total_memory():
    """Mémoire physique de la machine (octets)."""
    try:
        if sys.platform == "win32":
            status = _windows_memory_status()
            return status.ullTotalPhys if status else None
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError):
        return None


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


def process_memory():
    """Mémoire utilisée par ce processus (octets) : ensemble de travail sous
    Windows, VmRSS sous Linux, pic (ru_maxrss) sous macOS."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            counters = Counters()
            counters.cb = ctypes.sizeof(Counters)
            process = ctypes.windll.kernel32.GetCurrentProcess()
            if not ctypes.windll.psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb):
                return None
            return counters.WorkingSetSize
        if os.path.exists("/proc/self/status"):
            with open("/proc/self/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) * 1024
            return None
        if sys.platform == "darwin":
            resident = _mach_resident_size()
            if resident:
                return resident
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024
    except (OSError, ValueError, AttributeError, ImportError):
        return None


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
            with open(f"/proc/{pid}/statm") as f:
                rss = int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
            return cpu, rss
        import ctypes
        if sys.platform == "win32":
            from ctypes import wintypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED_INFORMATION, VM_READ
            if not handle:
                return None
            try:
                times = [wintypes.FILETIME() for _ in range(4)]
                if not kernel32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                    return None
                cpu = sum((t.dwHighDateTime << 32 | t.dwLowDateTime) for t in times[2:]) / 1e7
                counters = (ctypes.c_size_t * 10)()
                size = ctypes.sizeof(counters) + 8
                buffer = ctypes.create_string_buffer(size)
                ctypes.memmove(buffer, ctypes.byref(ctypes.c_uint32(size)), 4)
                rss = None
                if ctypes.windll.psapi.GetProcessMemoryInfo(handle, buffer, size):
                    rss = ctypes.c_size_t.from_buffer(buffer, 8 + ctypes.sizeof(ctypes.c_size_t)).value
                return cpu, rss
            finally:
                kernel32.CloseHandle(handle)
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
            return (info.total_user + info.total_system) * _TIMEBASE / 1e9, info.resident_size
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
        for pid in self._children() or ():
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
        self.memory = self._memory()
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
        memory = f", mémoire {self.memory_max / MB:.0f} Mo au plus" if self.memory_max else ""
        return f"CPU {self.cpu_mean:.0f} % en moyenne (max {self.cpu_max:.0f} %){memory}"


def default_cache_mb(limit_mb: int = 200) -> int:
    """Cache des vidéos converties : 200 Mo au plus, et pas plus du quart de
    la mémoire disponible (Pi Zero 2 W : 512 Mo en tout), 16 Mo au moins."""
    available = available_memory()
    if not available:
        return limit_mb
    return max(16, min(limit_mb, int(available / MB / 4)))

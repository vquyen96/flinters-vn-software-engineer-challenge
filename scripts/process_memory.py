"""Resident memory of a process tree, using only the standard library.

Windows uses Toolhelp32 + GetProcessMemoryInfo, Linux reads /proc, other POSIX systems
call `ps`. Peak values come from the OS where it tracks them (Windows PeakWorkingSetSize,
Linux VmHWM); elsewhere the current RSS stands in for the peak.
"""

import ctypes
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

KIB = 1024


@dataclass(frozen=True, slots=True)
class ProcessMemory:
    pid: int
    rss_bytes: int
    peak_rss_bytes: int


class MemoryProbe(Protocol):
    def parent_table(self) -> dict[int, int]:
        """Map every running pid to its parent pid."""
        ...

    def memory(self, pid: int) -> ProcessMemory | None:
        """Memory of one process, or None if it is gone or not readable."""
        ...


def descendants(root_pid: int, parents: dict[int, int]) -> list[int]:
    """root_pid followed by all of its descendants found in the parent table."""
    children: dict[int, list[int]] = defaultdict(list)
    for pid, parent in parents.items():
        if pid != parent:
            children[parent].append(pid)
    found, pending = [], [root_pid]
    while pending:
        pid = pending.pop()
        found.append(pid)
        pending.extend(children[pid])
    return found


def tree_memory(probe: MemoryProbe, root_pid: int) -> list[ProcessMemory]:
    """Memory of root_pid and every live descendant."""
    pids = descendants(root_pid, probe.parent_table())
    return [memory for pid in pids if (memory := probe.memory(pid)) is not None]


def default_probe() -> MemoryProbe:
    if sys.platform == "win32":
        return WindowsProbe()
    if Path("/proc/self/status").exists():
        return LinuxProbe()
    return PsProbe()


class LinuxProbe:
    def parent_table(self) -> dict[int, int]:
        table = {}
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                text = stat.read_text()
            except OSError:
                continue
            fields_after_name = text[text.rindex(")") + 2 :].split()
            table[int(stat.parent.name)] = int(fields_after_name[1])
        return table

    def memory(self, pid: int) -> ProcessMemory | None:
        try:
            lines = Path(f"/proc/{pid}/status").read_text().splitlines()
        except OSError:
            return None
        values = {
            key: int(rest.split()[0]) * KIB
            for key, _, rest in (line.partition(":") for line in lines)
            if key in ("VmRSS", "VmHWM")
        }
        if "VmRSS" not in values:
            return None
        return ProcessMemory(pid, values["VmRSS"], values.get("VmHWM", values["VmRSS"]))


class PsProbe:
    def __init__(self) -> None:
        self._rss: dict[int, int] = {}

    def parent_table(self) -> dict[int, int]:
        output = subprocess.run(
            ["ps", "-A", "-o", "pid=,ppid=,rss="], capture_output=True, text=True, check=True
        ).stdout
        table = {}
        self._rss = {}
        for line in output.splitlines():
            pid, parent, rss_kib = (int(value) for value in line.split())
            table[pid] = parent
            self._rss[pid] = rss_kib * KIB
        return table

    def memory(self, pid: int) -> ProcessMemory | None:
        rss = self._rss.get(pid)
        return None if rss is None else ProcessMemory(pid, rss, rss)


if sys.platform == "win32":
    from ctypes import wintypes

    _TH32CS_SNAPPROCESS = 0x00000002
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _PROCESS_VM_READ = 0x0010
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class _ProcessEntry32W(ctypes.Structure):
        _fields_ = (
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * wintypes.MAX_PATH),
        )

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = (
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        )

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    _kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W))
    _kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W))
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel32.K32GetProcessMemoryInfo.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessMemoryCounters),
        wintypes.DWORD,
    )

    class WindowsProbe:
        def parent_table(self) -> dict[int, int]:
            snapshot = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
            if snapshot == _INVALID_HANDLE_VALUE:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                return _read_process_entries(snapshot)
            finally:
                _kernel32.CloseHandle(snapshot)

        def memory(self, pid: int) -> ProcessMemory | None:
            access = _PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_VM_READ
            handle = _kernel32.OpenProcess(access, False, pid)
            if not handle:
                return None
            try:
                counters = _ProcessMemoryCounters()
                counters.cb = ctypes.sizeof(counters)
                if not _kernel32.K32GetProcessMemoryInfo(handle, counters, counters.cb):
                    return None
                return ProcessMemory(pid, counters.WorkingSetSize, counters.PeakWorkingSetSize)
            finally:
                _kernel32.CloseHandle(handle)

    def _read_process_entries(snapshot: int) -> dict[int, int]:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(entry)
        table = {}
        has_entry = _kernel32.Process32FirstW(snapshot, entry)
        while has_entry:
            table[entry.th32ProcessID] = entry.th32ParentProcessID
            has_entry = _kernel32.Process32NextW(snapshot, entry)
        return table

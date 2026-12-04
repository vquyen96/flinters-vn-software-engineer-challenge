"""Best-effort description of the machine a benchmark runs on (standard library only)."""

import ctypes
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

UNKNOWN = "unknown"
GIB = 1024**3


def machine_info() -> dict[str, str]:
    return {
        "OS": platform.platform(),
        "CPU": cpu_name(),
        "Physical cores": physical_cores(),
        "Logical cores": str(os.cpu_count() or UNKNOWN),
        "RAM": total_memory(),
        "Python": f"{platform.python_implementation()} {platform.python_version()}",
    }


def cpu_name() -> str:
    if sys.platform == "win32":
        import winreg

        key_path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    if sys.platform == "darwin":
        return _run(["sysctl", "-n", "machdep.cpu.brand_string"])
    match = re.search(r"^model name\s*:\s*(.+)$", _read("/proc/cpuinfo"), re.MULTILINE)
    return match.group(1).strip() if match else platform.processor() or UNKNOWN


def physical_cores() -> str:
    if sys.platform == "win32":
        command = "(Get-CimInstance Win32_Processor | Measure-Object NumberOfCores -Sum).Sum"
        return _run(["powershell", "-NoProfile", "-Command", command])
    if sys.platform == "darwin":
        return _run(["sysctl", "-n", "hw.physicalcpu"])
    cores = {
        (fields.get("physical id"), fields["core id"])
        for block in _read("/proc/cpuinfo").split("\n\n")
        if "core id" in (fields := _cpuinfo_fields(block))
    }
    return str(len(cores)) if cores else UNKNOWN


def _cpuinfo_fields(block: str) -> dict[str, str]:
    pairs = (line.partition(":") for line in block.splitlines())
    return {key.strip(): value.strip() for key, _, value in pairs}


def total_memory() -> str:
    if sys.platform == "win32":
        return _format_gib(_windows_total_memory())
    if sys.platform == "darwin":
        output = _run(["sysctl", "-n", "hw.memsize"])
        return _format_gib(int(output)) if output.isdigit() else UNKNOWN
    match = re.search(r"^MemTotal:\s*(\d+) kB$", _read("/proc/meminfo"), re.MULTILINE)
    return _format_gib(int(match.group(1)) * 1024) if match else UNKNOWN


def _windows_total_memory() -> int:
    class MemoryStatusEx(ctypes.Structure):
        _fields_ = (
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        )

    status = MemoryStatusEx()
    status.dwLength = ctypes.sizeof(status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.ullTotalPhys


def _format_gib(size_bytes: int) -> str:
    return f"{size_bytes / GIB:.1f} GiB"


def _read(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def _run(command: list[str]) -> str:
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return UNKNOWN
    return completed.stdout.strip() or UNKNOWN

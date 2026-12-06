"""System helpers: PATH refresh, tool lookup, hardware info.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def refresh_path() -> None:
    """Add tool folders installed after this process started to PATH.

    On Windows, a shell opened before setup does not see the PATH changes
    made by installers, so we read the saved Machine and User PATH again.
    """
    extra: list[str] = []
    if sys.platform == "win32":
        import winreg

        for root, key in (
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
            (winreg.HKEY_CURRENT_USER, r"Environment"),
        ):
            try:
                with winreg.OpenKey(root, key) as handle:
                    value, _ = winreg.QueryValueEx(handle, "Path")
                    extra += os.path.expandvars(value).split(";")
            except OSError:
                pass
        local = os.environ.get("LOCALAPPDATA", "")
        extra += [
            os.path.join(local, "Microsoft", "WinGet", "Links"),
            os.path.join(local, "Programs", "MiKTeX", "miktex", "bin", "x64"),
            os.path.join(os.environ.get("ProgramFiles", ""), "MiKTeX", "miktex", "bin", "x64"),
        ]
    elif sys.platform == "darwin":
        extra += ["/opt/homebrew/bin", "/usr/local/bin", "/Library/TeX/texbin"]
    extra.append(str(Path.home() / ".local" / "bin"))

    current = os.environ.get("PATH", "").split(os.pathsep)
    for folder in extra:
        if folder and folder not in current and os.path.isdir(folder):
            current.append(folder)
    os.environ["PATH"] = os.pathsep.join(p for p in current if p)


def long_path(path: Path) -> Path:
    """Expand Windows short (8.3) names such as C:\\Users\\ABCDEF~1.XYZ.

    LaTeX (MiKTeX) fails on short names, so every path handed to a render
    tool goes through this.
    """
    return Path(os.path.realpath(path))


def which(name: str) -> str | None:
    return shutil.which(name)


def find_blender() -> str | None:
    exe = which("blender")
    if exe:
        return exe
    candidates: list[Path] = []
    if sys.platform == "win32":
        root = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation"
        if root.is_dir():
            candidates += sorted(root.glob("*/blender.exe"), reverse=True)
    elif sys.platform == "darwin":
        candidates.append(Path("/Applications/Blender.app/Contents/MacOS/Blender"))
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def first_line(cmd: list[str], timeout: int = 30) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        text = (out.stdout or out.stderr).strip()
        return text.splitlines()[0] if text else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def ram_gb() -> int:
    try:
        if sys.platform == "win32":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return round(status.ullTotalPhys / 1024**3)
        if sys.platform == "darwin":
            return round(int(first_line(["sysctl", "-n", "hw.memsize"]) or 0) / 1024**3)
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3)
    except Exception:
        return 0


def _lines(cmd: list[str]) -> list[str]:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        return [l.strip() for l in out.stdout.splitlines() if l.strip()]
    except (OSError, subprocess.SubprocessError):
        return []


def cpu_name() -> str:
    if sys.platform == "win32":
        names = _lines(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"])
        if names:
            return names[0]
    elif sys.platform == "darwin":
        name = first_line(["sysctl", "-n", "machdep.cpu.brand_string"])
        if name:
            return name
    else:
        try:
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine()


def gpu_names() -> list[str]:
    if sys.platform == "win32":
        return _lines(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController).Name"])
    if sys.platform == "darwin":
        return [l.split(":", 1)[1].strip() for l in _lines(["system_profiler", "SPDisplaysDataType"]) if l.startswith("Chipset Model")]
    return [l.split(": ", 1)[-1] for l in _lines(["lspci"]) if "VGA" in l or "3D controller" in l]


def blender_renderer_for(gpus: list[str], ram: int) -> str:
    """Cycles only on a capable dedicated GPU; Eevee otherwise."""
    joined = " ".join(gpus).lower()
    if any(k in joined for k in ("nvidia", "geforce", "rtx", "radeon rx", "arc a")):
        return "cycles"
    if "apple m" in joined and ram >= 16:
        return "cycles"
    return "eevee"

"""`tuhin browse`: open the system's own folder or file picker and return
the chosen path.

| System  | Picker                                        |
|---------|-----------------------------------------------|
| Windows | standard dialog, brought to the front         |
| macOS   | the system "choose folder / file" dialog      |
| Ubuntu  | zenity (or kdialog on KDE)                    |

No desktop (e.g. over SSH) or no picker: status "unavailable", and the
caller asks the user to paste a path instead.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass

TIME_LIMIT_S = 300
AUDIO_PATTERNS = ("*.wav", "*.mp3", "*.m4a", "*.flac")


@dataclass
class BrowseResult:
    status: str  # ok, cancelled, unavailable, timeout
    path: str | None = None
    detail: str = ""

    def to_json(self) -> dict:
        return asdict(self)


def _ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _windows_script(kind: str, prompt: str) -> str:
    # A hidden, top-most owner form makes the dialog open in front of every
    # other window (a dialog without an owner can open behind the terminal).
    if kind == "folder":
        dialog = (
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
            f"$d.Description = {_ps_quote(prompt)};"
            "$d.ShowNewFolderButton = $false;"
            "$r = $d.ShowDialog($owner);"
            "if ($r -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }"
        )
    else:
        patterns = ";".join(AUDIO_PATTERNS)
        dialog = (
            "$d = New-Object System.Windows.Forms.OpenFileDialog;"
            f"$d.Title = {_ps_quote(prompt)};"
            f"$d.Filter = 'Audio ({patterns})|{patterns}|All files (*.*)|*.*';"
            "$r = $d.ShowDialog($owner);"
            "if ($r -eq 'OK') { [Console]::Out.Write($d.FileName) }"
        )
    return (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;"
        "Add-Type -AssemblyName System.Windows.Forms;"
        "[System.Windows.Forms.Application]::EnableVisualStyles();"
        "$owner = New-Object System.Windows.Forms.Form;"
        "$owner.TopMost = $true; $owner.ShowInTaskbar = $false;"
        "$owner.StartPosition = 'CenterScreen'; $owner.Size = New-Object System.Drawing.Size(1,1);"
        "$owner.Opacity = 0; $owner.Show(); $owner.Activate();"
        + dialog +
        ";$owner.Close()"
    )


def _command(kind: str, prompt: str) -> list[str] | None:
    if sys.platform == "win32":
        exe = shutil.which("powershell") or shutil.which("pwsh")
        if not exe:
            return None
        return [exe, "-NoProfile", "-NonInteractive", "-STA", "-Command", _windows_script(kind, prompt)]
    if sys.platform == "darwin":
        prompt_as = prompt.replace("\\", "\\\\").replace('"', '\\"')
        what = "choose folder" if kind == "folder" else "choose file"
        return ["osascript", "-e", f'POSIX path of ({what} with prompt "{prompt_as}")']
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", f"--title={prompt}"]
        if kind == "folder":
            cmd.append("--directory")
        else:
            cmd.append("--file-filter=Audio | " + " ".join(AUDIO_PATTERNS))
        return cmd
    if shutil.which("kdialog"):
        if kind == "folder":
            return ["kdialog", "--title", prompt, "--getexistingdirectory", os.path.expanduser("~")]
        return ["kdialog", "--title", prompt, "--getopenfilename", os.path.expanduser("~"), " ".join(AUDIO_PATTERNS)]
    return None


def browse(kind: str = "folder", prompt: str | None = None, timeout: int = TIME_LIMIT_S) -> BrowseResult:
    """Show the picker and wait (up to `timeout` seconds) for the user's choice."""
    prompt = prompt or ("Choose the voiceover folder" if kind == "folder" else "Choose the voiceover file")
    cmd = _command(kind, prompt)
    if not cmd:
        return BrowseResult("unavailable", detail="No folder picker on this system. Paste the path instead.")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return BrowseResult("timeout", detail=f"No choice within {timeout // 60} minutes.")
    except OSError as exc:
        return BrowseResult("unavailable", detail=str(exc))
    path = out.stdout.decode("utf-8", "replace").strip()
    if sys.platform == "darwin" and path.endswith("/") and len(path) > 1:
        path = path[:-1]
    if out.returncode == 0 and path:
        return BrowseResult("ok", path)
    err = out.stderr.decode("utf-8", "replace").strip()
    if out.returncode == 0 or out.returncode == 1 or "-128" in err:  # user pressed Cancel
        return BrowseResult("cancelled")
    return BrowseResult("unavailable", detail=err.splitlines()[-1] if err else f"picker exited with {out.returncode}")

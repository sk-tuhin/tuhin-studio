"""`tuhin form`: one window to start a video: the voiceover folder (typed,
pasted or chosen with Browse…) and the video title.

The title is filled in from the folder name when a folder is chosen (the
user can change it). A folder that already has a video shows that video's
title and says it will be updated. Create is enabled only when the folder
holds audio and the title is not empty.

The window is the same on Windows, macOS and Ubuntu; Browse… opens the
system's folder picker. With no desktop (e.g. over SSH) the result is
"unavailable" and the caller asks in chat instead.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from . import acts, video

TIME_LIMIT_S = 600
WINDOW_TITLE = "New video – Tuhin Studio"


@dataclass
class FolderInfo:
    ok: bool  # the folder exists and holds audio
    message: str  # one plain line shown under the fields
    audio_files: int = 0
    suggested_title: str | None = None
    existing_video: str | None = None
    existing_title: str | None = None


@dataclass
class FormResult:
    status: str  # ok, cancelled, unavailable, timeout
    folder: str | None = None
    title: str | None = None
    existing_video: str | None = None
    detail: str = ""

    def to_json(self) -> dict:
        return asdict(self)


def inspect_folder(raw: str, workspace: Path | None) -> FolderInfo:
    """What the window says about a folder path as the user enters it."""
    raw = raw.strip().strip('"').strip("'").strip()
    if not raw:
        return FolderInfo(False, "Choose the folder with the voiceover.")
    folder = Path(raw).expanduser()
    if not folder.is_dir():
        return FolderInfo(False, "This folder does not exist.")
    try:
        audio, _ignored = acts._list_folder(folder)
    except OSError as exc:
        return FolderInfo(False, f"This folder cannot be read ({exc.strerror or exc}).")
    if not audio:
        return FolderInfo(False, "No audio files here (" + ", ".join(acts.AUDIO_EXTENSIONS) + ").")
    count = f"{len(audio)} audio file{'s' if len(audio) != 1 else ''}"
    existing = video.find_video(workspace, folder) if workspace else None
    if existing:
        try:
            title = video._load(existing).get("title") or existing.name
        except Exception:  # noqa: BLE001 - a broken video.yaml just shows the folder name
            title = existing.name
        return FolderInfo(True, f"{count}. This voiceover already has a video; it will be updated.",
                          len(audio), title, str(existing), title)
    return FolderInfo(True, count + ".", len(audio), video.suggest_title(folder))


def _has_display() -> bool:
    if sys.platform in ("win32", "darwin"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def show_form(workspace: Path | None, folder: str = "", title: str = "",
              timeout: int = TIME_LIMIT_S) -> FormResult:
    """Show the window and wait for Create, Cancel or the time limit."""
    if not _has_display():
        return FormResult("unavailable", detail="No desktop to show a window on.")
    try:
        import tkinter as tk
        from tkinter import filedialog, ttk
    except ImportError as exc:
        return FormResult("unavailable", detail=f"Windows cannot be shown here ({exc}).")

    if sys.platform == "win32":
        try:  # sharp text on high-resolution screens
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001 - older Windows: slightly blurry, still works
            pass

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        return FormResult("unavailable", detail=f"Windows cannot be shown here ({exc}).")

    result = FormResult("cancelled")
    state = {"auto_title": "", "info": inspect_folder(folder, workspace)}

    root.title(WINDOW_TITLE)
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=16)
    frame.grid(sticky="nsew")

    folder_var = tk.StringVar(value=folder)
    title_var = tk.StringVar(value=title)
    info_var = tk.StringVar()

    ttk.Label(frame, text="Voiceover folder").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=4)
    folder_entry = ttk.Entry(frame, textvariable=folder_var, width=56)
    folder_entry.grid(row=0, column=1, sticky="ew", pady=4)
    browse_btn = ttk.Button(frame, text="Browse…")
    browse_btn.grid(row=0, column=2, padx=(8, 0), pady=4)

    ttk.Label(frame, text="Video title").grid(row=1, column=0, sticky="w", padx=(0, 10), pady=4)
    title_entry = ttk.Entry(frame, textvariable=title_var, width=56)
    title_entry.grid(row=1, column=1, columnspan=2, sticky="ew", pady=4)

    ttk.Label(frame, textvariable=info_var, foreground="#555555").grid(
        row=2, column=1, columnspan=2, sticky="w", pady=(2, 10))

    buttons = ttk.Frame(frame)
    buttons.grid(row=3, column=0, columnspan=3, sticky="e")
    cancel_btn = ttk.Button(buttons, text="Cancel")
    cancel_btn.grid(row=0, column=0, padx=(0, 8))
    create_btn = ttk.Button(buttons, text="Create")
    create_btn.grid(row=0, column=1)

    def refresh(*_args) -> None:
        info = inspect_folder(folder_var.get(), workspace)
        state["info"] = info
        if info.existing_title:
            title_var.set(info.existing_title)
            title_entry.state(["disabled"])
            state["auto_title"] = info.existing_title
        else:
            if title_entry.instate(["disabled"]):
                title_entry.state(["!disabled"])
                title_var.set("")
                state["auto_title"] = ""
            # Fill in the suggestion unless the user typed their own title.
            if title_var.get().strip() in ("", state["auto_title"]):
                state["auto_title"] = info.suggested_title or ""
                title_var.set(state["auto_title"])
        info_var.set(info.message)
        update_create()

    def update_create(*_args) -> None:
        ready = state["info"].ok and bool(title_var.get().strip())
        create_btn.state(["!disabled"] if ready else ["disabled"])

    def browse() -> None:
        start = folder_var.get().strip().strip('"')
        chosen = filedialog.askdirectory(parent=root, title="Choose the voiceover folder", mustexist=True,
                                         initialdir=start if start and Path(start).is_dir() else None)
        if chosen:
            folder_var.set(os.path.normpath(chosen))

    def create(*_args) -> None:
        if "disabled" in create_btn.state():
            return
        info = state["info"]
        result.status = "ok"
        result.folder = os.path.normpath(folder_var.get().strip().strip('"').strip("'"))
        result.title = title_var.get().strip()
        result.existing_video = info.existing_video
        root.destroy()

    def cancel(*_args) -> None:
        root.destroy()

    def time_up() -> None:
        result.status = "timeout"
        result.detail = f"No answer within {timeout // 60} minutes."
        root.destroy()

    folder_var.trace_add("write", refresh)
    title_var.trace_add("write", update_create)
    browse_btn.configure(command=browse)
    create_btn.configure(command=create)
    cancel_btn.configure(command=cancel)
    root.protocol("WM_DELETE_WINDOW", cancel)
    root.bind("<Return>", create)
    root.bind("<Escape>", cancel)
    refresh()

    # Open in the middle of the screen, in front of every other window.
    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    root.attributes("-topmost", True)
    root.lift()
    root.focus_force()
    (title_entry if folder and state["info"].ok else browse_btn).focus_set()
    root.after(1500, lambda: root.attributes("-topmost", False))  # then behave like a normal window
    root.after(timeout * 1000, time_up)
    root.mainloop()
    return result

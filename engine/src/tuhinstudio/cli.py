"""The `tuhin` command.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

# pydub 0.25.1 (the latest release) triggers harmless SyntaxWarnings on
# Python 3.12; hide them so users only see messages that matter.
warnings.filterwarnings("ignore", category=SyntaxWarning)

from . import __version__
from .config import ensure_config_dir, load_config, update_config


def _cmd_init(args: argparse.Namespace) -> int:
    from .workspace import init_workspace

    try:
        result = init_workspace(Path(args.path), name=args.name)
    except OSError as exc:
        print(f"Could not create the workspace: {exc}", file=sys.stderr)
        return 1

    ensure_config_dir()
    current = load_config().get("workspace")
    made_default = False
    if not current or args.make_default or Path(current) == result.path:
        update_config({"workspace": str(result.path)})
        made_default = True

    if args.json:
        print(json.dumps({
            "path": str(result.path),
            "existing": result.existing,
            "created": result.created,
            "warning": result.warning,
            "default_workspace": made_default,
        }))
        return 0

    if result.existing:
        print(f"Existing workspace found at {result.path}; nothing was overwritten.")
    else:
        print(f"Workspace created at {result.path}")
    if result.created:
        print("Added: " + ", ".join(result.created))
    if result.warning:
        print(f"Warning: {result.warning}")
    if not made_default:
        print(f"Your default workspace is still {current}. Use --make-default to switch.")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    from .doctor import format_report, run_doctor

    report = run_doctor(quick=args.quick, skip_whisper=args.skip_whisper, final=args.final, whisper=args.whisper)
    print(json.dumps(report) if args.json else format_report(report))
    return 0 if report["ok"] else 1


def _print_problems(problems: list[dict]) -> None:
    for p in problems:
        print(("Needs a decision: " if p["blocking"] else "Note: ") + p["message"])
        for f in p["files"]:
            print(f"    {f}")


def _cmd_new(args: argparse.Namespace) -> int:
    """Exit codes: 0 done, 2 the user must decide something (order, title), 1 error."""
    from . import acts, video
    from .audio import AudioError, fmt_time

    source = Path(args.voiceover).expanduser()
    if args.check:
        scan = acts.scan(source, args.order)
        data = scan.to_json()
        data["suggested_title"] = video.suggest_title(source) if source.exists() else None
        try:
            ws = video.find_workspace(args.workspace)
            found = video.find_video(ws, source)
            data["existing_video"] = str(found) if found else None
        except video.VideoError:
            data["existing_video"] = None
        if args.json:
            print(json.dumps(data))
        else:
            if scan.acts:
                print(f"Act order ({scan.rule}):")
                for i, a in enumerate(scan.acts, 1):
                    print(f"  {i}. {a.id:<12} {a.source.name}")
            _print_problems(data["problems"])
            if scan.ignored:
                print("Ignored (not audio): " + ", ".join(scan.ignored))
            if data["existing_video"]:
                print(f"A video from this voiceover already exists: {data['existing_video']}")
        return 0 if scan.ok else 2

    try:
        ws = video.find_workspace(args.workspace)
        result = video.create_video(args.title, source, ws, args.order)
    except (video.VideoError, AudioError, OSError) as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}))
        else:
            print(str(exc), file=sys.stderr)
        return 1

    data = result.to_json()
    if result.scan.ok:
        from .align import estimate_minutes
        try:
            data["align_minutes"] = estimate_minutes(result.folder)
        except (OSError, ValueError):
            data["align_minutes"] = None
    if not result.scan.ok:
        if args.json:
            print(json.dumps(data))
        else:
            _print_problems(data["problems"])
            print("Nothing was created. Give the order with --order file1 file2 …")
        return 2
    if args.title and result.existing and args.title.strip() != result.title:
        result.notes.append(f"This voiceover already has a video titled \"{result.title}\"; the title was kept.")
        data["notes"] = result.notes
    if args.json:
        print(json.dumps(data))
        return 0

    verb = "Updated" if result.existing else "Created"
    print(f"{verb}: {result.folder}")
    print(f"{result.title}: {len(result.acts)} act{'s' if len(result.acts) != 1 else ''}, "
          f"{fmt_time(data['total_duration'])} total")
    for a in result.acts:
        notes = a["quality"]["notes"]
        mark = "new audio" if (result.existing and a["id"] in result.changed) else ""
        state = "; ".join(notes) if notes else "ok"
        print(f"  {a['id']:<12} {fmt_time(a['duration']):>6}  {state}" + (f"  ({mark})" if mark else ""))
    for n in result.notes:
        print(n)
    _print_problems([p for p in data["problems"] if not p["blocking"]])
    if data.get("align_minutes"):
        print(f"Making the script (`tuhin align`) takes about {data['align_minutes']:.0f} minutes on this computer.")
    return 0


def _cmd_align(args: argparse.Namespace) -> int:
    from . import align, video
    from .audio import AudioError, fmt_time

    try:
        ws = None
        try:
            ws = video.find_workspace(args.workspace)
        except video.VideoError:
            if not args.video:
                raise
        folder = video.resolve_video(args.video, ws)
        if ws is None and (folder.parent.parent / "sk.project.yaml").is_file():
            ws = folder.parent.parent
        result = align.align_video(folder, ws, args.model, args.force, align.stderr_progress)
    except (video.VideoError, align.AlignError, AudioError, OSError) as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}))
        else:
            print(str(exc), file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result.to_json()))
        return 0
    total = sum(a.duration for a in result.acts)
    print(f"{result.title}: {len(result.acts)} acts, {fmt_time(total)} total "
          f"(language: {result.language}, model: {result.model})")
    for a in result.acts:
        how = f"transcribed in {a.seconds:.0f} s" if a.whisper_ran else "saved transcript re-used"
        extra = []
        if a.low_confidence:
            extra.append(f"{len(a.low_confidence)} unsure word{'s' if len(a.low_confidence) != 1 else ''}")
        if a.repairs:
            extra.append(f"{len(a.repairs)} unclear spot{'s' if len(a.repairs) != 1 else ''} re-checked and fixed")
        if a.corrections:
            extra.append(f"{len(a.corrections)} corrected")
        if a.corrections_stale:
            extra.append("corrections NOT applied: made for older audio")
        if a.corrections_unmatched:
            extra.append(f"{len(a.corrections_unmatched)} correction(s) NOT applied: words not found")
        print(f"  {a.id:<12} {fmt_time(a.duration):>6}  {a.words} words, {a.sentences} sentences, "
              f"{a.pauses} pauses; {how}" + (f"; {', '.join(extra)}" if extra else ""))
    if result.vocabulary_added:
        print("Added to the workspace word list: " + ", ".join(result.vocabulary_added))
    print(f"Script: {result.video / 'script.md'}")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    from . import status, video

    try:
        ws = None
        try:
            ws = video.find_workspace(args.workspace)
        except video.VideoError:
            if not args.video:
                raise
        if not args.video and ws is not None and len(video.list_videos(ws)) > 1:
            # Several videos: one line each.
            items = [status.video_status(v) for v in video.list_videos(ws)]
            if args.json:
                print(json.dumps({"videos": [s.to_json() for s in items]}))
            else:
                for s in items:
                    print(f"{s.video.name:<40} next: {s.next_step}. {s.next_why}")
            return 0
        folder = video.resolve_video(args.video, ws)
        result = status.video_status(folder)
    except (video.VideoError, OSError) as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}))
        else:
            print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result.to_json()) if args.json else status.format_status(result))
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    from . import align, video

    try:
        ws = None
        try:
            ws = video.find_workspace(args.workspace)
        except video.VideoError:
            if not args.video:
                raise
        folder = video.resolve_video(args.video, ws)
        sheet = align.review_sheet(folder, args.act)
    except (video.VideoError, align.AlignError, OSError, ValueError) as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}))
        else:
            print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(sheet) if args.json else align.format_review_sheet(sheet))
    return 0


def _cmd_form(args: argparse.Namespace) -> int:
    from . import video
    from .form import show_form

    try:
        ws = video.find_workspace(args.workspace)
    except video.VideoError:
        ws = None
    result = show_form(ws, args.folder or "", args.title or "")
    if args.json:
        print(json.dumps(result.to_json()))
    elif result.status == "ok":
        print(f"{result.title}\n{result.folder}")
    else:
        print(result.detail or result.status, file=sys.stderr)
    return 0 if result.status == "ok" else 1


def fmt_clock(seconds: float) -> str:
    m, sec = divmod(int(seconds), 60)
    return f"{m}:{sec:02d}"


def _cmd_library(args: argparse.Namespace) -> int:
    from . import library, video
    from .config import config_dir

    if args.action == "use":
        if not args.path:
            print("Give the library folder: tuhin library use <folder>", file=sys.stderr)
            return 1
        try:
            path = library.use_library(args.path)
        except library.LibraryError as exc:
            print(json.dumps({"error": str(exc)}) if args.json else str(exc), file=None if args.json else sys.stderr)
            return 1
        print(json.dumps({"library": str(path)}) if args.json else f"Library: {path}")
        return 0

    try:
        ws = video.find_workspace(args.workspace)
    except video.VideoError:
        ws = None
    root = library.library_root()
    type_ = args.type

    if args.action == "list":
        items = library.load(type_, ws, root)
        if args.json:
            print(json.dumps({"library": str(root) if root else None, "workspace": str(ws) if ws else None,
                              "resources": [r.to_json() for r in items]}))
            return 0
        if not items:
            print("No resources found." + ("" if root else " The plugin's library was not found; run /sk-setup."))
            return 0
        for r in items:
            extra = ""
            if r.type == "sfx":
                n = len(r.files())
                extra = f"  ({r.data.get('category')}; {n} take{'s' if n != 1 else ''}{'; loop' if r.data.get('loop') else ''})"
            if r.type == "transition":
                dflt = r.data.get("defaults") or {}
                extra = f"  ({r.data.get('family')}; {dflt.get('duration', 0):g} s; sound {(r.data.get('sound') or {}).get('id', 'none')})"
            if r.type == "font":
                weights = sorted({f.get("weight") for f in r.data.get("files") or [] if isinstance(f, dict)})
                extra = f"  ({r.data.get('category')}; weights {', '.join(str(w) for w in weights)})"
            print(f"{r.type:<10} {r.id:<22} {r.name}{extra}  [{r.source}]")
            print(f"           {r.description}")
        return 0

    if args.action == "check":
        items, problems = library.check(ws, root)
        errors = [p for p in problems if p.error]
        if args.json:
            print(json.dumps({"library": str(root) if root else None, "resources": len(items),
                              "ok": not errors, "problems": [p.to_json() for p in problems]}))
        else:
            counts = {}
            for r in items:
                counts[r.type] = counts.get(r.type, 0) + 1
            print(f"Library: {root or 'not found'}")
            print("Resources: " + (", ".join(f"{n} {t}" for t, n in counts.items()) or "none"))
            for p in problems:
                print(("Problem: " if p.error else "Note: ") + f"{p.where}: {p.message}")
            print("All resources are complete." if not errors else f"{len(errors)} problem(s) to fix.")
        return 0 if not errors else 1

    # preview
    if type_ == "sfx":
        from . import sfxlib
        from .doctor import _speak

        sounds = library.load("sfx", ws, root)
        if args.category:
            sounds = [r for r in sounds if r.data.get("category") == args.category]
        if not sounds:
            print("No sound effects found.", file=sys.stderr)
            return 1
        folder = Path(args.out) if args.out else config_dir() / "previews" / "sfx"
        made = []
        for cat in sfxlib.CATEGORIES:
            group = [r for r in sounds if r.data.get("category") == cat]
            if not group:
                continue
            path, cues = sfxlib.reel(group, folder / f"{cat}.mp3", speak=None if args.no_voice else _speak)
            sheet = folder / f"{cat}.md"
            sheet.write_text(f"# {cat} ({len(group)} sounds)\n\n| Time | Sound | Take | File |\n|---|---|---|---|\n"
                             + "".join(f"| {fmt_clock(c['time'])} | {c['name']} (`{c['id']}`) | {c['take']} | {c['file']} |\n"
                                       for c in cues), encoding="utf-8")
            made.append({"category": cat, "reel": str(path), "cue_sheet": str(sheet), "sounds": len(group)})
        if args.json:
            print(json.dumps({"reels": made}))
        else:
            for m in made:
                print(f"{m['category']:<11} {m['sounds']:>3} sounds  {m['reel']}")
        return 0
    if type_ == "transition":
        from . import transitions

        items = library.load("transition", ws, root)
        if not items:
            print("No transitions found.", file=sys.stderr)
            return 1
        folder = Path(args.out) if args.out else config_dir() / "previews" / "transitions"
        try:
            path, cues = transitions.preview(items, folder / "transitions.mp4", ws, root)
        except transitions.TransitionError as exc:
            print(json.dumps({"error": str(exc)}) if args.json else str(exc), file=None if args.json else sys.stderr)
            return 1
        sheet = folder / "transitions.md"
        sheet.write_text("# Transitions\n\n| Time | Transition | Family | Length | Sound |\n|---|---|---|---|---|\n"
                         + "".join(f"| {fmt_clock(c['time'])} | {c['name']} (`{c['id']}`) | {c['family']} | "
                                   f"{c['duration']:g} s | {c['sound'] or '-'} |\n" for c in cues), encoding="utf-8")
        print(json.dumps({"preview": str(path), "cue_sheet": str(sheet), "transitions": len(items)}) if args.json
              else f"Transition preview: {path}\nCue sheet: {sheet}")
        return 0
    if type_ not in (None, "font"):
        print("Previews exist for fonts, sound effects and transitions so far.", file=sys.stderr)
        return 1
    fonts = library.load("font", ws, root)
    if not fonts:
        print("No fonts found.", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else config_dir() / "previews" / "fonts.png"
    library.font_preview(fonts, out)
    print(json.dumps({"preview": str(out), "fonts": len(fonts)}) if args.json else f"Font sample sheet: {out}")
    return 0


def _cmd_browse(args: argparse.Namespace) -> int:
    from .browse import browse

    result = browse("file" if args.file else "folder", args.prompt)
    if args.json:
        print(json.dumps(result.to_json()))
    elif result.status == "ok":
        print(result.path)
    else:
        print(result.detail or result.status, file=sys.stderr)
    return 0 if result.status == "ok" else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tuhin",
        description="Tuhin Studio engine by SK Tuhin Islam: make explainer videos with Python animation.",
    )
    parser.add_argument("--version", action="version", version=f"tuhin-studio {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p_init = sub.add_parser("init", help="create a workspace (never overwrites existing files)")
    p_init.add_argument("path", help="workspace folder; quote it if it contains spaces")
    p_init.add_argument("--name", help="workspace name (default: folder name)")
    p_init.add_argument("--make-default", action="store_true", help="make this the default workspace")
    p_init.add_argument("--json", action="store_true", help="print a JSON result")
    p_init.set_defaults(func=_cmd_init)

    p_doc = sub.add_parser("doctor", help="check the setup, render a test and set quality defaults")
    p_doc.add_argument("--quick", action="store_true", help="skip the 4K speed test")
    p_doc.add_argument("--skip-whisper", action="store_true", help="skip the speech recognition test")
    p_doc.add_argument("--whisper", choices=["large-v3-turbo", "small"],
                       help="save your own choice of speech model (kept on later runs)")
    p_doc.add_argument(
        "--final", type=str.lower, choices=["1080p", "1440p", "4k"],
        help="save your choice of final video quality (kept on later runs)",
    )
    p_doc.add_argument("--json", action="store_true", help="print a JSON report")
    p_doc.set_defaults(func=_cmd_doctor)


    p_new = sub.add_parser("new", help="create a video from voiceover files (one file per act)")
    p_new.add_argument("title", nargs="?", help="video title; quote it if it contains spaces")
    p_new.add_argument("--voiceover", required=True, help="folder with one audio file per act, or a single file")
    p_new.add_argument("--order", nargs="+", metavar="FILE",
                       help="file names in the order to use (overrides the numbers; may leave files out)")
    p_new.add_argument("--workspace", help="workspace folder (default: the one from setup)")
    p_new.add_argument("--check", action="store_true",
                       help="only show the act order and any problems; create nothing")
    p_new.add_argument("--json", action="store_true", help="print a JSON result")
    p_new.set_defaults(func=_cmd_new)

    p_align = sub.add_parser("align", help="make the script and word timing from a video's voiceover")
    p_align.add_argument("video", nargs="?", help="video folder, its name or number (default: the only video)")
    p_align.add_argument("--model", help="Whisper model (default: from settings)")
    p_align.add_argument("--force", action="store_true", help="transcribe again even if a saved result exists")
    p_align.add_argument("--workspace", help="workspace folder (default: the one from setup)")
    p_align.add_argument("--json", action="store_true", help="print a JSON result (progress goes to stderr)")
    p_align.set_defaults(func=_cmd_align)

    p_status = sub.add_parser("status", help="what is done for a video, what is missing, and what comes next")
    p_status.add_argument("video", nargs="?", help="video folder, its name or number (default: all videos)")
    p_status.add_argument("--workspace", help="workspace folder (default: the one from setup)")
    p_status.add_argument("--json", action="store_true", help="print a JSON result")
    p_status.set_defaults(func=_cmd_status)

    p_review = sub.add_parser("review", help="the transcript with word numbers, for fixing misheard words")
    p_review.add_argument("video", nargs="?", help="video folder, its name or number (default: the only video)")
    p_review.add_argument("--act", help="only this act")
    p_review.add_argument("--workspace", help="workspace folder (default: the one from setup)")
    p_review.add_argument("--json", action="store_true", help="print a JSON result")
    p_review.set_defaults(func=_cmd_review)

    p_form = sub.add_parser("form", help="one window to choose the voiceover folder and type the video title")
    p_form.add_argument("--folder", help="folder to show at the start")
    p_form.add_argument("--title", help="title to show at the start")
    p_form.add_argument("--workspace", help="workspace folder (default: the one from setup)")
    p_form.add_argument("--json", action="store_true", help="print a JSON result")
    p_form.set_defaults(func=_cmd_form)

    p_lib = sub.add_parser("library", help="fonts, sound effects, transitions, music and icons that videos can use")
    p_lib.add_argument("action", choices=["list", "check", "preview", "use"],
                       help="list: show resources; check: prove every resource is complete; "
                            "preview: a sample sheet image; use: remember where the plugin's library is")
    p_lib.add_argument("path", nargs="?", help="for `use`: the plugin's library folder")
    p_lib.add_argument("--type", choices=["font", "music", "sfx", "icon", "transition"], help="only this type")
    p_lib.add_argument("--out", help="for `preview`: where to save the image (fonts) or the reels (sounds)")
    p_lib.add_argument("--category", help="for `preview --type sfx`: only this category")
    p_lib.add_argument("--no-voice", action="store_true", help="for `preview --type sfx`: do not announce each sound")
    p_lib.add_argument("--workspace", help="workspace folder (default: the one from setup)")
    p_lib.add_argument("--json", action="store_true", help="print JSON (used by the visual planner)")
    p_lib.set_defaults(func=_cmd_library)

    p_browse = sub.add_parser("browse", help="open the system's folder or file picker and print the choice")
    kind = p_browse.add_mutually_exclusive_group()
    kind.add_argument("--folder", action="store_true", help="choose a folder (default)")
    kind.add_argument("--file", action="store_true", help="choose an audio file")
    p_browse.add_argument("--prompt", help="text shown in the picker")
    p_browse.add_argument("--json", action="store_true", help="print a JSON result")
    p_browse.set_defaults(func=_cmd_browse)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

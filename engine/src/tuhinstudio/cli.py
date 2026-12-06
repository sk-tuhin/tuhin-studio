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

    report = run_doctor(quick=args.quick, skip_whisper=args.skip_whisper, final=args.final)
    print(json.dumps(report) if args.json else format_report(report))
    return 0 if report["ok"] else 1


def _cmd_fonts(args: argparse.Namespace) -> int:
    from .fontlib import load_catalog

    fonts = load_catalog()
    if args.json:
        print(json.dumps({"fonts": fonts}))
        return 0
    for f in fonts:
        print(f"{f['family']}  ({f['style']}, {f['source_kind']})")
        print(f"    mood: {', '.join(f['mood'])}")
        print(f"    best for: {', '.join(f['best_for'])}")
        if f.get("avoid_for"):
            print(f"    avoid for: {', '.join(f['avoid_for'])}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tuhin",
        description="Tuhin Studio engine by SK Tuhin Islam: make explainer videos with Python animation.",
    )
    parser.add_argument("--version", action="version", version=f"tuhin-studio {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p_init = sub.add_parser("init", help="create a channel workspace (never overwrites existing files)")
    p_init.add_argument("path", help="workspace folder; quote it if it contains spaces")
    p_init.add_argument("--name", help="channel name (default: folder name)")
    p_init.add_argument("--make-default", action="store_true", help="make this the default workspace")
    p_init.add_argument("--json", action="store_true", help="print a JSON result")
    p_init.set_defaults(func=_cmd_init)

    p_doc = sub.add_parser("doctor", help="check the setup, render a test and set quality defaults")
    p_doc.add_argument("--quick", action="store_true", help="skip the 4K speed test")
    p_doc.add_argument("--skip-whisper", action="store_true", help="skip loading the Whisper model")
    p_doc.add_argument(
        "--final", type=str.lower, choices=["1080p", "1440p", "4k"],
        help="save your choice of final video quality (kept on later runs)",
    )
    p_doc.add_argument("--json", action="store_true", help="print a JSON report")
    p_doc.set_defaults(func=_cmd_doctor)

    p_fonts = sub.add_parser("fonts", help="list the fonts videos can use, with their descriptions")
    p_fonts.add_argument("action", choices=["list"], help="list: show every available font")
    p_fonts.add_argument("--json", action="store_true", help="print JSON (used by the visual planner)")
    p_fonts.set_defaults(func=_cmd_fonts)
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

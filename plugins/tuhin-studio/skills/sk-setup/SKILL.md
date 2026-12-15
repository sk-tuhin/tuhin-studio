---
name: sk-setup
description: Install, verify, update or repair everything Tuhin Studio needs on this computer (Windows, macOS or Ubuntu), then create the user's workspace and set quality defaults from a test render. Run when the user types /sk-setup, or tell the user to run it when another sk- skill finds the engine or a tool missing.
argument-hint: "[check | update]"
disable-model-invocation: true
---

# sk-setup

Part of **Tuhin Studio** by SK Tuhin Islam.

Sets up the user's computer so Tuhin Studio can make videos. Installing
software changes the user's system, so this skill runs only when the user
invokes it and installs nothing without their approval.

## Modes

Read `$ARGUMENTS`:

| Argument | Do |
|---|---|
| *(empty)* | Full setup: Steps 1–8 |
| `check` | Steps 1–3 only. Report, install nothing |
| `update` | Steps 1–3, install anything missing (with approval), upgrade the engine (Step 5 update command), then Step 6 |

## Rules (apply to every step)

1. **Never install, upgrade or change system settings without the user's
   explicit yes** to the list shown in Step 3.
2. **Admin rights are asked for by the operating system, never in chat.**
   Before installing, tell the user which prompts will appear:
   - Windows: the "Allow changes?" (UAC) prompt; they click Yes.
   - macOS: the macOS password dialog (titled "Tuhin Studio").
   - Ubuntu: a desktop password dialog (titled "Tuhin Studio").
   The scripts open these dialogs themselves. The password goes straight to
   the system and is never seen by Claude.
3. **Never ask for a password in chat, and never use one the user types
   there.** If the user pastes a password into the chat, tell them not to,
   do not use it, and suggest they change it if it is sensitive. Manual
   commands (Step 4b) exist only as a fallback when no dialog can be shown,
   such as a remote/SSH session without a desktop.
4. **Quote every path.** User paths often contain spaces
   (e.g. `F:\My AI Projects\...`). An unquoted path breaks LaTeX and FFmpeg.
5. **The scripts are idempotent.** Re-running skips anything already
   installed, so an interrupted setup is resumed by running `/sk-setup` again.
6. **Stop on a missing required component.** Do not install the engine
   (Step 5) while any required component from Step 4 is not `ok`.
7. **Explain failures in plain words**, retry the failed component once, and
   if it fails again give the manual fix and the official download page.
   Never guess at download URLs from other sites.
8. **Store secrets only in the user config folder** (Step 7), never in the
   workspace, which may be put under git.

## Step 1 — Detect the system

Identify the OS. Supported: Windows 10 (build 17763 / version 1809 or newer)
and 11, macOS 13 or newer, Ubuntu 22.04 or newer. Pick the script in
`${CLAUDE_SKILL_DIR}/scripts/`:

| OS | Command |
|---|---|
| Windows | `powershell -NoProfile -ExecutionPolicy Bypass -File "${CLAUDE_SKILL_DIR}/scripts/install_windows.ps1" -Mode <mode> [-Components "<ids>"]` |
| macOS | `bash "${CLAUDE_SKILL_DIR}/scripts/install_mac.sh" --mode <mode> [--components "<ids>"]` |
| Ubuntu | `bash "${CLAUDE_SKILL_DIR}/scripts/install_linux.sh" --mode <mode> [--components "<ids>"]` |

`<mode>` is `check` or `install`. `<ids>` is a comma-separated list of
component ids; without it, `install` installs every required component that
is not `ok`. Blender is installed only when its id is passed.

If the report says `"supported": false`, tell the user the system is not
supported, show the report, and stop.

## Step 2 — Check (installs nothing)

Run the script in `check` mode. It prints progress to stderr and exactly one
JSON report to stdout:

```json
{
  "os": "windows", "os_version": "...", "supported": true, "arch": "AMD64",
  "cpu": "...", "ram_gb": 32, "gpu": "...", "free_disk_gb": 120,
  "mode": "check",
  "components": [
    {"id": "ffmpeg", "required": true, "status": "missing", "version": "",
     "path": "", "needs_admin": false, "note": ""}
  ],
  "manual_commands": [
    {"for": "latex", "run_in": "Terminal", "command": "...", "why": "..."}
  ]
}
```

`status` values:

| Status | Meaning |
|---|---|
| `ok` | Installed and usable |
| `missing` | Not installed |
| `incomplete` | Installed but not ready (e.g. LaTeX packages missing, MiKTeX auto-install off) |
| `pending` | Waiting for the user to finish an installer dialog |
| `manual` | Needs a command the user must run (see `manual_commands`) |
| `error` | Check failed; see `note` |

If the output has an `error` key instead of `components`, or the script fails
to run (for example, PowerShell blocked by policy), explain why and stop.

## Step 3 — Show the user and ask

Present a short table: component, status, what it is for, needs admin.
Then: how many items will be installed, the approximate download size
(LaTeX is the largest, up to about 2 GB), and which admin prompts to expect.

Warn when free disk space is under 8 GB or RAM is under 8 GB.

**Blender is a separate yes/no choice**, because it is optional. When its
status is `missing` or `incomplete` (older than 4.2), ask:
**"Blender (optional, about 400 MB download, ~1 GB installed) is needed only
for realistic 3D shots such as planets or Earth. Recommended for this
computer: Yes/No. Install it?"**
- Recommend **Yes** when free disk is at least 10 GB and RAM at least 8 GB;
  otherwise **No**.
- If `incomplete`, say the installed version is too old and installing
  upgrades it.
- On no: it can be added any time by running `/sk-setup` again.

Ask: **"Install the missing items now?"** On no, stop and say `/sk-setup`
can be run any time. In `check` mode, stop here. Pass `blender` in
`<ids>` only if the user said yes to Blender.

## Step 4 — Install system components

Run the script in `install` mode with the approved ids. Components, in order:

| id | Windows (winget) | macOS | Ubuntu | Required |
|---|---|---|---|---|
| `pkgmgr` | winget (from App Installer) | Homebrew | apt | yes |
| `git` | `Git.Git` | Xcode Command Line Tools | `git` | yes |
| `sysdeps` | `Microsoft.VCRedist.2015+.x64` | `cairo`, `pkg-config` (brew) | `build-essential`, `pkg-config`, `libcairo2-dev`, `libpango1.0-dev` | yes |
| `uv` | `astral-sh.uv` (fallback: official installer) | `uv` (brew) | official installer, no admin | yes |
| `ffmpeg` | `Gyan.FFmpeg` | `ffmpeg` (brew) | `ffmpeg` | yes |
| `latex` | `MiKTeX.MiKTeX`, then MiKTeX updates + Manim's LaTeX package list (`miktex packages require`); auto-install kept on as a backup | BasicTeX + Manim's LaTeX package list (tlmgr) | `texlive`, `texlive-latex-extra`, `texlive-fonts-extra`, `texlive-science`, `texlive-xetex`, `dvisvgm`, `cm-super` | yes |
| `blender` | `BlenderFoundation.Blender` (upgrades an old one) | Blender (brew cask) | `snap install blender --classic` | no — optional, asked in Step 3; version 4.2 or newer |
| `engine` | check only | check only | check only | yes — installed in Step 5 |

Notes:
- Python is not installed separately: `uv` installs Python 3.12 for the
  engine in Step 5.
- The script reloads PATH in its own session, so it can verify new tools.
  If Claude's shell still cannot find a tool afterwards, ask the user to
  restart Claude Code and run `/sk-setup` again; it skips what is done.
- Password and permission dialogs appear while the script runs. Tell the
  user to watch for them; a dialog may be behind other windows. On macOS the
  Homebrew installer may ask more than once. All admin steps on Ubuntu are
  combined so the user is asked once.
- If the user cancels a dialog or types a wrong password, the component's
  `note` says the install did not finish. Ask whether to try again, and
  rerun the script for that component.
- Windows: MiKTeX may keep printing "So far, you have not checked for MiKTeX
  updates" even after the script updated it. It is harmless (LaTeX still
  succeeds); do not report it as a failure.
- Windows: if winget is missing, the script repairs it itself. If that
  fails, it opens "App Installer" in the Microsoft Store and reports
  `pkgmgr` as `pending`; ask the user to click Get or Update, then continue.
- macOS: if Homebrew is already installed, the Xcode Command Line Tools
  come with it. Otherwise the script opens the system installer dialog and
  reports `git` as `pending`; ask the user to click Install, wait for it to
  finish, then continue.
- After a `pending` item is finished, run the script in `install` mode
  again: it continues where it stopped.

### Step 4a — Read the result

The script prints the same JSON report. Show what succeeded and what did not.
Apply Rule 7 to anything with status `missing`, `incomplete` or `error`.

### Step 4b — Fallback: manual commands

Normally empty. Entries appear only when no password dialog can be shown
(remote/SSH session without a desktop). For each entry, show the `command`
in a code block, the `why`, and that it must be run in a terminal on that
computer. Ask the user to say "done" when finished, then run the script in
`check` mode again and continue only when every required component is `ok`.

## Step 5 — Install the engine

Install the engine as an isolated uv tool, which provides the `tuhin` command:

```
uv tool install --python 3.12 tuhin-studio
```

If the environment variable `TUHIN_ENGINE_SOURCE` is set (development builds:
a local folder or git URL), install from it instead:
`uv tool install --python 3.12 "<TUHIN_ENGINE_SOURCE>"`.

In `update` mode use `uv tool upgrade tuhin-studio`. If the engine was
installed from `TUHIN_ENGINE_SOURCE`, reinstall with
`uv tool install --force --python 3.12 "<TUHIN_ENGINE_SOURCE>"`.

This also installs Manim, faster-whisper and the helper libraries.
Confirm with `tuhin --version`. Then tell the engine where the plugin's
resource library (fonts and more) is; run this in `update` mode too, since
the plugin's folder changes when it updates:
`tuhin library use "${CLAUDE_SKILL_DIR}/../../library"`. If the uv tool folder is not on PATH,
run `uv tool update-shell` and ask the user to restart Claude Code.

Windows only: Claude's shell may have been started before setup changed
PATH and the uv folder settings, so run every Step 5, 6 and 7 command
(`uv`, `tuhin`) in PowerShell after reloading them:

```
$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User') + ";$env:USERPROFILE\.local\bin"
foreach ($v in 'UV_PYTHON_INSTALL_DIR','UV_TOOL_DIR') { $x = [Environment]::GetEnvironmentVariable($v,'User'); if ($x) { Set-Item "Env:$v" $x } }
```

If uv fails with "Missing expected target directory for Python minor
version link", the uv folders were not set: run the setup script in
`install` mode again (it sets them when the app redirects AppData),
then retry.

Windows only: if the install fails with a message that Microsoft Visual C++
build tools are required, tell the user to install "Microsoft C++ Build
Tools" with the "Desktop development with C++" workload, then retry.

## Step 6 — Verify and choose the final quality

Run `tuhin doctor --json`. It:
- checks every component from the engine's side: Manim renders a LaTeX
  equation, FFmpeg encodes, fonts are available;
- tests speech recognition for real: a test sentence is spoken by the
  system's own voice and transcribed the way videos are, then the speech
  model is chosen from this computer's speed (the best model, or a lighter
  one on slow computers) and saved. The first run downloads the models
  (about 2 GB), so it can take several minutes; say so before running it;
- renders a 5-second test animation, then again in 4K, and measures this
  computer's render speed;
- recommends a final quality for this computer (`recommended.final`:
  `1080p`, `1440p` or `4k`; a slower computer gets a lower one);
- saves the user's render settings to `config.yaml`. **Settings the user
  already chose are kept**; only missing ones are filled from the
  recommendation. Running setup again never resets them.

Previews are always rendered at the lowest quality (480p 15 fps) for fast
feedback; only the final render, made after the user approves a video, uses
the final quality. The goal is a 4K final whenever the computer can handle
it.

Show the speed in plain words: "4K takes about <minutes_per_video_minute_4k>
minutes per minute of video on this computer (simple scenes; detailed scenes
take longer)."

Then, by `recommended.final`:

- **`4k`**: do not ask. The final is 4K (doctor already saved it on a first
  run). Tell the user: "Final videos: 4K 30 fps. Previews: 480p."
- **`1440p` or `1080p`** (a slower computer): warn, then ask. Example:
  "This computer is slow for 4K: about X minutes of rendering per minute of
  video, so a 10-minute video takes about Y hours. Recommended final
  quality: <recommended>." Then ask: **"Final video quality: <recommended>
  (recommended), 4K anyway, or another?"** Save the answer with
  `tuhin doctor --quick --skip-whisper --final <1080p|1440p|4k>` (no new
  renders; it only saves the choice).

When re-running setup, the user's saved choice (`render.final`) is kept and
never changed without asking. If it is lower than the recommendation (the
computer is now fast enough for more), mention it once and ask whether to
switch; otherwise say nothing about quality.

Tell the user they can change it any time by asking Claude.

The speech model needs no question: doctor picks it. If the check says the
lighter model was chosen, tell the user in one plain sentence why (from the
check's detail). Only if the user asks for a different one, save it with
`tuhin doctor --quick --skip-whisper --whisper <large-v3-turbo|small>`.

## Step 7 — User config and workspace

1. User config folder: `~/.tuhin-studio/` (Windows:
   `%USERPROFILE%\.tuhin-studio\`). It holds `config.yaml` (workspace path,
   hardware profile, render settings) and `.env` (API keys). Never overwrite
   existing values without asking.
2. Ask where to create the workspace. Suggest `~/TuhinStudio`; any folder or
   drive the user prefers is fine.
   - Warn if the path is inside OneDrive, iCloud Drive, Dropbox or Google
     Drive: syncing render caches slows renders and can corrupt files.
   - Paths with spaces are allowed.
   - If the folder already contains a workspace (`sk.project.yaml`), use it
     and do not overwrite it.
3. Create it with `tuhin init "<path>"`. A new workspace copies the render
   settings chosen in Step 6 into its `sk.project.yaml`.
4. Ask for a free Pixabay API key (optional; a Pexels key is also optional).
   Explain that stock media is only fetched with a key, and that it can be
   added later by running `/sk-setup` again. Save keys to
   `~/.tuhin-studio/.env`.

## Step 8 — Done

Report in at most five lines:
- ready, or what is still missing and how to fix it;
- workspace path;
- render speed and the defaults chosen;
- next step: `/sk-new` to start the first video.

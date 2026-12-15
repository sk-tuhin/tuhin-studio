# Resource library (decided 2026-12-15)

Fonts first; music, sound effects and icons follow one by one, in the same format.

## Format

- `plugins/tuhin-studio/library/<pack>/<type folder>/<id>/resource.yaml` plus the files
  and the license. The `core` pack ships with the plugin. Format: `library/README.md`.
- A workspace adds or replaces resources in `resources/<type folder>/<id>/`.
- The engine finds the plugin's library from `tuhin library use <folder>` (run by
  `/sk-setup`, also on update), `$TUHIN_LIBRARY`, or the repository when developing.

## Commands

| Command | What it does |
|---|---|
| `tuhin library list [--type] [--json]` | what videos can use; the planner reads the JSON |
| `tuhin library check` | proves every resource is complete and matches its files |
| `tuhin library preview` | sample sheet image of every font and weight |
| `tuhin library use <folder>` | remembers where the plugin's library is |

## Fonts

- **One static file per weight.** A render test showed the variable kind changes
  letter spacing with size on its own (Inter's heaviest weight came out cramped);
  3D text and caption tools often get only its default weight.
- Size is never a file: sizes come from the text roles in the workspace style
  (`theme.text`: title 96, heading 64, body 44, label 36, caption 40, number 44,
  code 40; pixels at 1080p; minimum 28).
- Weights: 400, 500/600, 700, 900 where they exist; one italic for text and serif
  fonts; no thin or light. A missing weight falls back to the nearest one.
- Rendering (tested on Windows): scenes write text with `make_text("…", font, weight)`.
  It renders from a private copy of the one file needed, under a unique internal
  name, kept in `~/.tuhin-studio/cache/fonts` (never shared). Reasons: names inside
  font files are unreliable ("Poppins Medium", "DM Sans 14pt"); a same-name font
  installed on the computer would otherwise be used; and the text engine re-loads
  every registered file for each text (~2 s per file), so registering all 77 ran
  Windows out of memory. Cost now: ~2 s per new text; drawn texts are re-used.
- English only. 23 families, 77 files, 13.3 MB, from Google Fonts (OFL, one Apache).

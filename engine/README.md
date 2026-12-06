# Tuhin Studio engine

The engine behind **Tuhin Studio** by SK Tuhin Islam: the `tuhin` command that
does the actual video work. The Claude Code plugin (`plugins/tuhin-studio`)
is the agent; this package is what it runs.

Most users never install this by hand: the plugin's `/sk-setup` skill does it.

## Install (manual)

```
uv tool install --python 3.12 tuhin-studio
```

From a local checkout (development):

```
uv tool install --python 3.12 "path/to/tuhin-studio/engine"
```

System tools needed: FFmpeg and LaTeX (MiKTeX, MacTeX/BasicTeX or TeX Live).
Blender is optional.

## Commands

| Command | What it does |
|---|---|
| `tuhin --version` | Print the engine version |
| `tuhin init "<path>"` | Create a channel workspace; never overwrites existing files |
| `tuhin doctor` | Check every component, render a test animation, measure speed and save quality defaults |

Add `--json` to `init` or `doctor` for machine-readable output.

## Files

- `~/.tuhin-studio/config.yaml`: default workspace, hardware profile, render defaults
- `~/.tuhin-studio/.env`: API keys (never stored in a workspace)
- `<workspace>/sk.project.yaml`: channel profile and style lock

## Develop

```
uv run --no-project --with pytest --with pyyaml pytest
```

## License

MIT. "Tuhin Studio" is a trademark of SK Tuhin Islam; see `TRADEMARK.md` in
the repository root.

"""User config folder: ~/.tuhin-studio/ holds config.yaml and .env.

Secrets (API keys) live only here, never in a workspace, because a
workspace may be put under git.

Part of Tuhin Studio by SK Tuhin Islam. MIT License.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

CONFIG_SCHEMA_VERSION = 1

_ENV_TEMPLATE = """\
# Tuhin Studio API keys. Keep this file private; it is never copied into a workspace.
# PIXABAY_API_KEY=
# PEXELS_API_KEY=
"""


def config_dir() -> Path:
    """The user config folder. TUHIN_HOME overrides it (used by tests)."""
    override = os.environ.get("TUHIN_HOME")
    return Path(override) if override else Path.home() / ".tuhin-studio"


def config_path() -> Path:
    return config_dir() / "config.yaml"


def env_path() -> Path:
    return config_dir() / ".env"


def ensure_config_dir() -> Path:
    """Create the config folder and an empty .env template if missing."""
    folder = config_dir()
    folder.mkdir(parents=True, exist_ok=True)
    env = env_path()
    if not env.exists():
        env.write_text(_ENV_TEMPLATE, encoding="utf-8")
    return folder


def load_config() -> dict[str, Any]:
    path = config_path()
    if not path.exists():
        return {"schema_version": CONFIG_SCHEMA_VERSION}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a YAML mapping.")
    return data


def _merge(base: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def update_config(changes: dict[str, Any], replace: tuple[str, ...] = ()) -> dict[str, Any]:
    """Merge changes into config.yaml and save it atomically.

    Top-level keys named in `replace` are written as given instead of merged,
    so keys removed from them disappear from the file.
    """
    ensure_config_dir()
    data = load_config()
    for key in replace:
        if key in changes:
            data.pop(key, None)
    data = _merge(data, changes)
    data.setdefault("schema_version", CONFIG_SCHEMA_VERSION)
    path = config_path()
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, path)
    return data

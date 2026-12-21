"""The deployment's Background model and its provider key, edited from /admin.

They live where the server reads them at boot, and nowhere else: the model in
the ``APP_ENV`` overlay of ``agent_config.yaml`` (``llm.background``), the key
in ``.env``, and whether the shared market briefs run (the one job that spends
a deployment key on a schedule) in the overlay of ``config.yaml``
(``market_insight.enabled``). A save writes both and runs ``ADMIN_RESTART_COMMAND``, since the
server reads them only at start; without one the page says to restart by hand.
A key is written, never read back: the page sees only whether it is set.
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import yaml

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
_MANIFEST = ROOT / "src" / "llms" / "manifest"
_KEY_VALUE = re.compile(r"^[!#-&(-\[\]-~]{8,1024}$")  # printable, no space, quote or backslash
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


class SettingsError(ValueError):
    """A save the page asked for that would leave the server unable to start."""


def env_file() -> Path:
    return Path(os.getenv("ADMIN_ENV_FILE") or ROOT / ".env")


def base_config() -> Path:
    return Path(os.getenv("LANGALPHA_CONFIG_FILE") or ROOT / "agent_config.yaml")


def app_config() -> Path:
    return Path(os.getenv("ADMIN_APP_CONFIG") or ROOT / "config.yaml")


def _overlay_of(base: Path) -> Path | None:
    """The overlay ``load_yaml_config`` layers on ``base``, or None without ``APP_ENV``."""
    app_env = os.getenv("APP_ENV", "").strip()
    return base.with_name(f"{base.stem}.{app_env}{base.suffix}") if app_env else None


def overlay_config() -> Path | None:
    return _overlay_of(base_config())


def _read_yaml(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def _llm_of(config: dict[str, Any]) -> dict[str, Any]:
    llm = config.get("llm")
    if isinstance(llm, str):
        return {"name": llm}
    return llm if isinstance(llm, dict) else {}


def catalog() -> list[dict[str, Any]]:
    """Every manifest model a deployment key can pay for, hidden ones included."""
    models = json.loads((_MANIFEST / "models.json").read_text(encoding="utf-8"))
    providers = json.loads((_MANIFEST / "providers.json").read_text(encoding="utf-8"))
    config = providers.get("provider_config", {})
    out = []
    for name, spec in models.items():
        if not isinstance(spec, dict):
            continue
        provider = config.get(spec.get("provider"), {})
        env_key = provider.get("env_key")
        if provider.get("access_type") != "api_key" or not env_key:
            continue
        out.append(
            {
                "name": name,
                "display_name": spec.get("display_name") or name,
                "provider": provider.get("display_name") or spec.get("provider"),
                "env_key": env_key,
            }
        )
    return sorted(out, key=lambda m: (m["provider"].lower(), m["display_name"].lower()))


def _env_entries(text: str) -> dict[str, str]:
    entries = {}
    for line in text.splitlines():
        if m := _ENV_LINE.match(line):
            entries[m.group(1)] = m.group(2).strip().strip("'\"")
    return entries


def key_state(name: str) -> str:
    """``set``, ``missing``, or ``external``: set outside ``.env``, so not ours to edit."""
    path = env_file()
    in_file = _env_entries(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if in_file.get(name):
        return "set"
    if os.environ.get(name) and name not in in_file:
        return "external"
    return "missing"


def _briefs_on(config: dict[str, Any]) -> bool | None:
    section = config.get("market_insight")
    return section.get("enabled") if isinstance(section, dict) else None


def current() -> dict[str, Any]:
    on = _briefs_on(_read_yaml(_overlay_of(app_config())))
    if on is None:
        on = _briefs_on(_read_yaml(app_config()))
    base = _llm_of(_read_yaml(base_config()))
    overlay_path = overlay_config()
    overlay = _llm_of(_read_yaml(overlay_path))
    default = base.get("background") or base.get("name")
    models = catalog()
    keys = sorted({m["env_key"] for m in models})
    return {
        "editable": overlay_path is not None,
        "overlay": overlay_path.name if overlay_path else None,
        "main_model": overlay.get("name") or base.get("name"),
        "background": overlay.get("background") or None,
        "default_background": default,
        "models": models,
        "keys": {name: key_state(name) for name in keys},
        "restarts": bool(os.getenv("ADMIN_RESTART_COMMAND", "").strip()),
        "briefs": on is not False,
    }


def set_in_block(text: str, block: str, key: str, value: str | None) -> str:
    """``text`` with ``<block>.<key>`` set to ``value``, or removed for None.

    Edited as text so the file's comments and the rest of the block stay as
    written; the caller checks the result still parses to what was meant.
    """
    header = re.compile(rf"^{re.escape(block)}:\s*(#.*)?$")
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(f"{block}:") and not header.match(line):
            raise SettingsError(f"{block} in the overlay is not a block map; edit it by hand")
        if not header.match(line):
            continue
        # Only the block's own children, at the indent its first one sets.
        children = [x for x in lines[i + 1 :] if x.strip() and not x.lstrip().startswith("#")]
        indent = "  "
        if children and children[0][0] in " \t":
            indent = children[0][: len(children[0]) - len(children[0].lstrip())]
        entry = re.compile(rf"^{re.escape(indent)}{re.escape(key)}\s*:")
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j][0] in " \t"):
            if entry.match(lines[j]):
                if value is not None:
                    lines[j] = f"{indent}{key}: {value}"
                    return "\n".join(lines) + "\n"
                del lines[j]
                # An emptied block reads as ``<block>: null``, which the merge
                # would lay over the base config's whole map.
                end = i + 1
                while end < len(lines) and (not lines[end].strip() or lines[end][0] in " \t"):
                    end += 1
                if all(not x.strip() or x.strip().startswith("#") for x in lines[i + 1 : end]):
                    del lines[i:end]
                return "\n".join(lines).rstrip("\n") + "\n"
            j += 1
        if value is not None:
            lines.insert(i + 1, f"{indent}{key}: {value}")
        return "\n".join(lines) + "\n"
    if value is None:
        return text
    body = text.rstrip("\n")
    return (body + "\n\n" if body else "") + f"{block}:\n  {key}: {value}\n"


def set_background(text: str, model: str | None) -> str:
    return set_in_block(text, "llm", "background", model)


def set_env(text: str, name: str, value: str) -> str:
    """``text`` with one ``name=value`` line, replacing any it had."""
    out, done = [], False
    for line in text.splitlines():
        m = _ENV_LINE.match(line)
        if m and m.group(1) == name:
            if not done:
                out.append(f"{name}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        out.append(f"{name}={value}")
    return "\n".join(out) + "\n"


@contextmanager
def _locked() -> Iterator[None]:
    with open(Path(tempfile.gettempdir()) / "alphasharpe-admin-settings.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _replace(path: Path, text: str, mode: int) -> None:
    """Write ``path`` whole or not at all, keeping the last copy beside it."""
    if path.is_file():
        prev = path.with_name(path.name + ".admin-prev")
        shutil.copy2(path, prev)
        os.chmod(prev, mode)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def save(background: str | None, key: str | None, briefs: bool | None = None) -> dict[str, Any]:
    """Point the Background slot at ``background`` (None: the base config's),
    store ``key`` for its provider when one is given, and turn the shared
    market briefs on or off when ``briefs`` says."""
    overlay_path = overlay_config()
    app_overlay = _overlay_of(app_config())
    if overlay_path is None or app_overlay is None:
        raise SettingsError("APP_ENV is not set, so there is no overlay to write")
    if briefs is False and (background is not None or key):
        raise SettingsError("Off runs no Background model; choose Off alone")
    models = {m["name"]: m for m in catalog()}
    if background is not None and background not in models:
        raise SettingsError(f"Unknown model: {background}")
    key = (key or "").strip() or None
    if key is not None:
        if background is None:
            raise SettingsError("Choose a model for the key")
        if not _KEY_VALUE.match(key):
            raise SettingsError("That key has spaces, quotes or an odd length")
    env_key = models[background]["env_key"] if background else None
    if env_key and key is not None and key_state(env_key) == "external":
        raise SettingsError(f"{env_key} is set outside .env; change it there")
    if env_key and key is None and key_state(env_key) == "missing":
        raise SettingsError(f"Add the {env_key} key: the Background model cannot run without it")

    with _locked():
        before = overlay_path.read_text(encoding="utf-8") if overlay_path.is_file() else (
            f"# Server overlay on {base_config().name} (APP_ENV). Nested maps merge.\n"
        )
        after = set_background(before, background)
        parsed = yaml.safe_load(after) or {}
        if not isinstance(parsed, dict) or _llm_of(parsed).get("background") != background:
            raise SettingsError("The overlay did not read back as written; edit it by hand")
        app_before = app_overlay.read_text(encoding="utf-8") if app_overlay.is_file() else (
            f"# Server overlay on {app_config().name} (APP_ENV). Nested maps merge.\n"
        )
        app_after = app_before
        if briefs is not None:
            # On is the base config's default, so on removes the override.
            app_after = set_in_block(app_before, "market_insight", "enabled", None if briefs else "false")
            read = _briefs_on(yaml.safe_load(app_after) or {})
            if read is not (None if briefs else False):
                raise SettingsError("The config overlay did not read back as written; edit it by hand")
        if key is not None and env_key:
            path = env_file()
            text = path.read_text(encoding="utf-8") if path.is_file() else ""
            _replace(path, set_env(text, env_key, key), 0o600)
        for path, old, new in ((overlay_path, before, after), (app_overlay, app_before, app_after)):
            if new != old:
                mode = path.stat().st_mode & 0o777 if path.is_file() else 0o644
                _replace(path, new, mode)
    return {"background": background, "key_written": env_key if key else None, "briefs": briefs}


def restart_soon() -> bool:
    """Run ``ADMIN_RESTART_COMMAND`` a moment from now, after the reply has gone."""
    command = os.getenv("ADMIN_RESTART_COMMAND", "").strip()
    if not command:
        return False

    asyncio.get_running_loop().call_later(1.0, _spawn, command)
    return True


def _spawn(command: str) -> None:
    logger.info("admin: restarting with %s", command)
    subprocess.Popen(
        shlex.split(command),
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

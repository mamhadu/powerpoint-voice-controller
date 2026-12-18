"""Import and export of a shareable profile file (``*.ppvc.json``).

A profile bundles the user's settings, voice aliases and custom commands::

    {
      "format": "ppvc-profile",
      "version": 1,
      "app_version": "1.2.3",
      "exported_at": "2026-12-14T10:00:00+00:00",
      "settings": {...},
      "aliases": {"heard phrase": "command phrase", ...},
      "commands": [{"phrase": ..., "name": ..., "steps": [...]}, ...]
    }

Machine-specific settings (the microphone) are left out unless asked for.
Imports write through ``settings``, ``user_aliases`` and ``command_map`` so the
usual validation and vocabulary notifications apply. Invalid entries are
skipped and reported instead of failing the whole import.
"""

import json
import os
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path

import actions
import app_log
import command_map
import settings as settings_mod
import user_aliases

log = app_log.get(__name__)

PROFILE_FORMAT = "ppvc-profile"
PROFILE_VERSION = 1
PROFILE_EXTENSION = ".ppvc.json"
DEVICE_FIELDS = ("last_device_name", "last_device_hostapi")


class ProfileError(Exception):
    """The profile file cannot be read; str(error) is a user-facing message."""


@dataclass
class ImportSummary:
    aliases_added: int = 0
    aliases_replaced: int = 0
    aliases_unchanged: int = 0
    aliases_removed: int = 0
    commands_added: int = 0
    commands_replaced: int = 0
    commands_unchanged: int = 0
    commands_removed: int = 0
    settings_changed: list = field(default_factory=list)
    skipped: list = field(default_factory=list)  # user-facing messages
    errors: list = field(default_factory=list)   # e.g. settings could not be saved

    def text(self):
        """Return a short multi-line, user-facing description."""
        lines = [
            f"Aliases: {self.aliases_added} added, "
            f"{self.aliases_replaced} replaced, "
            f"{self.aliases_unchanged} unchanged, {self.aliases_removed} removed.",
            f"Commands: {self.commands_added} added, "
            f"{self.commands_replaced} replaced, "
            f"{self.commands_unchanged} unchanged, "
            f"{self.commands_removed} removed.",
        ]
        if self.settings_changed:
            lines.append("Settings changed: " + ", ".join(self.settings_changed) + ".")
        else:
            lines.append("Settings: no changes.")
        if self.skipped:
            count = len(self.skipped)
            lines.append(
                f"Skipped {count} invalid entr{'y' if count == 1 else 'ies'}:"
            )
            lines.extend("  - " + message for message in self.skipped)
        lines.extend("Error: " + message for message in self.errors)
        return "\n".join(lines)


def _app_version():
    try:
        from _version import __version__
    except Exception:
        log.debug("_app_version failed", exc_info=True)
        return "unknown"
    return __version__


# ---------------------------------------------------------------- export

def build_profile(include_device=False):
    """Return the profile dict for the current user data."""
    current = asdict(settings_mod.load())

    if not include_device:
        for name in DEVICE_FIELDS:
            current.pop(name, None)

    return {
        "format": PROFILE_FORMAT,
        "version": PROFILE_VERSION,
        "app_version": _app_version(),
        "exported_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "settings": current,
        "aliases": user_aliases.all_aliases(),
        "commands": command_map.all_commands(),
    }


def export_profile(path, include_device=False):
    """Write the profile to PATH atomically and return it as a Path.

    Raises OSError if the file cannot be written.
    """
    path = Path(path)
    profile = build_profile(include_device=include_device)
    temp = path.with_name(path.name + ".tmp")

    try:
        temp.write_text(json.dumps(profile, indent=2, ensure_ascii=False),
                        encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass
        raise

    return path


# ---------------------------------------------------------------- reading

def _command_problem(item):
    """Return a reason string if command ITEM is invalid, else None."""
    if not isinstance(item, dict):
        return "not an object"

    steps = item.get("steps")
    if not isinstance(steps, list) or not steps:
        return "it has no steps"

    for index, step in enumerate(steps, start=1):
        if not actions.is_valid_step(step):
            return f"step {index} is not valid"

    return None


def read_profile(path, strict=True):
    """Read and validate a profile file; return its dict.

    Always checks the file is JSON, has the right format marker, a supported
    version and the right section types. With strict=True (default) every
    command must also have valid steps. Raises ProfileError with a friendly
    message otherwise. Missing sections are filled with empty defaults.
    """
    path = Path(path)

    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ProfileError(f"The file {path.name} does not exist.") from None
    except (OSError, UnicodeDecodeError) as error:
        raise ProfileError(
            f"The file {path.name} could not be read ({error})."
        ) from None

    try:
        data = json.loads(text)
    except ValueError:
        raise ProfileError(
            f"The file {path.name} is damaged or is not a profile "
            "(invalid JSON)."
        ) from None

    if not isinstance(data, dict) or data.get("format") != PROFILE_FORMAT:
        raise ProfileError(
            f"The file {path.name} is not a PowerPoint Voice Controller "
            "profile."
        )

    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ProfileError(f"The file {path.name} has an invalid profile version.")
    if version > PROFILE_VERSION:
        raise ProfileError(
            f"The profile {path.name} was created by a newer version of the app "
            f"(profile version {version}). Please update the app to import it."
        )

    data.setdefault("settings", {})
    data.setdefault("aliases", {})
    data.setdefault("commands", [])

    if not isinstance(data["settings"], dict):
        raise ProfileError("The profile's settings section is not valid.")
    if not isinstance(data["aliases"], dict):
        raise ProfileError("The profile's aliases section is not valid.")
    if not isinstance(data["commands"], list):
        raise ProfileError("The profile's commands section is not valid.")

    if strict:
        for index, item in enumerate(data["commands"], start=1):
            problem = _command_problem(item)
            if problem:
                label = item.get("phrase") if isinstance(item, dict) else None
                raise ProfileError(
                    f"Command {label or index!r} in the profile is not "
                    f"valid: {problem}."
                )

    return data


# ---------------------------------------------------------------- import

def _import_settings(data, include_device, summary):
    current = settings_mod.load()
    changed = []

    for f in fields(settings_mod.Settings):
        if f.name not in data:
            continue
        if f.name in DEVICE_FIELDS and not include_device:
            continue
        value = data[f.name]
        if not settings_mod._valid(f.name, f.default, value):
            summary.skipped.append(f"Setting {f.name!r}: invalid value {value!r}.")
            continue
        if getattr(current, f.name) != value:
            setattr(current, f.name, value)
            changed.append(f.name)

    for name in data:
        if name not in {f.name for f in fields(settings_mod.Settings)}:
            summary.skipped.append(f"Setting {name!r}: unknown setting.")

    if changed:
        if settings_mod.save(current):
            summary.settings_changed = changed
        else:
            summary.errors.append("The settings could not be saved.")


def _import_aliases(data, mode, summary):
    existing = user_aliases.all_aliases()
    seen = set()

    for heard, target in data.items():
        if not isinstance(heard, str) or not isinstance(target, str):
            summary.skipped.append(f"Alias {heard!r}: not text.")
            continue

        heard_n = user_aliases.normalize(heard)
        if heard_n:
            seen.add(heard_n)
        before = existing.get(heard_n)

        try:
            key = user_aliases.add_alias(heard, target)
        except ValueError as error:
            summary.skipped.append(f"Alias {heard!r}: {error}")
            continue

        if before is None:
            summary.aliases_added += 1
        elif before == user_aliases.normalize(target):
            summary.aliases_unchanged += 1
        else:
            summary.aliases_replaced += 1
        existing[key] = user_aliases.normalize(target)

    if mode == "replace":
        for heard_n in list(existing):
            if heard_n not in seen and user_aliases.remove_alias(heard_n):
                summary.aliases_removed += 1


def _import_commands(data, mode, summary):
    existing = {entry["phrase"]: entry for entry in command_map.all_commands()}
    seen = set()

    for index, item in enumerate(data, start=1):
        label = item.get("phrase") if isinstance(item, dict) else None
        label = repr(label) if label else f"#{index}"

        if not isinstance(item, dict):
            summary.skipped.append(f"Command {label}: not an object.")
            continue

        phrase_n = user_aliases.normalize(item.get("phrase", ""))
        if phrase_n:
            seen.add(phrase_n)
        before = existing.get(phrase_n)

        try:
            entry = command_map.add_command(
                item.get("phrase", ""), item.get("steps"), item.get("name")
            )
        except (ValueError, TypeError) as error:
            summary.skipped.append(f"Command {label}: {error}")
            continue

        if before is None:
            summary.commands_added += 1
        elif before == entry:
            summary.commands_unchanged += 1
        else:
            summary.commands_replaced += 1
        existing[entry["phrase"]] = entry

    if mode == "replace":
        for phrase in list(existing):
            if phrase not in seen and command_map.remove_command(phrase):
                summary.commands_removed += 1


def import_profile(path, mode="merge", include_settings=True, include_device=False):
    """Import a profile file and return an ImportSummary.

    mode="merge": profile entries are added, or replace entries with the same
    phrase; other existing entries are kept.
    mode="replace": additionally removes existing aliases and commands that
    are not in the profile.
    include_settings: apply the profile's settings (device fields only when
    include_device is True).

    Raises ProfileError if the file is unreadable or not a valid profile and
    ValueError for an unknown mode. Invalid individual entries are skipped and
    listed in ``summary.skipped``.
    """
    if mode not in ("merge", "replace"):
        raise ValueError(f"Unknown import mode: {mode!r}")

    profile = read_profile(path, strict=False)
    summary = ImportSummary()

    if include_settings:
        _import_settings(profile["settings"], include_device, summary)

    _import_aliases(profile["aliases"], mode, summary)
    _import_commands(profile["commands"], mode, summary)
    return summary

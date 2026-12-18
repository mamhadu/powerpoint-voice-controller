"""Optional update check against the latest GitHub release (urllib only)."""
import json
import re
import urllib.request
from dataclasses import dataclass

import app_log

log = app_log.get(__name__)

DEFAULT_REPO = "mamhadu/powerpoint-voice-controller"
USER_AGENT = "PowerPointVoiceController-update-check"

_VERSION_RE = re.compile(r"^\s*[vV]?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?\s*$")


@dataclass
class UpdateInfo:
    version: str
    html_url: str
    exe_url: str = ""
    notes: str = ""


def parse_version(text):
    """Parse 'v1.2.3' / '1.2.3' into (1, 2, 3); None when not a version."""
    if not isinstance(text, str):
        return None
    match = _VERSION_RE.match(text)
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def is_newer(latest, current):
    """True when latest is a higher version than current.

    The dev version (0.0.0-dev, or anything unparsable/0.0.0) is never
    considered outdated.
    """
    latest_v = parse_version(latest)
    current_v = parse_version(current)
    if latest_v is None or current_v is None or current_v == (0, 0, 0):
        return False
    return latest_v > current_v


def check_latest(current_version, repo=DEFAULT_REPO, timeout=5.0):
    """Return UpdateInfo if a newer release exists, else None (also on any error)."""
    try:
        if parse_version(current_version) in (None, (0, 0, 0)):
            return None
        url = f"https://api.github.com/repos/{repo}/releases/latest"
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/vnd.github+json",
            },
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))

        tag = data.get("tag_name", "")
        if not is_newer(tag, current_version):
            return None

        exe_url = ""
        for asset in data.get("assets") or []:
            name = str(asset.get("name", ""))
            if name.lower().endswith(".exe"):
                exe_url = str(asset.get("browser_download_url", ""))
                break

        return UpdateInfo(
            version=tag.strip().lstrip("vV"),
            html_url=str(data.get("html_url", "")),
            exe_url=exe_url,
            notes=str(data.get("body") or ""),
        )
    except Exception:
        log.debug("check_latest failed", exc_info=True)
        return None

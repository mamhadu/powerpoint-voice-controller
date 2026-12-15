"""Locate, download and install the Vosk speech model.

The released executable does not bundle the model any more: on first run the
GUI calls :func:`download_model` (normally from a worker thread) and the model
is stored in ``%APPDATA%\\PowerPointVoiceController\\models``. After that the
app works fully offline.

There is one model per speech language (:mod:`languages`). Every function
works on the active language's model unless a :class:`languages.SpeechModel`
is passed as ``model``; ``MODEL_NAME`` and friends describe the English model.

This module has no GUI and no Vosk dependency, so it is cheap to import.

Public API
----------
- :data:`MODEL_NAME`, :data:`MODEL_URL`, :data:`MODEL_SHA256`, :data:`MODEL_SIZE`
  (the English model)
- :func:`current_model` -> the active language's ``SpeechModel``
- :func:`find_model` -> ``Path | None``
- :func:`is_installed` -> ``bool``
- :func:`user_model_dir` -> ``Path`` (where downloads are installed)
- :func:`download_model` -> ``Path``
- :class:`ModelMissingError` (no usable model found)
- :class:`ModelDownloadError` (any download/install failure, user-friendly
  message) and its subclass :class:`ModelDownloadCancelled`
"""
import errno
import hashlib
import os
import shutil
import socket
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path, PurePosixPath

import languages
from app_paths import app_data_dir

# The English model (the default language).
MODEL_NAME = languages.ENGLISH.model.name
MODEL_URL = languages.ENGLISH.model.url
# SHA-256 of the zip file the app has been built and tested with.
MODEL_SHA256 = languages.ENGLISH.model.sha256
# Approximate zip size (about 40 MB), used for progress when the server does
# not send Content-Length.
MODEL_SIZE = languages.ENGLISH.model.size

# Files that must exist for a model folder to be usable. Models come in two
# layouts: am/ + conf/ folders (English) or everything at the top level
# (vosk-model-small-pt-0.3).
REQUIRED_FILES = ("am/final.mdl", "conf/model.conf")
FLAT_REQUIRED_FILES = ("final.mdl", "mfcc.conf")

CHUNK_SIZE = 64 * 1024
USER_AGENT = "Mozilla/5.0 (compatible; model-downloader)"

# Windows "disk full" error codes (ERROR_HANDLE_DISK_FULL, ERROR_DISK_FULL).
_DISK_FULL_WINERRORS = (39, 112)


class ModelMissingError(Exception):
    """No usable speech model was found; the GUI can offer a download."""


class ModelDownloadError(Exception):
    """Downloading or installing the model failed. ``str(exc)`` is user-friendly."""


class ModelDownloadCancelled(ModelDownloadError):
    """The download was cancelled through ``cancel_event``."""


# ------------------------------------------------------------------
# Locating the model
# ------------------------------------------------------------------

def is_complete(path):
    """Return True if ``path`` is a folder containing a usable Vosk model."""
    if path is None:
        return False
    path = Path(path)
    return any(
        all((path / name).is_file() for name in layout)
        for layout in (REQUIRED_FILES, FLAT_REQUIRED_FILES)
    )


def current_model():
    """The SpeechModel of the active speech language."""
    return languages.current().model


def _spec(model):
    return model if model is not None else current_model()


def bundled_model_dir(model=None):
    """Model inside a PyInstaller bundle (builds that still bundle it), or None."""
    meipass = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and meipass:
        return Path(meipass) / "models" / _spec(model).name
    return None


def source_model_dir(model=None):
    """Model in the repository's ``models`` folder when running from source, or None."""
    if getattr(sys, "frozen", False):
        return None
    return Path(__file__).resolve().parent.parent / "models" / _spec(model).name


def user_models_root():
    """``%APPDATA%\\PowerPointVoiceController\\models`` (created if missing)."""
    root = app_data_dir() / "models"
    root.mkdir(parents=True, exist_ok=True)
    return root


def user_model_dir(model=None):
    """Folder where a downloaded (or manually extracted) model is installed."""
    return user_models_root() / _spec(model).name


def candidate_dirs(model=None):
    """Places searched for a model, in priority order."""
    if model is None:
        candidates = [bundled_model_dir(), source_model_dir(), user_model_dir()]
    else:
        candidates = [bundled_model_dir(model), source_model_dir(model),
                      user_model_dir(model)]
    return [c for c in candidates if c is not None]


def find_model(model=None):
    """Return the first complete model folder, or None if there is none."""
    for candidate in candidate_dirs(model):
        if is_complete(candidate):
            return candidate
    return None


def is_installed(model=None):
    return find_model(model) is not None


def require_model(model=None):
    """Return the model folder or raise :class:`ModelMissingError`."""
    spec = _spec(model)
    path = find_model(model)
    if path is None:
        raise ModelMissingError(
            "The speech recognition model is not installed. It is downloaded "
            f"once (about {spec.size // 1_000_000} MB) and then works offline. "
            f"To install it manually, extract {spec.name}.zip into "
            f"{user_models_root()}"
        )
    return path


# ------------------------------------------------------------------
# Installed models and deleting them
# ------------------------------------------------------------------

class ModelDeleteError(Exception):
    """A model folder could not be deleted. ``str(exc)`` is user-friendly."""


def folder_size(path):
    """Total size in bytes of the files under PATH (0 if it is missing)."""
    total = 0
    try:
        for item in Path(path).rglob("*"):
            try:
                if item.is_file():
                    total += item.stat().st_size
            except OSError:
                pass
    except OSError:
        pass
    return total


def _same_path(first, second):
    try:
        return Path(first).resolve() == Path(second).resolve()
    except OSError:
        return False


def model_status(language):
    """Where LANGUAGE's model is: a dict with ``language``, ``path`` (or
    None), ``size`` in bytes and ``removable`` (True only for a model in the
    app's own models folder; one from the project folder or a bundle is
    left alone)."""
    path = find_model(language.model)
    removable = path is not None and _same_path(
        path, user_models_root() / language.model.name)
    return {
        "language": language,
        "path": path,
        "size": folder_size(path) if path is not None else 0,
        "removable": removable,
    }


def installed_models():
    """model_status() for every speech language, in menu order."""
    return [model_status(language) for language in languages.LANGUAGES]


def delete_model(model=None):
    """Delete the downloaded model (default: the active language's).

    Returns True when a folder was deleted, False when none was installed in
    the app's models folder. Raises :class:`ModelDeleteError` on failure.
    """
    spec = _spec(model)
    target = user_models_root() / spec.name
    if not target.exists():
        return False
    try:
        shutil.rmtree(target)
    except OSError as exc:
        raise ModelDeleteError(
            f"Could not delete the speech model {spec.name}: {exc}. Close "
            "other programs that may be using it and try again."
        ) from exc
    if target.exists():
        raise ModelDeleteError(
            f"Could not delete the speech model {spec.name} completely."
        )
    return True


# ------------------------------------------------------------------
# Downloading
# ------------------------------------------------------------------

def _is_disk_full(exc):
    return (
        getattr(exc, "errno", None) == errno.ENOSPC
        or getattr(exc, "winerror", None) in _DISK_FULL_WINERRORS
    )


def _friendly_os_error(exc, action, model=None):
    if _is_disk_full(exc):
        return ModelDownloadError(
            "There is not enough free disk space to install the speech model "
            f"(about {2 * _spec(model).size // 1_000_000} MB are needed). Free some "
            "space and try again."
        )
    return ModelDownloadError(f"Could not {action}: {exc}")


def _fetch(url, dest, progress, cancel_event, timeout, model=None):
    """Stream ``url`` into ``dest``; return the SHA-256 hex digest."""
    spec = _spec(model)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            length = response.headers.get("Content-Length") if response.headers else None
            try:
                total = int(length) if length else spec.size
            except ValueError:
                total = spec.size
            done = 0
            if progress:
                progress(done, total)
            with open(dest, "wb") as out:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise ModelDownloadCancelled("The download was cancelled.")
                    chunk = response.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    out.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, max(total, done))
    except ModelDownloadError:
        raise
    except urllib.error.HTTPError as exc:
        raise ModelDownloadError(
            f"The model server returned an error (HTTP {exc.code}). "
            "Try again later."
        ) from exc
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
        raise ModelDownloadError(
            "Could not download the speech model. Check your internet "
            "connection and try again, or install the model manually "
            f"(extract {spec.name}.zip into {user_models_root()})."
        ) from exc
    except OSError as exc:
        raise _friendly_os_error(exc, "save the speech model") from exc
    return digest.hexdigest()


def _check_member_name(name):
    """Reject absolute paths, drive letters and '..' in a zip member name."""
    normalised = name.replace("\\", "/")
    if (
        not normalised
        or normalised.startswith("/")
        or (len(normalised) > 1 and normalised[1] == ":")
        or ".." in PurePosixPath(normalised).parts
    ):
        raise ModelDownloadError(
            f"The downloaded model archive contains an unsafe path ({name!r}) "
            "and was rejected."
        )


def _safe_extract(zip_path, dest):
    dest = Path(dest).resolve()
    try:
        with zipfile.ZipFile(zip_path) as archive:
            members = archive.infolist()
            for member in members:
                _check_member_name(member.filename)
                target = (dest / member.filename.replace("\\", "/")).resolve()
                if dest != target and dest not in target.parents:
                    raise ModelDownloadError(
                        "The downloaded model archive contains an unsafe path "
                        f"({member.filename!r}) and was rejected."
                    )
            archive.extractall(dest)
    except zipfile.BadZipFile as exc:
        raise ModelDownloadError(
            "The downloaded model archive is damaged. Try again."
        ) from exc
    except OSError as exc:
        raise _friendly_os_error(exc, "extract the speech model") from exc


def _locate_model_root(folder, model=None):
    """The model folder inside an extracted archive (top level or one level down)."""
    name = _spec(model).name
    if is_complete(folder / name):
        return folder / name
    if is_complete(folder):
        return folder
    for child in folder.iterdir():
        if child.is_dir() and is_complete(child):
            return child
    return None


def _install(source, target):
    """Move ``source`` to ``target``, replacing an old (incomplete) copy."""
    old = None
    if target.exists():
        old = target.with_name(f".{target.name}.old-{uuid.uuid4().hex[:8]}")
        os.replace(target, old)
    try:
        os.replace(source, target)
    except OSError:
        if old is not None:
            os.replace(old, target)
        raise
    if old is not None:
        shutil.rmtree(old, ignore_errors=True)


def download_model(progress=None, cancel_event=None, url=None,
                   sha256=None, timeout=30, model=None):
    """Download, verify and install the model; return its folder.

    ``progress(done_bytes, total_bytes)`` is called as data arrives (from the
    calling thread). Setting ``cancel_event`` (a ``threading.Event``) aborts
    with :class:`ModelDownloadCancelled`. Every failure raises
    :class:`ModelDownloadError` with a message that can be shown to the user;
    partial files are always removed.

    ``model`` (a languages.SpeechModel) defaults to the active language's
    model; ``url`` and ``sha256`` default to that model's.
    """
    spec = _spec(model)
    url = spec.url if url is None else url
    sha256 = spec.sha256 if sha256 is None else sha256
    if not url.lower().startswith("https://"):
        raise ModelDownloadError("The model can only be downloaded over HTTPS.")

    try:
        root = user_models_root()
    except OSError as exc:
        raise _friendly_os_error(exc, "create the models folder") from exc

    target = root / spec.name
    token = uuid.uuid4().hex[:8]
    part = root / f"{spec.name}.{token}.zip.part"
    staging = root / f".{spec.name}.{token}.extract"

    try:
        actual = _fetch(url, part, progress, cancel_event, timeout, spec)
        if sha256 and actual.lower() != sha256.lower():
            raise ModelDownloadError(
                "The downloaded speech model failed its integrity check "
                "(SHA-256 mismatch) and was deleted. Try again; if it keeps "
                "failing, the download may have been tampered with."
            )
        if cancel_event is not None and cancel_event.is_set():
            raise ModelDownloadCancelled("The download was cancelled.")

        staging.mkdir()
        _safe_extract(part, staging)
        model_root = _locate_model_root(staging, spec)
        if model_root is None:
            raise ModelDownloadError(
                "The downloaded archive does not contain a usable speech model."
            )
        try:
            _install(model_root, target)
        except OSError as exc:
            raise _friendly_os_error(exc, "install the speech model") from exc
    except ModelDownloadError:
        raise
    except OSError as exc:
        raise _friendly_os_error(exc, "install the speech model") from exc
    finally:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        shutil.rmtree(staging, ignore_errors=True)

    return target


def cleanup_partial_files():
    """Remove leftovers of interrupted downloads (e.g. after a crash)."""
    root = app_data_dir() / "models"
    if not root.is_dir():
        return
    for item in root.iterdir():
        if item.name.endswith(".zip.part") and item.is_file():
            try:
                item.unlink()
            except OSError:
                pass
        elif item.is_dir() and item.name.startswith(".") and (
            item.name.endswith(".extract") or ".old-" in item.name
        ):
            shutil.rmtree(item, ignore_errors=True)

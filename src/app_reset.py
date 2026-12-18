"""Erase everything the app has stored for this user (back to a first run).

The app keeps all of its data in one folder (``app_paths.app_data_dir``):
settings.json, user_aliases.json, command_map.json and the downloaded speech
models. :func:`reset_all` deletes that folder. Nothing is stored in the
registry, so after this the next start behaves like the very first one
(onboarding, model download).

The caller must stop recognition first and exit right afterwards, without
saving anything, or the app would write a fresh settings file again.
"""
import os
import shutil
import stat
import sys
from pathlib import Path

import app_log
from app_paths import app_data_dir, is_app_data_folder


class ResetError(Exception):
    """Some data could not be deleted. ``str(exc)`` is user-friendly."""


def data_dir():
    """The folder :func:`reset_all` deletes."""
    return app_data_dir()


def _is_safe_target(path):
    """Only ever delete the app's own data folder: never a drive root or the
    home folder, and only a folder that carries the app's marker file or
    holds nothing but the app's files. An unrelated folder named by a stray
    PPVC_DATA_DIR override is refused."""
    path = Path(path)
    try:
        resolved = path.resolve()
    except OSError:
        return False
    if resolved == Path(resolved.anchor) or resolved == Path.home().resolve():
        return False
    return is_app_data_folder(path)


def _make_writable_and_retry(function, path, _excinfo):
    # Read-only files (e.g. copied from a zip) cannot be removed on Windows.
    try:
        os.chmod(path, stat.S_IWRITE)
        function(path)
    except OSError:
        pass


def reset_all():
    """Delete every setting, alias, custom command and speech model.

    Returns the deleted folder. Raises :class:`ResetError` when the folder is
    not the app's own or something could not be deleted.
    """
    target = data_dir()
    if not _is_safe_target(target):
        raise ResetError(f"Refusing to delete {target}: not the app's data folder.")
    app_log.close()        # the open log file would block the deletion
    if sys.version_info >= (3, 12):
        shutil.rmtree(target, onexc=_make_writable_and_retry)
    else:
        shutil.rmtree(target, onerror=_make_writable_and_retry)
    if target.exists() and any(target.iterdir()):
        left = ", ".join(sorted(p.name for p in target.iterdir())[:5])
        raise ResetError(
            f"Some files could not be deleted ({left}). Close other programs "
            f"that may be using them and delete {target} by hand."
        )
    try:
        target.rmdir()
    except OSError:
        pass
    return target

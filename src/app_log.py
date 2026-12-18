"""Diagnostics log: a rotating file in the app's data folder.

Modules get a logger with ``app_log.get(__name__)`` and report errors they
handle with ``log.debug(..., exc_info=True)`` (expected, harmless) or
``log.warning`` / ``log.exception`` (something did not work). The windowed
app calls :func:`setup` once at start; it writes

    %APPDATA%\\PowerPointVoiceController\\logs\\app.log  (1 MB, 2 old copies)

with every line of the engine log (see log_capture) plus those records, and
records uncaught exceptions of any thread. Without setup() (tests, scripts)
nothing is written. The user can turn it off (set_enabled) and delete the
files (clear) in Settings.
"""
import logging
import logging.handlers
import sys
import threading
import time

from app_paths import app_data_dir

ROOT_NAME = "ppvc"
LOG_DIR_NAME = "logs"
LOG_FILE_NAME = "app.log"
MAX_BYTES = 1_000_000
BACKUP_COUNT = 2
FORMAT = "%(asctime)s %(levelname)-7s [%(threadName)s] %(name)s: %(message)s"
# The same line of code logs at most this often per minute (an error that
# repeats every animation frame must not flood the file).
REPEAT_LIMIT = 5
REPEAT_WINDOW = 60.0

_root = logging.getLogger(ROOT_NAME)
_root.addHandler(logging.NullHandler())   # no "last resort" output in tests
_handler = None
_lock = threading.Lock()


class RepeatFilter(logging.Filter):
    """Drop error records (with a traceback) from a code line that already
    logged REPEAT_LIMIT times in the last REPEAT_WINDOW seconds (counts
    restart after the window). Records without a traceback always pass."""

    def __init__(self, limit=REPEAT_LIMIT, window=REPEAT_WINDOW,
                 clock=time.monotonic):
        super().__init__()
        self.limit = limit
        self.window = window
        self.clock = clock
        self._seen = {}
        self._lock = threading.Lock()

    def filter(self, record):
        if not record.exc_info:
            return True      # plain lines (e.g. the captured engine log)
        key = (record.pathname, record.lineno)
        now = self.clock()
        with self._lock:
            start, count = self._seen.get(key, (now, 0))
            if now - start >= self.window:
                start, count = now, 0
            count += 1
            self._seen[key] = (start, count)
            if len(self._seen) > 2000:      # never grows without bound
                self._seen.clear()
        return count <= self.limit


def get(name):
    """Logger for module NAME (``__name__``), below the app's root logger."""
    name = str(name).rsplit(".", 1)[-1] if name != "__main__" else "main"
    return logging.getLogger(f"{ROOT_NAME}.{name}")


def log_dir():
    return app_data_dir() / LOG_DIR_NAME


def log_file():
    return log_dir() / LOG_FILE_NAME


def is_active():
    return _handler is not None


def setup(level=logging.DEBUG):
    """Start writing the log file and recording uncaught exceptions.

    Returns the log file path, or None when the file cannot be opened (the
    app runs on without it)."""
    global _handler
    with _lock:
        if _handler is not None:
            return log_file()
        try:
            folder = log_dir()
            folder.mkdir(parents=True, exist_ok=True)
            handler = logging.handlers.RotatingFileHandler(
                folder / LOG_FILE_NAME, maxBytes=MAX_BYTES,
                backupCount=BACKUP_COUNT, encoding="utf-8", delay=True)
        except OSError:
            return None
        handler.setFormatter(logging.Formatter(FORMAT))
        handler.addFilter(RepeatFilter())
        _root.addHandler(handler)
        _root.setLevel(level)
        _handler = handler
    _install_excepthooks()
    get(__name__).info("Log started (Python %s)", sys.version.split()[0])
    return log_file()


def log_files():
    """The log file and its older copies that exist, newest first."""
    names = [LOG_FILE_NAME] + [f"{LOG_FILE_NAME}.{n}"
                               for n in range(1, BACKUP_COUNT + 1)]
    folder = log_dir()
    return [folder / name for name in names if (folder / name).is_file()]


def size():
    """Bytes used by the log files."""
    total = 0
    for path in log_files():
        try:
            total += path.stat().st_size
        except OSError:
            pass
    return total


def set_enabled(enabled):
    """Start (setup) or stop (close) writing the log file."""
    if enabled:
        setup()
    elif is_active():
        get(__name__).info("Log turned off")
        close()


def clear():
    """Delete the log files; logging goes on in a new, empty file when it
    was on. Returns the files that could not be deleted (in use by another
    program, e.g. open in an editor that locks it)."""
    was_active = is_active()
    close()
    failed = []
    for path in log_files():
        try:
            path.unlink()
        except OSError:
            failed.append(path)
    if was_active:
        setup()
    return failed


def close():
    """Stop writing and release the file (before the data folder is
    deleted: Windows cannot delete an open file)."""
    global _handler
    with _lock:
        handler, _handler = _handler, None
        if handler is not None:
            _root.removeHandler(handler)
            handler.close()


def _install_excepthooks():
    log = get("crash")
    previous_hook = sys.excepthook

    def excepthook(kind, value, traceback):
        log.critical("Uncaught exception", exc_info=(kind, value, traceback))
        if previous_hook is not None:
            previous_hook(kind, value, traceback)

    def thread_excepthook(args):
        if args.exc_type is SystemExit:
            return
        log.critical("Uncaught exception in thread %s",
                     getattr(args.thread, "name", "?"),
                     exc_info=(args.exc_type, args.exc_value,
                               args.exc_traceback))

    sys.excepthook = excepthook
    threading.excepthook = thread_excepthook

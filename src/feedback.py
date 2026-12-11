"""Non-blocking confirmation sounds (Windows winsound)."""
import threading

try:
    import winsound
except ImportError:  # non-Windows
    winsound = None

# Module-level switch; the GUI sets it from Settings.sound_enabled.
enabled = True


def set_enabled(value):
    global enabled
    enabled = bool(value)


def _beep(frequency, duration_ms):
    try:
        if winsound is not None:
            winsound.Beep(frequency, duration_ms)
    except Exception:
        pass


def _play(frequency, duration_ms):
    if not enabled or winsound is None:
        return
    try:
        threading.Thread(
            target=_beep, args=(frequency, duration_ms), daemon=True
        ).start()
    except Exception:
        pass


def play_success():
    """Short pleasant high beep for a recognised command."""
    _play(1000, 80)


def play_ignored():
    """Lower, short tone for an ignored/unrecognised phrase."""
    _play(400, 60)

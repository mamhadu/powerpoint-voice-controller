"""Non-blocking confirmation sounds.

The tones are generated as small WAV clips and played with
winsound.PlaySound, which goes through the normal Windows audio output
(the default speakers or headset, at the system volume). winsound.Beep is
kept only as a fallback: on many laptops it reports success but is silent,
because it uses the legacy "system beep" driver.
"""
import io
import math
import struct
import threading
import wave

import app_log

log = app_log.get(__name__)

try:
    import winsound
except ImportError:  # non-Windows
    winsound = None

# Module-level switch; the GUI sets it from Settings.sound_enabled.
enabled = True

SAMPLE_RATE = 44100
VOLUME = 0.35          # peak amplitude, 0..1
FADE_MS = 8            # fade in/out per note, avoids clicks

# A short rising two-note chime for a recognised command.
# Each note: (frequency Hz, duration ms).
SUCCESS_NOTES = ((880, 70), (1320, 90))

_clips = {}
_clips_lock = threading.Lock()


def set_enabled(value):
    global enabled
    enabled = bool(value)


def make_wav(notes, sample_rate=SAMPLE_RATE, volume=VOLUME):
    """Return WAV bytes (16-bit mono PCM) playing the notes in sequence."""
    frames = bytearray()
    fade = max(1, int(sample_rate * FADE_MS / 1000))
    for frequency, duration_ms in notes:
        count = max(1, int(sample_rate * duration_ms / 1000))
        edge = min(fade, count // 2 or 1)
        for i in range(count):
            envelope = min(1.0, i / edge, (count - 1 - i) / edge)
            sample = volume * envelope * math.sin(
                2 * math.pi * frequency * i / sample_rate)
            frames += struct.pack("<h", int(sample * 32767))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sample_rate)
        out.writeframes(bytes(frames))
    return buffer.getvalue()


def _clip(notes):
    with _clips_lock:
        data = _clips.get(notes)
        if data is None:
            data = _clips[notes] = make_wav(notes)
        return data


def _sound(notes):
    """Play the notes (blocking; runs on a worker thread)."""
    try:
        winsound.PlaySound(
            _clip(notes), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
        return
    except Exception:
        log.debug("_sound failed", exc_info=True)
        pass
    for frequency, duration_ms in notes:   # fallback: legacy beep
        try:
            winsound.Beep(frequency, duration_ms)
        except Exception:
            log.debug("_sound failed", exc_info=True)
            return


def _play(notes):
    if not enabled or winsound is None:
        return
    try:
        threading.Thread(target=_sound, args=(notes,), daemon=True).start()
    except Exception:
        log.debug("_play failed", exc_info=True)
        pass


def play_success():
    """Short rising chime for a recognised command."""
    _play(SUCCESS_NOTES)



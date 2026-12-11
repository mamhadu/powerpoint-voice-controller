import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import power_point_voice_controller as eng  # noqa: E402


def pcm(*samples):
    return struct.pack(f"<{len(samples)}h", *samples)


def test_silence_and_empty():
    assert eng.compute_level(pcm(0, 0, 0, 0)) == 0.0
    assert eng.compute_level(b"") == 0.0


def test_full_scale():
    assert eng.compute_level(pcm(-32768, 0)) == 1.0
    assert eng.compute_level(pcm(32767)) > 0.999


def test_half_scale():
    assert abs(eng.compute_level(pcm(16384, -100)) - 0.5) < 0.001
    assert abs(eng.compute_level(pcm(-16384)) - 0.5) < 0.001


def test_odd_length_ignores_trailing_byte():
    assert abs(eng.compute_level(pcm(16384) + b"\xff") - 0.5) < 0.001
    assert eng.compute_level(b"\xff") == 0.0


def test_memoryview_and_bytearray_input():
    assert abs(eng.compute_level(memoryview(pcm(16384))) - 0.5) < 0.001
    assert abs(eng.compute_level(bytearray(pcm(16384))) - 0.5) < 0.001


def test_smoothing_attack_decay_and_reset():
    eng.reset_audio_level()
    eng.update_audio_level(pcm(32767))
    rise = eng.get_audio_level()
    assert 0.5 < rise < 1.0  # fast attack
    eng.update_audio_level(pcm(0))
    fall = eng.get_audio_level()
    assert fall < rise
    assert rise - fall < 0.5 * rise  # slower decay
    eng.reset_audio_level()
    assert eng.get_audio_level() == 0.0


def test_audio_callback_updates_level_and_queue():
    eng.reset_audio_level()
    eng.clear_audio_queue()
    data = pcm(20000, 0)
    eng.audio_callback(data, 2, None, None)
    assert eng.get_audio_level() > 0.0
    assert eng.audio_queue.get_nowait() == data
    eng.reset_audio_level()


def test_non_ready_state_resets_level():
    eng.reset_audio_level()
    eng.update_audio_level(pcm(32767))
    eng.set_audio_state(eng.AUDIO_NOT_READY)
    assert eng.get_audio_level() == 0.0
    eng.update_audio_level(pcm(32767))
    eng.set_audio_state(eng.AUDIO_NONE)
    assert eng.get_audio_level() == 0.0

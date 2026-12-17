"""Audio latency, device rescans, stream watchdog, reset guard, log lines."""
import queue
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import app_paths  # noqa: E402
import app_reset  # noqa: E402
import power_point_voice_controller as engine  # noqa: E402
from log_capture import QueueWriter  # noqa: E402


# ---------------- log lines ----------------

def test_queue_writer_splits_lines_and_keeps_the_rest():
    q = queue.Queue()
    writer = QueueWriter(q)
    writer.write("[AUDIO] one")
    assert q.empty()
    writer.write("\n[VOICE] two\n[COMMAND] th")
    writer.write("ree\n")
    assert [q.get_nowait() for _ in range(q.qsize())] == [
        "[AUDIO] one", "[VOICE] two", "[COMMAND] three"]
    assert writer.write("") == 0 and not writer.isatty()


def test_queue_writer_never_glues_lines_of_two_threads():
    q = queue.Queue()
    writer = QueueWriter(q)
    barrier = threading.Barrier(8)

    def worker(tag):
        barrier.wait()
        for i in range(300):
            # print() writes the text and the newline separately.
            writer.write(f"[{tag}] message {i}")
            writer.write("\n")

    threads = [threading.Thread(target=worker, args=(f"T{n}",))
               for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    lines = [q.get_nowait() for _ in range(q.qsize())]
    assert len(lines) == 8 * 300
    for line in lines:
        assert line.count("[") == 1, line
        tag, _, rest = line.partition("] message ")
        assert tag.startswith("[T") and rest.isdigit(), line


# ---------------- audio stream ----------------

def test_audio_blocks_are_short(monkeypatch):
    seen = {}

    class FakeStream:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr(engine.sd, "RawInputStream", FakeStream)
    engine.create_audio_stream({"index": 3, "hostapi": "MME"}, 16000)
    assert seen["blocksize"] == 1600            # 0.1 s
    engine.create_audio_stream({"index": 3, "hostapi": "MME"}, 48000)
    assert seen["blocksize"] == 4800
    # A command fires once its partial has not changed for 0.3 s.
    assert (engine.PARTIAL_STABLE_COUNT - 1) * engine.AUDIO_BLOCK_SECONDS == pytest.approx(0.3)


@pytest.fixture
def fake_portaudio(monkeypatch):
    calls = []
    monkeypatch.setattr(engine.sd, "_terminate", lambda: calls.append("terminate"))
    monkeypatch.setattr(engine.sd, "_initialize", lambda: calls.append("initialize"))
    monkeypatch.setattr(engine, "_last_rescan", 0.0)
    monkeypatch.setattr(engine, "_open_streams", 0)
    return calls


def test_rescan_reinitialises_portaudio(fake_portaudio):
    assert engine.rescan_devices() is True
    assert fake_portaudio == ["terminate", "initialize"]
    # Not again within RESCAN_MIN_INTERVAL, unless forced.
    assert engine.rescan_devices() is False
    assert engine.rescan_devices(force=True) is True
    assert fake_portaudio.count("initialize") == 2


def test_rescan_waits_while_a_stream_is_open(fake_portaudio, monkeypatch):
    class FakeStream:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(engine, "create_audio_stream", lambda d, r: FakeStream())
    with engine.open_audio_stream({"index": 1}, 16000):
        assert engine._open_streams == 1
        assert engine.rescan_devices(force=True) is False
    assert engine._open_streams == 0
    assert engine.rescan_devices(force=True) is True
    assert fake_portaudio == ["terminate", "initialize"]


def test_failed_rescan_reinitialises_again(fake_portaudio, monkeypatch):
    def broken():
        fake_portaudio.append("broken")
        raise OSError("PortAudio busy")

    monkeypatch.setattr(engine.sd, "_terminate", broken)
    assert engine.rescan_devices(force=True) is False
    assert fake_portaudio == ["broken", "initialize"]


def test_a_silent_stream_counts_as_lost(monkeypatch):
    class FakeStream:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(engine, "STREAM_STALL_SECONDS", 0.3)
    monkeypatch.setattr(engine, "get_supported_sample_rate", lambda d: 16000)
    monkeypatch.setattr(engine, "create_recognizer", lambda m, r: object())
    monkeypatch.setattr(engine, "create_audio_stream", lambda d, r: FakeStream())
    monkeypatch.setattr(engine, "refresh_device", lambda d: d)
    # The callback never runs: no audio arrives.
    monkeypatch.setattr(engine, "process_audio_queue",
                        lambda _recognizer: engine.time.sleep(0.02))
    engine.stop_event.clear()
    device = {"index": 1, "name": "Headset", "hostapi": "Windows WASAPI"}
    started = engine.time.monotonic()
    assert engine.run_device(device, None) == "device_lost"
    assert 0.25 <= engine.time.monotonic() - started < 3.0


# ---------------- reset guard ----------------

def test_marker_is_written_to_the_apps_folder(tmp_path, monkeypatch):
    folder = tmp_path / app_paths.APP_DIR_NAME
    monkeypatch.setenv("PPVC_DATA_DIR", str(folder))
    app_paths.app_data_dir()
    assert (folder / app_paths.MARKER_FILE).is_file()


def test_stray_override_to_a_work_folder_is_not_wiped(tmp_path, monkeypatch):
    work = tmp_path / "Work"
    work.mkdir()
    (work / "report.docx").write_text("important")
    monkeypatch.setenv("PPVC_DATA_DIR", str(work))
    app_paths.app_data_dir()                       # the app starts with it
    assert not (work / app_paths.MARKER_FILE).exists()
    with pytest.raises(app_reset.ResetError):
        app_reset.reset_all()
    assert (work / "report.docx").read_text() == "important"


def test_override_folder_with_only_app_files_can_be_reset(tmp_path, monkeypatch):
    folder = tmp_path / "custom"
    folder.mkdir()
    (folder / "settings.json").write_text("{}")
    (folder / "models").mkdir()
    (folder / "abc.tmp").write_text("")
    monkeypatch.setenv("PPVC_DATA_DIR", str(folder))
    assert app_paths.is_app_data_folder(folder)
    app_reset.reset_all()
    assert not folder.exists()

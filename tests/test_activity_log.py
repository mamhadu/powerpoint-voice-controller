import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gui_logic as g  # noqa: E402
import settings  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def log():
    return g.ActivityLog(clock=Clock())


def test_recognised_then_command_is_one_matched_record(log):
    created = log.feed_line("[RECOGNIZED] next slide please")
    assert len(created) == 1 and created[0].status == g.ACTIVITY_PENDING
    log.feed_line("[CONTROL] next via COM: ok")
    changed = log.feed_line("[COMMAND] Next slide")
    record = changed[0]
    assert record is created[0]
    assert record.heard == "next slide please"
    assert record.command == "Next slide"
    assert record.status == g.ACTIVITY_MATCHED and record.understood
    assert record.routes == ["next via COM: ok"]
    assert record.result_text() == "Next slide"
    assert len(log) == 1


def test_early_flag(log):
    record = log.feed_line("[RECOGNIZED] next slide (early)")[0]
    assert record.early and record.heard == "next slide"


def test_unmatched_marks_the_record_and_counts_unread(log):
    log.feed_line("[RECOGNIZED] banana phone")
    record = log.mark_unmatched("Banana  phone")
    assert record.status == g.ACTIVITY_UNRECOGNISED
    assert record.result_text() == "Not understood"
    assert len(log) == 1
    assert log.unread_unrecognised == 1
    assert log.unrecognised() == [record]
    log.mark_seen()
    assert log.unread_unrecognised == 0


def test_unmatched_after_the_next_utterance_still_finds_its_record(log):
    # The hook and the log lines travel through different queues.
    log.feed_line("[RECOGNIZED] banana phone")
    log.feed_line("[RECOGNIZED] next slide")
    first = log.records()[0]
    assert first.status == g.ACTIVITY_IGNORED
    assert log.mark_unmatched("banana phone") is first
    assert first.status == g.ACTIVITY_UNRECOGNISED


def test_unmatched_without_log_line_creates_a_record(log):
    record = log.mark_unmatched("hello there")
    assert record.heard == "hello there"
    assert record.status == g.ACTIVITY_UNRECOGNISED


def test_pending_records_expire_as_no_action(log):
    clock = log.clock
    record = log.feed_line("[RECOGNIZED] next slide")[0]
    assert log.expire() == []
    clock.now += g.ActivityLog.PENDING_TIMEOUT
    assert log.expire() == [record]
    assert record.status == g.ACTIVITY_IGNORED
    assert record.result_text() == "No action"


def test_paused_records_say_so(log):
    record = log.feed_line("[RECOGNIZED] next slide", voice_enabled=False)[0]
    log.expire(now=log.clock() + 10)
    assert record.paused and record.result_text() == "Voice paused"


def test_command_noise_lines_are_ignored(log):
    log.feed_line("[RECOGNIZED] save it")
    assert log.feed_line("[COMMAND] Ignoring invalid step: ('x',)") == []
    assert log.feed_line("[COMMAND] Step ('press', 'x') failed: boom") == []
    assert log.records()[0].status == g.ACTIVITY_PENDING


def test_other_lines_and_blank_recognitions(log):
    assert log.feed_line("[INFO] Loading speech recognition model...") == []
    assert log.feed_line("[RECOGNIZED]   ") == []
    assert log.feed_line("[CONTROL] next via keys: ok") == []
    assert len(log) == 0


def test_command_without_recognised_line(log):
    record = log.feed_line("[COMMAND] Next slide")[0]
    assert record.heard == "" and record.status == g.ACTIVITY_MATCHED


def test_max_records_and_ids(log):
    small = g.ActivityLog(clock=Clock(), max_records=3)
    for i in range(5):
        small.feed_line(f"[RECOGNIZED] phrase {i}")
    records = small.records()
    assert [r.heard for r in records] == ["phrase 2", "phrase 3", "phrase 4"]
    assert [r.id for r in records] == [3, 4, 5]
    assert small.get(4).heard == "phrase 3" and small.get(1) is None
    assert small.remove(4) and not small.remove(4)


def test_clear(log):
    log.feed_line("[RECOGNIZED] x")
    log.mark_unmatched("x")
    log.clear()
    assert len(log) == 0 and log.unread_unrecognised == 0


def test_stamp_format(log):
    record = log.feed_line("[RECOGNIZED] x")[0]
    assert len(record.stamp) == 8 and record.stamp.count(":") == 2


@pytest.mark.parametrize("line, tag", [
    ("[RECOGNIZED] next slide", "recognized"),
    ("[RECOGNIZED] next slide (early)", "recognized_early"),
    ("[COMMAND] Next slide", "command"),
    ("[ERROR] boom", "error"),
    ("[INFO] hello", "info"),
])
def test_log_tag(line, tag):
    assert g.log_tag(line) == tag


@pytest.mark.parametrize("args, state", [
    ((False, g.STATE_READY, True), g.APP_STOPPED),
    ((False, g.STATE_NONE, True, True), g.APP_MODEL_MISSING),
    ((False, g.STATE_NONE, True, False, True), g.APP_STARTING),
    ((True, g.STATE_READY, True), g.APP_LISTENING),
    ((True, g.STATE_READY, False), g.APP_PAUSED),
    ((True, g.STATE_NOT_READY, True), g.APP_NOT_READY),
    ((True, g.STATE_NONE, True), g.APP_NO_DEVICE),
])
def test_app_state(args, state):
    assert g.app_state(*args) == state
    assert g.app_state_text(state)


def test_new_settings_defaults_and_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("PPVC_DATA_DIR", str(tmp_path))
    s = settings.load()
    assert s.onboarding_done is False and s.show_notes is True
    assert s.overlay_position == "top-right"
    (tmp_path / "settings.json").write_text(
        '{"overlay_position": "middle", "onboarding_done": true}',
        encoding="utf-8")
    s = settings.load()
    assert s.overlay_position == "top-right" and s.onboarding_done is True
    (tmp_path / "settings.json").write_text(
        '{"overlay_position": "bottom-left"}', encoding="utf-8")
    assert settings.load().overlay_position == "bottom-left"

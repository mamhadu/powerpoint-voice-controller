import pytest

import gui_logic as g
import settings
from engine_events import CommandRan, Heard, Routed, Unmatched


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def log():
    return g.ActivityLog(clock=Clock())


def test_heard_then_command_is_one_matched_record(log):
    created = log.feed(Heard("next slide please"))
    assert len(created) == 1 and created[0].status == g.ACTIVITY_PENDING
    log.feed(Routed("next", "COM", True))
    changed = log.feed(CommandRan("Next slide"))
    record = changed[0]
    assert record is created[0]
    assert record.heard == "next slide please"
    assert record.command == "Next slide" and record.understood
    assert record.status == g.ACTIVITY_MATCHED
    assert record.routes == ["next via COM: ok"]
    assert len(log) == 1


def test_route_text_includes_the_reason(log):
    log.feed(Heard("next slide"))
    record = log.feed(Routed("next", "keys", False, "PowerPoint is not in front"))[0]
    assert record.routes == ["next via keys: not done (PowerPoint is not in front)"]


def test_early_flag(log):
    record = log.feed(Heard("next slide", early=True))[0]
    assert record.early and record.heard == "next slide"


def test_unmatched_marks_the_record_and_counts_unread(log):
    log.feed(Heard("banana phone"))
    record = log.feed(Unmatched("banana  phone"))[0]
    assert record.status == g.ACTIVITY_UNRECOGNISED
    assert len(log) == 1
    assert log.unread_unrecognised == 1
    assert log.unrecognised() == [record]
    log.mark_seen()
    assert log.unread_unrecognised == 0


def test_unmatched_after_its_record_expired_still_finds_it(log):
    log.feed(Heard("banana phone"))
    log.expire(now=log.clock() + 10)
    first = log.records()[0]
    assert first.status == g.ACTIVITY_IGNORED
    assert log.mark_unmatched("banana phone") is first
    assert first.status == g.ACTIVITY_UNRECOGNISED


def test_unmatched_without_heard_creates_a_record(log):
    record = log.mark_unmatched("hello there")
    assert record.heard == "hello there"
    assert record.status == g.ACTIVITY_UNRECOGNISED


def test_next_utterance_closes_the_previous_one(log):
    first = log.feed(Heard("save it"))[0]
    changed = log.feed(Heard("next slide"))
    assert changed[0] is first and first.note == "No action"
    assert changed[1].heard == "next slide"


def test_pending_records_expire_as_no_action(log):
    clock = log.clock
    record = log.feed(Heard("next slide"))[0]
    assert log.expire() == []
    clock.now += g.ActivityLog.PENDING_TIMEOUT
    assert log.expire() == [record]
    assert record.status == g.ACTIVITY_IGNORED and record.note == "No action"


def test_paused_records_say_so(log):
    record = log.feed(Heard("next slide"), voice_enabled=False)[0]
    log.expire(now=log.clock() + 10)
    assert record.paused and record.note == "Voice paused"


def test_blank_heard_and_route_without_record(log):
    assert log.feed(Heard("   ")) == []
    assert log.feed(Routed("next", "keys", True)) == []
    assert log.feed(object()) == []
    assert len(log) == 0


def test_command_without_heard(log):
    record = log.feed(CommandRan("Next slide"))[0]
    assert record.heard == "" and record.status == g.ACTIVITY_MATCHED


def test_max_records_and_ids(log):
    small = g.ActivityLog(clock=Clock(), max_records=3)
    for i in range(5):
        small.feed(Heard(f"phrase {i}"))
    records = small.records()
    assert [r.heard for r in records] == ["phrase 2", "phrase 3", "phrase 4"]
    assert [r.id for r in records] == [3, 4, 5]
    assert small.get(4).heard == "phrase 3" and small.get(1) is None
    assert small.remove(4) and not small.remove(4)


def test_clear(log):
    log.feed(Heard("x"))
    log.feed(Unmatched("x"))
    log.clear()
    assert len(log) == 0 and log.unread_unrecognised == 0


def test_stamp_format(log):
    record = log.feed(Heard("x"))[0]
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

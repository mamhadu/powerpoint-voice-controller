"""Engine events reach the window in order and build the Activity feed."""
import gui_logic as g
import power_point_voice_controller as engine
from engine_events import CommandRan, Heard, Routed, Unmatched


def deliver(app, *events):
    """Hand EVENTS to the App as the engine would, then run the queue."""
    for event in events:
        app.on_engine_event(event)
    app._drain_ui_queue()


def collect(app, *names):
    seen = []
    for name in names:
        app.subscribe(name, lambda payload, n=name: seen.append((n, payload)))
    return seen


def test_app_listens_to_the_engine(app):
    assert engine.on_event == app.on_engine_event


def test_a_command_becomes_one_matched_record(app, monkeypatch):
    chimes = []
    monkeypatch.setattr("feedback.play_success", lambda: chimes.append(1))
    seen = collect(app, "heard", "command")

    deliver(app, Heard("next slide please"), Routed("next", "keys", True),
            CommandRan("Next slide"))

    [record] = app.activity.records
    assert record.heard == "next slide please"
    assert record.status == g.ACTIVITY_MATCHED
    assert record.command == "Next slide"
    assert record.routes == ["next via keys: ok"]
    assert ("heard", "next slide please") in seen
    assert [p["name"] for n, p in seen if n == "command"] == ["Next slide"]
    assert app.activity.last_heard == "next slide please"
    assert chimes == [1]


def test_an_unmatched_phrase_is_counted_and_remembered(app):
    seen = collect(app, "unrecognised")

    deliver(app, Heard("banana phone"), Unmatched("banana phone"))

    [record] = app.activity.records
    assert record.status == g.ACTIVITY_UNRECOGNISED
    assert app.activity.unrecognised_count == 1
    assert seen == [("unrecognised", 1)]
    assert ("banana phone", 1) in app.activity.misheard.items()


def test_log_lines_no_longer_build_the_feed(app):
    app.activity.add_log_line("[RECOGNIZED] next slide")
    app.activity.add_log_line("[COMMAND] Next slide")
    assert app.activity.records == []
    assert [entry.tag for entry in app.activity.log_lines][-2:] == ["recognized", "command"]

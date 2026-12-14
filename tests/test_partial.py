import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import power_point_voice_controller as engine  # noqa: E402
import vocabulary  # noqa: E402


class FakeRecognizer:
    """Scripted stand-in for vosk.KaldiRecognizer.

    Each audio chunk consumes one event: ("partial", text) makes
    AcceptWaveform return False with that partial; ("final", text) makes it
    return True with that final result.
    """

    def __init__(self, events):
        self.events = list(events)
        self.current = ("partial", "")
        self.grammars = []
        self.grammar_threads = []
        self.resets = 0

    def AcceptWaveform(self, data):
        self.current = self.events.pop(0)
        return self.current[0] == "final"

    def Result(self):
        return json.dumps({"text": self.current[1]})

    def PartialResult(self):
        return json.dumps({"partial": self.current[1]})

    def SetGrammar(self, grammar_json):
        self.grammars.append(json.loads(grammar_json))
        self.grammar_threads.append(threading.current_thread())

    def Reset(self):
        self.resets += 1


@pytest.fixture
def run(monkeypatch):
    executed = []
    monkeypatch.setattr(engine, "execute_command", executed.append)
    monkeypatch.setattr(engine, "USE_GRAMMAR", True)
    monkeypatch.setattr(engine, "USE_PARTIAL_RESULTS", True)
    monkeypatch.setattr(engine, "PARTIAL_STABLE_COUNT", 2)
    engine.recognition_enabled.set()
    engine._grammar_dirty.clear()
    engine.clear_audio_queue()

    def feed(events, recognizer=None):
        recognizer = recognizer or FakeRecognizer(events)
        for _ in events:
            engine.audio_queue.put_nowait(b"\x00\x00" * 10)
            engine.process_audio_queue(recognizer)
        return recognizer

    feed.executed = executed
    yield feed
    engine.clear_audio_queue()
    engine._grammar_dirty.clear()


def test_final_result_executes(run, capsys):
    run([("partial", "previous"), ("final", "previous slide")])
    assert run.executed == ["previous slide"]
    assert "[RECOGNIZED] previous slide" in capsys.readouterr().out


def test_unk_only_result_is_silence(run, capsys, monkeypatch):
    unmatched = []
    monkeypatch.setattr(engine, "on_unmatched", unmatched.append)
    run([("partial", "[unk]"), ("final", "[unk]"), ("final", "[unk] [unk]")])
    assert run.executed == []
    assert unmatched == []
    assert "[RECOGNIZED]" not in capsys.readouterr().out


def test_unk_tokens_are_stripped_from_mixed_results(run):
    run([("final", "[unk] next slide [unk]")])
    assert run.executed == ["next slide"]


def test_stable_partial_fires_early_without_double_execution(run, capsys):
    run([
        ("partial", "next"),
        ("partial", "next slide"),
        ("partial", "next slide"),     # stable -> fires here
        ("partial", "next slide"),
        ("final", "next slide"),       # same utterance: not executed again
    ])
    assert run.executed == ["next slide"]
    out = capsys.readouterr().out
    assert "[RECOGNIZED] next slide (early)" in out
    assert out.count("[RECOGNIZED]") == 1


def test_early_fire_happens_before_final(run):
    run([("partial", "next slide"), ("partial", "next slide")])
    assert run.executed == ["next slide"]


def test_unstable_partial_does_not_fire(run):
    run([("partial", "next slide")])
    assert run.executed == []


def test_next_utterance_works_after_early_fire(run):
    recognizer = FakeRecognizer([])
    events = [
        ("partial", "next slide"), ("partial", "next slide"),
        ("final", "next slide"),
        ("partial", "previous slide"), ("partial", "previous slide"),
        ("final", "previous slide"),
    ]
    recognizer.events = list(events)
    run(events, recognizer)
    assert run.executed == ["next slide", "previous slide"]


def test_slide_number_waits_for_final_result(run):
    run([
        ("partial", "go to slide"),
        ("partial", "go to slide twenty"),
        ("partial", "go to slide twenty"),
        ("partial", "go to slide twenty"),
        ("partial", "go to slide twenty two"),
        ("final", "go to slide twenty two"),
    ])
    assert run.executed == ["go to slide twenty two"]


def test_unmatched_partial_is_not_executed(run):
    run([("partial", "hello there"), ("partial", "hello there"),
         ("final", "hello there")])
    assert run.executed == ["hello there"]  # final still reported normally


def test_partials_disabled(run, monkeypatch):
    monkeypatch.setattr(engine, "USE_PARTIAL_RESULTS", False)
    run([("partial", "next slide"), ("partial", "next slide"),
         ("final", "next slide")])
    assert run.executed == ["next slide"]


@pytest.mark.parametrize(
    "match, expected",
    [
        (None, False),
        (("Next slide", (("press", "right"),)), True),
        (("Next slide", (("action", "next", None),)), True),
        (("Go to slide 2", (("action", "goto", 2),)), False),
        (("Go to Intro", (("action", "goto_title", "intro"),)), False),
        (("Go to slide 2", (("type", "2"), ("press", "enter"))), False),
        (("Broken", None), False),
    ],
)
def test_is_early_command(match, expected):
    assert engine.is_early_command(match) is expected


def test_vocabulary_change_applies_grammar_on_recognition_thread(run):
    recognizer = FakeRecognizer([])
    provider = lambda: ["Quarterly Roadmap"]  # noqa: E731

    def change_from_other_thread():
        vocabulary.register_provider(provider)

    worker = threading.Thread(target=change_from_other_thread)
    worker.start()
    worker.join()

    try:
        # Not applied from the other thread itself.
        assert recognizer.grammars == []
        assert engine._grammar_dirty.is_set()

        recognizer.events = [("partial", "")]
        run([("partial", "")], recognizer)
    finally:
        vocabulary.unregister_provider(provider)

    assert len(recognizer.grammars) == 1
    assert "quarterly roadmap" in recognizer.grammars[0]
    assert recognizer.grammar_threads == [threading.current_thread()]
    assert recognizer.resets == 1


def test_grammar_waits_until_utterance_ends(run):
    recognizer = FakeRecognizer([])
    events = [("partial", "previous"), ("partial", "previous slide"),
              ("final", "previous slide"), ("partial", "")]
    recognizer.events = list(events)

    engine.audio_queue.put_nowait(b"\x00\x00")
    engine.process_audio_queue(recognizer)  # utterance in progress
    engine._grammar_dirty.set()

    for _ in events[1:]:
        engine.audio_queue.put_nowait(b"\x00\x00")
        engine.process_audio_queue(recognizer)
        if recognizer.grammars:
            break

    # Applied only after the final result, before the next chunk.
    assert run.executed == ["previous slide"]
    assert len(recognizer.grammars) == 1
    assert not engine._grammar_dirty.is_set()


def test_grammar_disabled_never_sets_grammar(run, monkeypatch):
    monkeypatch.setattr(engine, "USE_GRAMMAR", False)
    engine._grammar_dirty.set()
    recognizer = run([("final", "next slide")])
    assert recognizer.grammars == []


def test_create_recognizer_passes_grammar(monkeypatch):
    calls = []
    monkeypatch.setattr(engine, "KaldiRecognizer",
                        lambda *args: calls.append(args) or object())
    monkeypatch.setattr(engine, "USE_GRAMMAR", True)
    engine._grammar_dirty.set()
    engine.create_recognizer("model", 16000)
    assert len(calls) == 1
    model, rate, grammar_json = calls[0]
    assert "[unk]" in json.loads(grammar_json)
    assert not engine._grammar_dirty.is_set()

    calls.clear()
    monkeypatch.setattr(engine, "USE_GRAMMAR", False)
    engine.create_recognizer("model", 16000)
    assert calls == [("model", 16000)]

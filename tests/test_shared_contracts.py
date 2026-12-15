import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import actions  # noqa: E402
import vocabulary  # noqa: E402


def test_step_validation():
    assert actions.is_valid_step(actions.action(actions.GOTO, 5))
    assert actions.is_valid_step(actions.press("right"))
    assert actions.is_valid_step(actions.hotkey("ctrl", "s"))
    assert actions.is_valid_step(actions.type_text("12"))
    assert not actions.is_valid_step(("action", "dance", None))
    assert not actions.is_valid_step(("hotkey", ()))
    assert not actions.is_valid_step(())


def test_vocabulary_providers_and_listeners():
    calls = []
    vocabulary.add_listener(lambda: calls.append(1))
    provider = lambda: ["Pricing", "pricing", " Roadmap "]  # noqa: E731
    vocabulary.register_provider(provider)
    assert "pricing" in vocabulary.extra_phrases()
    assert vocabulary.extra_phrases().count("pricing") == 1
    assert "roadmap" in vocabulary.extra_phrases()
    vocabulary.unregister_provider(provider)
    assert "pricing" not in vocabulary.extra_phrases()
    assert len(calls) >= 2

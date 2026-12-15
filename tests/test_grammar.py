import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import grammar  # noqa: E402
import power_point_voice_controller as engine  # noqa: E402
import vocabulary  # noqa: E402


def _words(entries):
    return {word for entry in entries for word in entry.split()}


def test_contains_builtin_command_phrases_and_words():
    entries = grammar.build_grammar()
    for phrase in engine.command_choices():
        assert phrase in entries
    words = _words(entries)
    for word in ("next", "previous", "slide", "black", "screen", "resume",
                 "presentation", "beginning", "white", "back", "go", "to"):
        assert word in words


def test_contains_filler_words_but_not_mishearing_variants():
    words = _words(grammar.build_grammar())
    assert "please" in words
    assert "slide" in words
    # WORD_ALIASES variants of "slide" must not be offered to the decoder.
    assert "life" not in words
    assert "flight" not in words


def test_contains_number_words_and_homophones():
    words = _words(grammar.build_grammar())
    for word in ("zero", "one", "nine", "ten", "nineteen", "twenty",
                 "ninety", "hundred", "too", "for", "won", "ate"):
        assert word in words


def test_unk_is_present_once_and_last():
    entries = grammar.build_grammar()
    assert entries[-1] == "[unk]"
    assert entries.count("[unk]") == 1


def test_extra_and_vocabulary_phrases_are_included():
    provider = lambda: ["Quarterly Roadmap", "Q3 Results"]  # noqa: E731
    vocabulary.register_provider(provider)
    try:
        entries = grammar.build_grammar(extra=["Team Intro"])
    finally:
        vocabulary.unregister_provider(provider)

    assert "quarterly roadmap" in entries
    assert "team intro" in entries
    # A phrase with an invalid word is not listed whole, valid words are kept.
    assert "q3 results" not in entries
    assert "results" in entries
    assert "q3" not in _words(entries)


def test_invalid_words_are_filtered():
    entries = grammar.build_grammar(extra=["café", "3d", "rock'n'roll", "x-ray"])
    words = _words(entries) - {"[unk]"}
    assert "café" in words          # accented letters are real words (pt-PT)
    assert "3d" not in words
    assert "rock'n'roll" in words
    assert "x" in words and "ray" in words
    assert all(grammar.is_valid_word(word) for word in words)


def test_no_duplicates_and_json_round_trip():
    entries = grammar.build_grammar(extra=["next slide", "Next  Slide"])
    assert len(entries) == len(set(entries))
    assert json.loads(grammar.grammar_json()) == grammar.build_grammar()

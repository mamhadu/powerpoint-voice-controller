import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from power_point_voice_controller import match_command  # noqa: E402


@pytest.mark.parametrize(
    "text, expected",
    [
        ("next slide", "Next slide"),
        ("next slide please", "Next slide"),
        ("okay next slide", "Next slide"),
        ("next life", "Next slide"),
        ("next flight", "Next slide"),
        ("next slides", "Next slide"),
        ("previous slide", "Previous slide"),
        ("previous life", "Previous slide"),
        ("previous night", "Previous slide"),
        ("go to the beginning", "Go to beginning"),
        ("go to beginnings", "Go to beginning"),
        ("end presentation", "End presentation"),
        ("stop presentation", "End presentation"),
        ("first slide", "First slide"),
        ("the last slide", "Last slide"),
        ("black screen", "Black screen"),
        ("blank screen", "Black screen"),
        ("resume", "Resume"),
        ("start presentation", "Start presentation"),
        ("white screen", "White screen"),
        ("whites screen", "White screen"),
        ("white screen please", "White screen"),
        ("go back", "Go back"),
        ("go back please", "Go back"),
        ("go to the last slide", "Last slide"),
        ("go to the roadmap slide", 'Go to slide "roadmap"'),
    ],
)
def test_commands_are_recognised(text, expected):
    assert match_command(text)[0] == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "next",
        "slide",
        "stop",
        "presentation",
        "next time",
        "previous page",
        "end of the day",
        "go to the store",
        "that's life",
        "i like the next idea",
        "let's go to the next slide in a minute",
        "start",
        "black",
        "screen",
        "the black cat",
        "i will resume the work later",
        "last",
        "first",
        "white",
        "go",
        "back",
        "go back to work tomorrow",
        "go to bed",
        "the white house",
    ],
)
def test_unrelated_speech_is_ignored(text):
    assert match_command(text) is None

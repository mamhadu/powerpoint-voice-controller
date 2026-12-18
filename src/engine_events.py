"""What the recognition engine reports to the window, as typed events.

The engine calls its ``on_event`` listener with one of these, in order, on
its own thread (the window only queues them). The printed log lines stay,
for people; the window builds the Activity feed from these events, so it
never has to parse text.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Heard:
    """A phrase was recognised (EARLY: from a stable partial result,
    before the speaker finished)."""
    text: str
    early: bool = False


@dataclass(frozen=True)
class Routed:
    """How one action was sent to PowerPoint and whether it worked."""
    action: str            # e.g. "next" or "goto 3"
    route: str             # e.g. "slideshow (COM)" or "keys"
    done: bool
    reason: str = ""

    def describe(self):
        result = "ok" if self.done else "not done"
        suffix = f" ({self.reason})" if self.reason else ""
        return f"{self.action} via {self.route}: {result}{suffix}"


@dataclass(frozen=True)
class CommandRan:
    """The command NAME ran (at least one of its steps worked)."""
    name: str


@dataclass(frozen=True)
class Unmatched:
    """No command matches TEXT (lower-case, trimmed)."""
    text: str


EngineEvent = Heard | Routed | CommandRan | Unmatched

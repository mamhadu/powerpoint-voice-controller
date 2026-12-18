"""The Activity feed (one record per utterance) and the engine log."""
import collections
import datetime

import engine_events
import gui_logic

LOG_MAX_LINES = 5000

LogEntry = collections.namedtuple("LogEntry", "stamp text tag")


class Activity:
    """Records built from the engine's events, the phrases it did not
    understand (misheard) and the raw engine log lines.

    Emits "activity", "activity_cleared", "unrecognised", "heard", "log"
    and "log_cleared"."""

    def __init__(self, app):
        self.app = app
        self.feed = gui_logic.ActivityLog()
        self.misheard = gui_logic.MisheardLog()
        self.log_lines = collections.deque(maxlen=LOG_MAX_LINES)
        self.last_heard = ""

    # -------- feed --------

    @property
    def records(self):
        """Utterance records (gui_logic.ActivityRecord), oldest first."""
        return self.feed.records()

    @property
    def unrecognised_count(self):
        """Unread "not understood" utterances (badge on Activity)."""
        return self.feed.unread_unrecognised

    def on_engine_event(self, event, voice_enabled):
        """Add one engine_events event to the feed."""
        emit = self.app.emit
        if isinstance(event, engine_events.Heard):
            self.last_heard = event.text
            emit("heard", event.text)
        elif isinstance(event, engine_events.Unmatched):
            self.misheard.add(event.text)
        for record in self.feed.feed(event, voice_enabled):
            emit("activity", record)
        if isinstance(event, engine_events.Unmatched):
            emit("unrecognised", self.unrecognised_count)

    def expire(self):
        """Close records that waited too long for a command (poll loop)."""
        for record in self.feed.expire():
            self.app.emit("activity", record)

    def mark_seen(self):
        if self.feed.unread_unrecognised:
            self.feed.mark_seen()
            self.app.emit("unrecognised", 0)

    def clear(self):
        self.feed.clear()
        self.misheard.clear()
        self.app.emit("activity_cleared", None)
        self.app.emit("unrecognised", 0)

    # -------- engine log --------

    def add_log_line(self, line):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        entry = LogEntry(stamp, line, gui_logic.log_tag(line))
        self.log_lines.append(entry)
        self.app.emit("log", entry)

    def clear_log(self):
        self.log_lines.clear()
        self.app.emit("log_cleared", None)

    def save_log(self, path):
        """Write the log to PATH. Returns PATH."""
        with open(path, "w", encoding="utf-8") as handle:
            for entry in self.log_lines:
                handle.write(f"{entry.stamp}  {entry.text}\n")
        return path

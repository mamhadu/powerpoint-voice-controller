"""Entry point of the windowed app (used by scripts/build.ps1).

Redirects stdout/stderr into a queue before the engine prints anything (a
windowed exe has no console, so sys.stdout may be None), then runs the
Windows 11 style UI from the ui package. The App controller reads the queue
to fill the activity feed and the engine log.
"""
import queue
import sys

log_queue = queue.Queue()


class QueueWriter:
    def __init__(self):
        self._buffer = ""

    def write(self, text):
        if not text:
            return 0
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            log_queue.put(line)
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False


sys.stdout = QueueWriter()
sys.stderr = QueueWriter()

# The engine registers the alias target validator when it is imported, so
# it is imported (by ui.app) before anything uses user_aliases.
from ui import app as ui_app  # noqa: E402


def main():
    ui_app.run(log_queue)


if __name__ == "__main__":
    main()

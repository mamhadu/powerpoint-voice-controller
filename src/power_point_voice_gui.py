"""Entry point of the windowed app (used by scripts/build.ps1).

Redirects stdout/stderr into a queue before the engine prints anything (a
windowed exe has no console, so sys.stdout may be None), then runs the
Windows 11 style UI from the ui package. The App controller reads the queue
to fill the activity feed and the engine log.
"""
import logging
import queue
import sys

import app_log
import settings
from log_capture import QueueWriter

log_queue = queue.Queue()

sys.stdout = QueueWriter(log_queue, app_log.get("console"))
sys.stderr = QueueWriter(log_queue, app_log.get("console"), logging.WARNING)
# The diagnostics log can be turned off in Settings (diagnostics_log).
app_log.set_enabled(settings.load().diagnostics_log)

# The engine registers the alias target validator when it is imported, so
# it is imported (by ui.app) before anything uses user_aliases.
from ui import app as ui_app


def main():
    ui_app.run(log_queue)


if __name__ == "__main__":
    main()

"""Line-based capture of stdout/stderr into a queue (thread-safe).

The engine, the PowerPoint worker, the hotkey hook and the UI all print from
their own threads, and print() writes the text and the newline separately.
Each thread therefore keeps its own unfinished line, so text from two
threads is never glued into one line (the activity feed classifies lines by
their "[TAG]" prefix).
"""
import logging
import threading


class QueueWriter:
    """File-like object that puts every complete line on QUEUE (and, with
    LOGGER, also writes it to the diagnostics log at LEVEL)."""

    def __init__(self, line_queue, logger=None, level=logging.INFO):
        self._queue = line_queue
        self._local = threading.local()
        self._logger = logger
        self._level = level

    def write(self, text):
        if not text:
            return 0
        buffer = getattr(self._local, "buffer", "") + str(text)
        *lines, buffer = buffer.split("\n")
        self._local.buffer = buffer
        for line in lines:
            self._queue.put(line)      # queue.Queue is thread-safe
            if self._logger is not None and line.strip():
                self._logger.log(self._level, "%s", line)
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False

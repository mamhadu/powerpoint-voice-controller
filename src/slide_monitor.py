"""Background polling of the slideshow state (slide number, notes, ...).

``powerpoint.state()`` talks to PowerPoint over COM and can block for up to
about two seconds, so it must never run on the Tk thread. SlideMonitor polls
it on its own daemon thread and hands each *changed* state to ``on_state``
(called on the monitor thread: the GUI only queues it for the Tk thread).
"""
import threading

import app_log
import gui_logic

log = app_log.get(__name__)


class SlideMonitor:
    def __init__(self, read_state, on_state, interval=1.0):
        """read_state() -> dict | None; on_state(state, forced) where
        ``forced`` is True for a reading requested with :meth:`poke`."""
        self._read_state = read_state
        self._on_state = on_state
        self.interval = interval
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="SlideMonitor", daemon=True
        )
        self._thread.start()

    def poke(self):
        """Read again now and report the result even if it did not change."""
        self._wake.set()

    def stop(self, timeout=1.0):
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)

    def is_alive(self):
        return self._thread is not None and self._thread.is_alive()

    def _read(self):
        try:
            return gui_logic.normalize_slide_state(self._read_state())
        except Exception:
            log.debug("SlideMonitor._read failed", exc_info=True)
            return None

    def _run(self):
        last = object()  # never equal to a reading: report the first one

        while not self._stop.is_set():
            forced = self._wake.is_set()
            self._wake.clear()
            state = self._read()

            if self._stop.is_set():
                break

            if forced or state != last:
                last = state
                try:
                    self._on_state(state, forced)
                except Exception as exc:
                    log.warning("SlideMonitor._run failed", exc_info=True)
                    print(f"[ERROR] Slide state listener failed: {exc}")

            self._wake.wait(self.interval)

"""A tiny synchronous event bus (pure, no Tk).

The App controller owns one bus. It is only used on the Tk thread: worker
threads never call emit() directly, they post to the App's queue and the
App emits from its poll loop.

    bus = EventBus()
    token = bus.subscribe("state", callback)    # callback(payload)
    bus.emit("state", "listening")              # callbacks in subscribe order
    bus.unsubscribe(token)                      # or bus.unsubscribe("state", callback)
"""
import app_log

log = app_log.get(__name__)


class Subscription:
    """Handle returned by subscribe(); call .cancel() to unsubscribe."""

    __slots__ = ("active", "bus", "callback", "event")

    def __init__(self, bus, event, callback):
        self.bus = bus
        self.event = event
        self.callback = callback
        self.active = True

    def cancel(self):
        self.bus.unsubscribe(self)


class EventBus:
    def __init__(self, on_error=None):
        """ON_ERROR(event, exc) is called when a listener raises (the other
        listeners still run); by default the error is printed."""
        self._listeners = {}
        self._on_error = on_error

    def subscribe(self, event, callback):
        if not callable(callback):
            raise TypeError("callback must be callable")
        sub = Subscription(self, event, callback)
        self._listeners.setdefault(event, []).append(sub)
        return sub

    def unsubscribe(self, event_or_sub, callback=None):
        """unsubscribe(subscription) or unsubscribe(event, callback).

        Returns True when something was removed. Safe during emit().
        """
        if isinstance(event_or_sub, Subscription):
            sub = event_or_sub
            subs = self._listeners.get(sub.event, [])
            if sub in subs:
                sub.active = False
                # Replace the list, so an emit() in progress is not affected.
                self._listeners[sub.event] = [s for s in subs if s is not sub]
                return True
            return False

        subs = self._listeners.get(event_or_sub, [])
        keep = [s for s in subs if s.callback != callback]
        if len(keep) == len(subs):
            return False
        for s in subs:
            if s.callback == callback:
                s.active = False
        self._listeners[event_or_sub] = keep
        return True

    def emit(self, event, payload=None):
        """Call every listener of EVENT with PAYLOAD, in subscribe order.

        Listeners removed during the emit are skipped; listeners added during
        the emit are first called for the next emit. Returns the number of
        listeners called.
        """
        called = 0
        for sub in list(self._listeners.get(event, ())):
            if not sub.active:
                continue
            called += 1
            try:
                sub.callback(payload)
            except Exception as exc:  # a faulty page must not break others
                log.warning("EventBus.emit failed", exc_info=True)
                if self._on_error is not None:
                    self._on_error(event, exc)
                else:
                    print(f"[ERROR] Listener for '{event}' failed: {exc}")
        return called

    def listener_count(self, event):
        return len(self._listeners.get(event, ()))

    def clear(self):
        for subs in self._listeners.values():
            for sub in subs:
                sub.active = False
        self._listeners.clear()

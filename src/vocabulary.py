"""Registry of extra phrases the speech recogniser should be able to hear.

The recogniser runs with a restricted grammar (only the words the app can act
on). Modules that add phrases at runtime - slide titles read from PowerPoint,
user aliases, custom commands - register a *provider* here, and call
``changed()`` when their phrases change so the grammar is rebuilt.
"""
import threading

import app_log

log = app_log.get(__name__)

_lock = threading.Lock()
_providers = []
_listeners = []


def register_provider(provider):
    """Register a callable returning an iterable of phrases (str)."""
    with _lock:
        if provider not in _providers:
            _providers.append(provider)
    changed()


def unregister_provider(provider):
    with _lock:
        if provider in _providers:
            _providers.remove(provider)
    changed()


def extra_phrases():
    """Return all phrases from all providers (lower-case, deduplicated)."""
    with _lock:
        providers = list(_providers)

    seen = []
    for provider in providers:
        try:
            for phrase in provider() or ():
                phrase = str(phrase).strip().lower()
                if phrase and phrase not in seen:
                    seen.append(phrase)
        except Exception:
            log.debug("extra_phrases failed", exc_info=True)
            continue
    return seen


def add_listener(listener):
    """Register a no-argument callable invoked after any change."""
    with _lock:
        if listener not in _listeners:
            _listeners.append(listener)


def remove_listener(listener):
    with _lock:
        if listener in _listeners:
            _listeners.remove(listener)


def changed():
    """Notify listeners that the set of phrases may have changed."""
    with _lock:
        listeners = list(_listeners)
    for listener in listeners:
        try:
            listener()
        except Exception:
            log.debug("changed failed", exc_info=True)
            continue

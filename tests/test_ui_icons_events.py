import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from ui import icons  # noqa: E402
from ui.events import EventBus  # noqa: E402

REQUIRED_ICONS = (
    "home", "commands", "activity", "settings", "mic", "mic_off", "bluetooth",
    "play", "pause", "check", "warning", "error", "info", "next", "previous",
    "search", "add", "edit", "delete", "map", "download", "keyboard", "slide",
    "document",
)


# ------------------------------------------------------------ icons

def test_required_icons_exist_with_private_use_glyphs():
    for name in REQUIRED_ICONS:
        glyph = icons.glyph(name)
        assert len(glyph) == 1, name
        assert 0xE000 <= ord(glyph) <= 0xF8FF, name
        assert icons.fallback(name), name


def test_every_icon_has_a_glyph_and_a_text_fallback():
    for name, (glyph, text) in icons.ICONS.items():
        assert len(glyph) == 1 and 0xE000 <= ord(glyph) <= 0xF8FF, name
        assert text.strip(), name


def test_unknown_icon():
    assert icons.glyph("nope") == ""
    assert icons.fallback("some_thing") == "Some Thing"


def test_pick_font_prefers_fluent_then_mdl2():
    assert icons.pick_font(["Arial", "Segoe MDL2 Assets",
                            "Segoe Fluent Icons"]) == "Segoe Fluent Icons"
    assert icons.pick_font(["Segoe MDL2 Assets"]) == "Segoe MDL2 Assets"
    assert icons.pick_font(["Arial"]) is None
    assert icons.pick_font(None) is None


def test_text_for_falls_back_without_icon_font(monkeypatch):
    class FakeWidget:
        tk = "fake-interp"

    monkeypatch.setattr(icons, "_cached_family", {"fake-interp": None})
    assert icons.text_for(FakeWidget(), "mic") == "Mic"
    monkeypatch.setattr(icons, "_cached_family",
                        {"fake-interp": "Segoe Fluent Icons"})
    assert icons.text_for(FakeWidget(), "mic") == icons.glyph("mic")


def test_icon_source_uses_escapes_not_raw_private_use_characters():
    # Raw PUA characters are invisible in editors and reviews.
    text = (ROOT / "src" / "ui" / "icons.py").read_text(encoding="utf-8")
    assert not any(0xE000 <= ord(ch) <= 0xF8FF for ch in text)


# ------------------------------------------------------------ event bus

def test_emit_calls_listeners_in_subscribe_order_with_payload():
    bus = EventBus()
    calls = []
    bus.subscribe("state", lambda p: calls.append(("a", p)))
    bus.subscribe("state", lambda p: calls.append(("b", p)))
    bus.subscribe("other", lambda p: calls.append(("c", p)))
    assert bus.emit("state", "listening") == 2
    assert calls == [("a", "listening"), ("b", "listening")]
    assert bus.emit("nobody") == 0


def test_unsubscribe_by_handle_and_by_callback():
    bus = EventBus()
    calls = []

    def one(p):
        calls.append(1)

    def two(p):
        calls.append(2)

    sub = bus.subscribe("x", one)
    bus.subscribe("x", two)
    sub.cancel()
    bus.emit("x")
    assert calls == [2]
    assert bus.unsubscribe("x", two) is True
    assert bus.unsubscribe("x", two) is False
    assert bus.unsubscribe(sub) is False
    bus.emit("x")
    assert calls == [2]
    assert bus.listener_count("x") == 0


def test_unsubscribe_during_emit_skips_the_removed_listener():
    bus = EventBus()
    calls = []
    later = []

    def first(p):
        calls.append("first")
        later[0].cancel()

    bus.subscribe("x", first)
    later.append(bus.subscribe("x", lambda p: calls.append("second")))
    bus.emit("x")
    assert calls == ["first"]


def test_subscribe_during_emit_takes_effect_next_time():
    bus = EventBus()
    calls = []

    def first(p):
        calls.append("first")
        bus.subscribe("x", lambda p: calls.append("new"))

    bus.subscribe("x", first)
    bus.emit("x")
    assert calls == ["first"]
    bus.emit("x")
    assert calls == ["first", "first", "new"]


def test_a_failing_listener_does_not_stop_the_others():
    errors = []
    bus = EventBus(on_error=lambda event, exc: errors.append((event, exc)))
    calls = []

    def boom(p):
        raise RuntimeError("bad page")

    bus.subscribe("x", boom)
    bus.subscribe("x", lambda p: calls.append(p))
    assert bus.emit("x", 5) == 2
    assert calls == [5]
    assert errors and errors[0][0] == "x"


def test_clear_and_type_check():
    bus = EventBus()
    sub = bus.subscribe("x", lambda p: None)
    bus.clear()
    assert bus.listener_count("x") == 0 and not sub.active
    with pytest.raises(TypeError):
        bus.subscribe("x", None)


# ------------------------------------------------------------ app contract

def test_every_event_the_app_emits_is_declared():
    """ui/app.py documents its events in EVENTS; emitted names must match."""
    source = (ROOT / "src" / "ui" / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    declared = None
    emitted = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "EVENTS"
                for t in node.targets)):
            declared = {elt.value for elt in node.value.elts}
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("emit", "post_event") and node.args
                and isinstance(node.args[0], ast.Constant)):
            emitted.add(node.args[0].value)
    assert declared is not None
    assert emitted <= declared, emitted - declared


def test_page_registry():
    from ui import pages

    keys = [spec.key for spec in pages.PAGES]
    assert keys[:4] == ["home", "commands", "activity", "settings"]
    assert "onboarding" in keys
    assert [s.key for s in pages.nav_pages()] == [
        "home", "commands", "activity", "settings"]
    assert [s.key for s in pages.nav_pages("bottom")] == ["settings"]
    for spec in pages.PAGES:
        assert spec.icon in icons.ICONS
        assert isinstance(spec.factory, str) and ":" in spec.factory


def test_register_page_replaces_by_key(monkeypatch):
    from ui import pages

    monkeypatch.setattr(pages, "PAGES", list(pages.PAGES))
    factory = object()
    pages.register_page("commands", "Cmds", "commands", lambda p, a: factory)
    assert pages.get("commands").title == "Cmds"
    assert [s.key for s in pages.PAGES].index("commands") == 1
    pages.register_page("extra", "Extra", "info", "x:Y", in_nav=False)
    assert pages.get("extra") is pages.PAGES[-1]
    assert pages.resolve(lambda p, a: 1)(None, None) == 1

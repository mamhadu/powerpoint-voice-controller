import sys
import types

import theme


def fake_winreg(value=None, error=None):
    module = types.ModuleType("winreg")
    module.HKEY_CURRENT_USER = object()

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def open_key(root, path):
        assert path == theme.APPS_USE_LIGHT_KEY
        if error:
            raise error
        return Key()

    def query(key, name):
        assert name == theme.APPS_USE_LIGHT_VALUE
        return value, 4

    module.OpenKey = open_key
    module.QueryValueEx = query
    return module


def test_registry_dark(monkeypatch):
    monkeypatch.setitem(sys.modules, "winreg", fake_winreg(0))
    assert theme.system_theme_is_dark() is True
    assert theme.resolve_theme("system") == "dark"


def test_registry_light(monkeypatch):
    monkeypatch.setitem(sys.modules, "winreg", fake_winreg(1))
    assert theme.system_theme_is_dark() is False
    assert theme.resolve_theme("system") == "light"


def test_registry_error_defaults_to_light(monkeypatch):
    monkeypatch.setitem(sys.modules, "winreg", fake_winreg(error=OSError("x")))
    assert theme.system_theme_is_dark() is False
    assert theme.resolve_theme("system") == "light"


def test_reader_exception_is_light():
    def boom():
        raise RuntimeError

    assert theme.system_theme_is_dark(boom) is False


def test_forced_themes_ignore_system():
    dark_reader = lambda: 0  # noqa: E731
    light_reader = lambda: 1  # noqa: E731
    assert theme.resolve_theme("light", dark_reader) == "light"
    assert theme.resolve_theme("dark", light_reader) == "dark"




def test_combobox_list_uses_the_token_colours(tk_root):
    from tkinter import ttk

    from ui import theme as ui_theme

    combo = ttk.Combobox(tk_root, values=["a", "b"])
    try:
        ui_theme.restyle_combobox_popdown(combo)
        popdown = str(combo.tk.call("ttk::combobox::PopdownWindow", str(combo)))
        c = ui_theme.palette()
        listbox = f"{popdown}.f.l"
        assert str(combo.tk.call(listbox, "cget", "-background")) == c["layer2"]
        assert str(combo.tk.call(listbox, "cget", "-selectbackground")) == c["accent"]
    finally:
        combo.destroy()

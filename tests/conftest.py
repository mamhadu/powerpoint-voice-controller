"""Shared fixtures: a temporary data folder, one Tk window, an App."""
import os
import tkinter as tk

import pytest

# Never let the test suite talk to a real, running PowerPoint (the COM
# worker of src/powerpoint.py starts lazily when the vocabulary is read).
os.environ.setdefault("PPVC_NO_POWERPOINT", "1")

import app_paths
import languages
import model_manager as mm
import power_point_voice_controller as engine


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    folder = tmp_path / app_paths.APP_DIR_NAME
    monkeypatch.setenv("PPVC_DATA_DIR", str(folder))
    # Only the app's own models folder counts (no project or bundled model).
    monkeypatch.setattr(mm, "bundled_model_dir", lambda *a: None)
    monkeypatch.setattr(mm, "source_model_dir", lambda *a: None)
    yield folder
    engine.set_language(languages.DEFAULT)


@pytest.fixture(scope="session")
def tk_root():
    # One Tk for the whole run: creating several in one process is unreliable
    # on Windows ("couldn't read file auto.tcl").
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk not available: {exc}")
    root.withdraw()
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


@pytest.fixture
def app(data_dir, monkeypatch, tk_root):
    from ui import app as ui_app
    answers = {"yes": True, "shown": []}
    monkeypatch.setattr(ui_app.messagebox, "askyesno",
                        lambda *a, **k: (answers["shown"].append(a[0]), answers["yes"])[1])
    monkeypatch.setattr(ui_app.messagebox, "showinfo",
                        lambda *a, **k: answers["shown"].append(a[0]))
    monkeypatch.setattr(ui_app.messagebox, "showerror",
                        lambda *a, **k: answers["shown"].append(("error", *a)))
    instance = ui_app.App(tk_root)
    instance.answers = answers
    events = []
    for name in ("model", "storage", "quit"):
        instance.subscribe(name, lambda payload, n=name: events.append(n))
    instance.events = events

    def fake_quit():
        # The real quit() destroys the shared window.
        instance.quitting = True
        instance.emit("quit", None)

    monkeypatch.setattr(instance, "quit", fake_quit)
    yield instance

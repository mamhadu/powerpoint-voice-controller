"""Storage and reset: deleting speech models and erasing all app data."""
import json

import pytest

import app_reset
import command_map
import languages
import model_manager as mm
import settings as settings_store
import user_aliases
from ui import settings_logic

EN = languages.ENGLISH
PT = languages.PORTUGUESE_PT


def install_fake_model(language, size=2048):
    folder = mm.user_models_root() / language.model.name
    folder.mkdir(parents=True, exist_ok=True)
    if language is EN:
        (folder / "am").mkdir(exist_ok=True)
        (folder / "conf").mkdir(exist_ok=True)
        (folder / "am" / "final.mdl").write_bytes(b"x" * size)
        (folder / "conf" / "model.conf").write_text("x")
    else:
        (folder / "final.mdl").write_bytes(b"x" * size)
        (folder / "mfcc.conf").write_text("x")
    return folder


def fill_user_data():
    settings_store.save(settings_store.Settings(onboarding_done=True,
                                                language="pt-PT"))
    user_aliases.add_alias("next flight", "next slide")
    command_map.add_command("save file", [("hotkey", ("ctrl", "s"))])
    install_fake_model(EN)
    install_fake_model(PT)


# ---------------- model manager ----------------

def test_folder_size(tmp_path):
    (tmp_path / "a").write_bytes(b"x" * 10)
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b").write_bytes(b"y" * 5)
    assert mm.folder_size(tmp_path) == 15
    assert mm.folder_size(tmp_path / "missing") == 0


def test_installed_models_lists_every_language(data_dir):
    install_fake_model(PT, size=3000)
    statuses = {s["language"].code: s for s in mm.installed_models()}
    assert list(statuses) == ["en-US", "pt-PT"]
    assert statuses["en-US"]["path"] is None
    assert not statuses["en-US"]["removable"]
    assert statuses["pt-PT"]["removable"]
    assert statuses["pt-PT"]["size"] >= 3000


def test_model_outside_the_app_folder_is_not_removable(data_dir, tmp_path,
                                                       monkeypatch):
    project = tmp_path / "project" / EN.model.name
    (project / "am").mkdir(parents=True)
    (project / "conf").mkdir()
    (project / "am" / "final.mdl").write_bytes(b"x")
    (project / "conf" / "model.conf").write_text("x")
    monkeypatch.setattr(mm, "source_model_dir",
                        lambda model=None: project if (model or mm.current_model()).name == EN.model.name else None)
    status = mm.model_status(EN)
    assert status["path"] == project
    assert not status["removable"]
    assert mm.delete_model(EN.model) is False
    assert project.exists()


def test_delete_model_only_touches_that_language(data_dir):
    en = install_fake_model(EN)
    pt = install_fake_model(PT)
    assert mm.delete_model(PT.model) is True
    assert not pt.exists()
    assert en.exists()
    assert mm.is_installed(EN.model) and not mm.is_installed(PT.model)
    assert mm.delete_model(PT.model) is False


def test_delete_model_failure_is_friendly(data_dir, monkeypatch):
    install_fake_model(PT)

    def locked(_path, *a, **k):
        raise PermissionError("in use")

    monkeypatch.setattr(mm.shutil, "rmtree", locked)
    with pytest.raises(mm.ModelDeleteError) as info:
        mm.delete_model(PT.model)
    assert PT.model.name in str(info.value)


def test_storage_text():
    assert settings_logic.model_storage_text({"path": None}) == "Not downloaded"
    assert settings_logic.model_storage_text(
        {"path": "x", "size": 68_400_000, "removable": True}) == "Downloaded, 68 MB"
    assert "not managed here" in settings_logic.model_storage_text(
        {"path": "x", "size": 5, "removable": False})


# ---------------- full reset ----------------

def test_reset_all_erases_everything(data_dir):
    fill_user_data()
    assert (data_dir / "settings.json").exists()
    assert (data_dir / "models" / PT.model.name).exists()

    app_reset.reset_all()

    assert not data_dir.exists() or not any(data_dir.iterdir())
    fresh = settings_store.load()
    assert fresh == settings_store.Settings()
    assert fresh.onboarding_done is False
    assert user_aliases.all_aliases() == {}
    assert command_map.all_commands() == []
    assert not mm.is_installed(EN.model) and not mm.is_installed(PT.model)


def test_reset_refuses_a_folder_that_is_not_the_apps(tmp_path, monkeypatch):
    monkeypatch.delenv("PPVC_DATA_DIR", raising=False)
    other = tmp_path / "Documents"
    other.mkdir()
    (other / "keep.txt").write_text("important")
    monkeypatch.setattr(app_reset, "data_dir", lambda: other)
    with pytest.raises(app_reset.ResetError):
        app_reset.reset_all()
    assert (other / "keep.txt").exists()


def test_reset_removes_read_only_files(data_dir):
    install_fake_model(PT)
    victim = data_dir / "models" / PT.model.name / "final.mdl"
    victim.chmod(0o444)
    app_reset.reset_all()
    assert not victim.exists()


# ---------------- App controller ----------------

def test_app_delete_model_asks_then_deletes(app):
    install_fake_model(PT)
    app.answers["yes"] = False
    assert app.delete_model("pt-PT") == (False, "")
    assert mm.is_installed(PT.model)

    app.answers["yes"] = True
    ok, message = app.delete_model("pt-PT")
    assert ok and "Deleted" in message
    assert not mm.is_installed(PT.model)
    assert "storage" in app.events and "model" in app.events


def test_app_delete_active_model_marks_it_missing(app):
    install_fake_model(EN)
    app.model_missing = False
    app.model, app.model_language = object(), "en-US"
    ok, _message = app.delete_model("en-US")
    assert ok
    assert app.model is None and app.model_language is None
    assert app.model_missing is True


def test_app_delete_nothing_installed(app):
    ok, message = app.delete_model("pt-PT", confirm=False)
    assert not ok and "No downloaded" in message


def test_app_reset_erases_data_and_closes_without_saving(app, data_dir):
    fill_user_data()
    app.answers["yes"] = False
    assert app.reset_app() == (False, "")
    assert (data_dir / "settings.json").exists()

    app.answers["yes"] = True
    ok, _message = app.reset_app()
    assert ok
    assert app.quitting and "quit" in app.events
    assert not (data_dir / "settings.json").exists()
    assert not (data_dir / "models").exists()
    # Nothing may be written once the data is gone.
    assert app.save_settings() is False
    assert not (data_dir / "settings.json").exists()
    assert json.dumps(settings_store.load().__dict__) == json.dumps(
        settings_store.Settings().__dict__)


# ---------------- first run after a reset ----------------

def test_first_run_does_not_open_the_english_download(app, monkeypatch):
    opened = []
    monkeypatch.setattr(app, "show_model_dialog", lambda *a, **k: opened.append(1))
    app.settings.onboarding_done = False
    app.settings.auto_start = False
    app.model_missing = True
    monkeypatch.setattr(app.root, "after", lambda _ms, fn, *a: fn(*a))
    app._start_or_offer_model()
    assert opened == []
    assert app.any_model_installed() is False

    app.settings.onboarding_done = True          # a normal later start
    app._start_or_offer_model()
    assert opened == [1]


def test_choosing_a_language_in_setup_does_not_open_the_dialog(app, monkeypatch):
    opened = []
    monkeypatch.setattr(app, "show_model_dialog", lambda *a, **k: opened.append(1))
    app.settings.onboarding_done = False
    app.services_started = True
    app.set_setting("language", "pt-PT")
    assert opened == []
    assert app.language.code == "pt-PT"
    assert app.model_missing is True


def test_language_switch_in_settings_does_not_pop_up_a_download(app, monkeypatch):
    opened = []
    monkeypatch.setattr(app, "show_model_dialog", lambda *a, **k: opened.append(1))
    app.settings.onboarding_done = True
    app.services_started = True
    app.pending_start = False
    app.set_setting("language", "pt-PT")
    assert opened == []
    assert app.model_missing is True
    assert app.pending_start is False      # was not listening: stays off


def test_switch_while_listening_to_a_missing_model_stops_and_waits(app, monkeypatch):
    opened, stopped, started = [], [], []
    monkeypatch.setattr(app, "show_model_dialog", lambda *a, **k: opened.append(1))
    running = {"on": True}
    monkeypatch.setattr(app, "is_running", lambda: running["on"])
    monkeypatch.setattr(app, "stop", lambda *a, **k: (stopped.append(1), running.update(on=False)))
    monkeypatch.setattr(app, "start", lambda *a, **k: started.append(1))
    app.settings.onboarding_done = True
    app.services_started = True
    app.set_setting("language", "pt-PT")
    assert opened == [] and started == []
    assert stopped == [1]
    assert app.pending_start is True       # resumes after the download
    assert app.restart_pending is False

    install_fake_model(PT)                 # the Download button's result
    app._on_model_installed(None)
    assert started == [1]

"""Diagnostics log file: setup, captured lines, crashes, reset."""
import logging
import queue
import sys
import threading

import pytest

import app_log
import app_paths
import app_reset
from log_capture import QueueWriter


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    folder = tmp_path / app_paths.APP_DIR_NAME
    monkeypatch.setenv("PPVC_DATA_DIR", str(folder))
    hooks = (sys.excepthook, threading.excepthook)
    yield folder
    app_log.close()
    sys.excepthook, threading.excepthook = hooks


def read_log():
    app_log._handler.flush()
    return app_log.log_file().read_text(encoding="utf-8")


def test_nothing_is_written_without_setup(data_dir):
    app_log.get("x").warning("not written")
    assert not app_log.is_active()
    assert not (data_dir / "logs").exists()


def test_setup_writes_records_with_tracebacks(data_dir):
    path = app_log.setup()
    assert path == data_dir / "logs" / "app.log"
    assert app_log.setup() == path            # once only
    log = app_log.get("tests.module")
    try:
        raise ValueError("boom")
    except ValueError:
        log.debug("Handled a problem", exc_info=True)
    text = read_log()
    assert "Log started" in text
    assert "ppvc.module: Handled a problem" in text
    assert "ValueError: boom" in text


def test_captured_lines_go_to_the_log(data_dir):
    app_log.setup()
    lines = queue.Queue()
    writer = QueueWriter(lines, app_log.get("console"))
    writer.write("[COMMAND] Next slide\n\n")
    assert lines.get_nowait() == "[COMMAND] Next slide"
    assert "ppvc.console: [COMMAND] Next slide" in read_log()


def test_uncaught_thread_exception_is_logged(data_dir):
    app_log.setup()

    def crash():
        raise RuntimeError("worker died")

    worker = threading.Thread(target=crash, name="worker-x")
    worker.start()
    worker.join()
    text = read_log()
    assert "Uncaught exception in thread worker-x" in text
    assert "RuntimeError: worker died" in text


def test_reset_closes_the_log_and_deletes_the_folder(data_dir):
    app_log.setup()
    app_log.get("x").info("something")
    assert app_log.log_file().exists()
    app_reset.reset_all()
    assert not app_log.is_active()
    assert not data_dir.exists()


def test_logs_folder_counts_as_app_data(data_dir):
    data_dir.mkdir()
    (data_dir / "logs").mkdir()
    (data_dir / "settings.json").write_text("{}")
    assert app_paths.holds_only_app_files(data_dir)


def test_logger_names():
    assert app_log.get("ui.pages.settings").name == "ppvc.settings"
    assert app_log.get("__main__").name == "ppvc.main"
    assert app_log.get("powerpoint").level == logging.NOTSET


def test_repeated_errors_from_one_line_are_capped():
    clock = {"now": 0.0}
    rule = app_log.RepeatFilter(limit=3, window=60, clock=lambda: clock["now"])

    error = (ValueError, ValueError("x"), None)

    def record(line, exc_info=error):
        return logging.LogRecord("ppvc.x", logging.DEBUG, "overlay.py", line,
                                 "frame failed", None, exc_info)

    assert [rule.filter(record(10)) for _ in range(5)] == [True] * 3 + [False] * 2
    assert rule.filter(record(11))            # another line is counted apart
    clock["now"] = 61
    assert rule.filter(record(10))            # a new minute
    # Plain lines (the captured engine log) are never dropped.
    assert all(rule.filter(record(20, None)) for _ in range(50))


def test_turning_the_log_off_and_on(data_dir):
    app_log.set_enabled(True)
    app_log.get("x").info("first")
    app_log.set_enabled(False)
    assert not app_log.is_active()
    app_log.get("x").info("while off")
    text = app_log.log_file().read_text(encoding="utf-8")
    assert "first" in text and "Log turned off" in text
    assert "while off" not in text
    app_log.set_enabled(True)
    app_log.get("x").info("back on")
    assert "back on" in read_log()


def test_clear_deletes_the_files_and_keeps_logging(data_dir):
    app_log.setup()
    app_log.get("x").info("old line")
    (app_log.log_dir() / "app.log.1").write_text("older", encoding="utf-8")
    assert app_log.size() > 0 and len(app_log.log_files()) == 2
    assert app_log.clear() == []
    assert app_log.is_active()
    # Logging restarts in a new file that holds only the restart line.
    assert [path.name for path in app_log.log_files()] == ["app.log"]
    app_log.get("x").info("new line")
    text = read_log()
    assert "new line" in text and "old line" not in text


def test_clear_while_off_stays_off(data_dir):
    app_log.setup()
    app_log.get("x").info("line")
    app_log.close()
    assert app_log.clear() == []
    assert not app_log.is_active() and app_log.log_files() == []


def test_clear_reports_a_file_it_cannot_delete(data_dir, monkeypatch):
    app_log.setup()
    app_log.get("x").info("line")

    def locked(self, *args, **kwargs):
        raise PermissionError("in use")

    monkeypatch.setattr(type(app_log.log_file()), "unlink", locked)
    failed = app_log.clear()
    assert [path.name for path in failed] == ["app.log"]
    assert app_log.is_active()

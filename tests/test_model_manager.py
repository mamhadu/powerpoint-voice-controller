"""Tests for model_manager (no network: urllib.request.urlopen is mocked)."""
import errno
import hashlib
import io
import sys
import threading
import urllib.error
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import model_manager as mm  # noqa: E402

NAME = mm.MODEL_NAME


def make_zip(entries=None, top=NAME):
    """Build an in-memory zip with a model-like structure."""
    if entries is None:
        entries = {
            f"{top}/am/final.mdl": b"acoustic model",
            f"{top}/conf/model.conf": b"--sample-frequency=16000\n",
            f"{top}/graph/HCLr.fst": b"graph" * 1000,
            f"{top}/README": b"readme",
        }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeResponse:
    def __init__(self, data, length=True, on_read=None):
        self._stream = io.BytesIO(data)
        self.headers = {"Content-Length": str(len(data))} if length else {}
        self._on_read = on_read

    def read(self, size=-1):
        if self._on_read:
            self._on_read()
        return self._stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    monkeypatch.setenv("PPVC_DATA_DIR", str(data))
    # Keep the real bundle / repository model out of the search.
    monkeypatch.setattr(mm, "bundled_model_dir", lambda: None)
    monkeypatch.setattr(mm, "source_model_dir", lambda: None)
    monkeypatch.setattr(mm, "CHUNK_SIZE", 1024)
    return data


@pytest.fixture
def serve(monkeypatch):
    """serve(data, **kw) makes urlopen return ``data``; records requests."""
    requests = []

    def install(data, **kwargs):
        def fake_urlopen(request, timeout=None):
            requests.append((request, timeout))
            return FakeResponse(data, **kwargs)

        monkeypatch.setattr(mm.urllib.request, "urlopen", fake_urlopen)
        return requests

    return install


def models_dir_contents(data_dir):
    root = data_dir / "models"
    return sorted(p.name for p in root.iterdir()) if root.exists() else []


def make_model(folder):
    (folder / "am").mkdir(parents=True)
    (folder / "am" / "final.mdl").write_bytes(b"x")
    (folder / "conf").mkdir()
    (folder / "conf" / "model.conf").write_text("x")
    return folder


# ------------------------------------------------------------------
# download_model
# ------------------------------------------------------------------

def test_download_success_with_progress(data_dir, serve):
    data = make_zip()
    requests = serve(data)
    calls = []

    path = mm.download_model(progress=lambda d, t: calls.append((d, t)), sha256=sha(data))

    assert path == data_dir / "models" / NAME
    assert mm.is_complete(path)
    assert (path / "graph" / "HCLr.fst").exists()
    assert mm.find_model() == path and mm.is_installed()
    # Only the model folder remains: no zip, .part or staging folders.
    assert models_dir_contents(data_dir) == [NAME]
    # Progress goes from 0 to the full size, monotonically.
    assert calls[0] == (0, len(data))
    assert calls[-1] == (len(data), len(data))
    assert [d for d, _ in calls] == sorted(d for d, _ in calls)
    assert len(calls) > 2
    # Generic User-Agent, no query string or other user data in the request.
    request, timeout = requests[0]
    assert request.full_url == mm.MODEL_URL
    assert request.get_header("User-agent") == mm.USER_AGENT
    assert request.data is None
    assert timeout == 30


def test_progress_uses_model_size_without_content_length(data_dir, serve):
    data = make_zip()
    serve(data, length=False)
    calls = []
    mm.download_model(progress=lambda d, t: calls.append((d, t)), sha256=sha(data))
    assert calls[0] == (0, mm.MODEL_SIZE)


def test_flat_archive_is_accepted(data_dir, serve):
    data = make_zip({"am/final.mdl": b"a", "conf/model.conf": b"c"})
    serve(data)
    path = mm.download_model(sha256=sha(data))
    assert mm.is_complete(path)


def test_replaces_an_incomplete_existing_folder(data_dir, serve):
    broken = data_dir / "models" / NAME
    broken.mkdir(parents=True)
    (broken / "leftover.txt").write_text("old")
    data = make_zip()
    serve(data)
    path = mm.download_model(sha256=sha(data))
    assert mm.is_complete(path)
    assert not (path / "leftover.txt").exists()
    assert models_dir_contents(data_dir) == [NAME]


def test_checksum_mismatch_deletes_download(data_dir, serve):
    serve(make_zip())
    with pytest.raises(mm.ModelDownloadError, match="SHA-256"):
        mm.download_model(sha256="0" * 64)
    assert models_dir_contents(data_dir) == []
    assert mm.find_model() is None


def test_default_checksum_is_pinned(data_dir, serve):
    assert len(mm.MODEL_SHA256) == 64
    serve(make_zip())
    with pytest.raises(mm.ModelDownloadError):
        mm.download_model()  # fake zip does not match the real model's hash
    assert models_dir_contents(data_dir) == []


def test_cancellation_cleans_up(data_dir, serve):
    cancel = threading.Event()
    reads = []

    def on_read():
        reads.append(1)
        if len(reads) == 3:
            cancel.set()

    data = make_zip()
    serve(data, on_read=on_read)
    with pytest.raises(mm.ModelDownloadCancelled):
        mm.download_model(cancel_event=cancel, sha256=sha(data))
    assert isinstance(mm.ModelDownloadCancelled("x"), mm.ModelDownloadError)
    assert models_dir_contents(data_dir) == []


def test_cancel_before_start(data_dir, serve):
    cancel = threading.Event()
    cancel.set()
    data = make_zip()
    serve(data)
    with pytest.raises(mm.ModelDownloadCancelled):
        mm.download_model(cancel_event=cancel, sha256=sha(data))
    assert models_dir_contents(data_dir) == []


@pytest.mark.parametrize("bad_name", [
    "../evil.txt",
    f"{NAME}/../../evil.txt",
    "/abs/evil.txt",
    "C:/evil.txt",
    "..\\evil.txt",
])
def test_unsafe_zip_paths_are_rejected(data_dir, serve, tmp_path, bad_name):
    data = make_zip({
        f"{NAME}/am/final.mdl": b"a",
        f"{NAME}/conf/model.conf": b"c",
        bad_name: b"evil",
    })
    serve(data)
    with pytest.raises(mm.ModelDownloadError, match="unsafe path"):
        mm.download_model(sha256=sha(data))
    assert models_dir_contents(data_dir) == []
    assert not (tmp_path / "evil.txt").exists()
    assert not (data_dir / "evil.txt").exists()


def test_archive_without_model_is_rejected(data_dir, serve):
    data = make_zip({"something/else.txt": b"x"})
    serve(data)
    with pytest.raises(mm.ModelDownloadError, match="usable speech model"):
        mm.download_model(sha256=sha(data))
    assert models_dir_contents(data_dir) == []


def test_corrupt_archive(data_dir, serve):
    data = b"this is not a zip file"
    serve(data)
    with pytest.raises(mm.ModelDownloadError, match="damaged"):
        mm.download_model(sha256=sha(data))
    assert models_dir_contents(data_dir) == []


def test_offline_gives_friendly_error(data_dir, monkeypatch):
    def offline(request, timeout=None):
        raise urllib.error.URLError(OSError("getaddrinfo failed"))

    monkeypatch.setattr(mm.urllib.request, "urlopen", offline)
    with pytest.raises(mm.ModelDownloadError, match="internet connection") as info:
        mm.download_model()
    assert NAME in str(info.value)
    assert models_dir_contents(data_dir) == []


def test_http_error(data_dir, monkeypatch):
    def not_found(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr(mm.urllib.request, "urlopen", not_found)
    with pytest.raises(mm.ModelDownloadError, match="HTTP 404"):
        mm.download_model()


def test_timeout_mid_download_cleans_partial_file(data_dir, serve):
    reads = []

    def on_read():
        reads.append(1)
        if len(reads) == 2:
            raise TimeoutError("timed out")

    serve(make_zip(), on_read=on_read)
    with pytest.raises(mm.ModelDownloadError, match="internet connection"):
        mm.download_model()
    assert models_dir_contents(data_dir) == []


def test_disk_full(data_dir, serve, monkeypatch):
    serve(make_zip())
    real_open = open

    class FullFile:
        def __init__(self, f):
            self.f = f

        def write(self, chunk):
            raise OSError(errno.ENOSPC, "No space left on device")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()
            return False

    def fake_open(path, mode="r", *args, **kwargs):
        f = real_open(path, mode, *args, **kwargs)
        return FullFile(f) if "w" in mode else f

    monkeypatch.setattr(mm, "open", fake_open, raising=False)
    with pytest.raises(mm.ModelDownloadError, match="disk space"):
        mm.download_model()
    assert models_dir_contents(data_dir) == []


def test_only_https_is_allowed(data_dir):
    with pytest.raises(mm.ModelDownloadError, match="HTTPS"):
        mm.download_model(url="file:///C:/Windows/win.ini")


def test_cleanup_partial_files(data_dir):
    root = data_dir / "models"
    root.mkdir(parents=True)
    (root / f"{NAME}.abc.zip.part").write_bytes(b"x")
    (root / f".{NAME}.abc.extract").mkdir()
    make_model(root / NAME)
    mm.cleanup_partial_files()
    assert models_dir_contents(data_dir) == [NAME]


# ------------------------------------------------------------------
# find_model
# ------------------------------------------------------------------

def test_find_model_search_order(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    monkeypatch.setenv("PPVC_DATA_DIR", str(data))
    bundled = tmp_path / "bundle" / "models" / NAME
    source = tmp_path / "repo" / "models" / NAME
    monkeypatch.setattr(mm, "bundled_model_dir", lambda: bundled)
    monkeypatch.setattr(mm, "source_model_dir", lambda: source)
    user = data / "models" / NAME

    assert mm.find_model() is None
    assert not mm.is_installed()

    make_model(user)
    assert mm.find_model() == user

    make_model(source)
    assert mm.find_model() == source

    make_model(bundled)
    assert mm.find_model() == bundled
    assert mm.is_installed()


def test_incomplete_folders_are_skipped(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    monkeypatch.setenv("PPVC_DATA_DIR", str(data))
    source = tmp_path / "repo" / "models" / NAME
    (source / "am").mkdir(parents=True)
    (source / "am" / "final.mdl").write_bytes(b"x")  # no conf/model.conf
    monkeypatch.setattr(mm, "bundled_model_dir", lambda: None)
    monkeypatch.setattr(mm, "source_model_dir", lambda: source)
    user = make_model(data / "models" / NAME)
    assert mm.find_model() == user


def test_bundled_and_source_locations(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert mm.bundled_model_dir() == tmp_path / "models" / NAME
    assert mm.source_model_dir() is None

    monkeypatch.delattr(sys, "frozen")
    assert mm.bundled_model_dir() is None
    repo = Path(__file__).resolve().parent.parent
    assert mm.source_model_dir() == repo / "models" / NAME


def test_require_model_raises_missing(data_dir):
    with pytest.raises(mm.ModelMissingError) as info:
        mm.require_model()
    assert str(data_dir / "models") in str(info.value)


# ------------------------------------------------------------------
# Engine integration
# ------------------------------------------------------------------

def test_engine_load_model_raises_model_missing(data_dir, monkeypatch):
    import power_point_voice_controller as engine

    loaded = []
    monkeypatch.setattr(engine, "Model", lambda path: loaded.append(path))
    with pytest.raises(mm.ModelMissingError):
        engine.load_model()
    assert loaded == []


def test_engine_load_model_uses_found_model(data_dir, monkeypatch):
    import power_point_voice_controller as engine

    user = make_model(data_dir / "models" / NAME)
    loaded = []
    monkeypatch.setattr(engine, "Model", lambda path: loaded.append(path) or "model")
    assert engine.load_model() == "model"
    assert loaded == [str(user)]

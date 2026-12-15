import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import next_version as nv  # noqa: E402
import release_notes as rn  # noqa: E402


def test_parse_and_format():
    assert nv.parse_tag("v1.2.3") == (1, 2, 3)
    assert nv.format_version((0, 0, 1)) == "0.0.1"


def test_bump_levels():
    assert nv.bump((1, 2, 3), "patch") == (1, 2, 4)
    assert nv.bump((1, 2, 3), "minor") == (1, 3, 0)
    assert nv.bump((1, 2, 3), "major") == (2, 0, 0)


def test_detect_level_defaults_to_patch():
    assert nv.detect_level(["fix: typo"]) == "patch"
    assert nv.detect_level(["feat: thing #minor"]) == "minor"
    assert nv.detect_level(["fix: a", "refactor: b #major"]) == "major"


def test_conventional_commit_grouping():
    section, text, detail = rn.parse_commit(
        "abcdef1234", "feat(gui): add status light", "- grey/red/green\n\nCo-Authored-By: x"
    )
    assert section == "feat"
    assert text == "add status light (`abcdef1`)"
    assert detail == ["grey/red/green"]


def test_breaking_and_unknown_types():
    section, text, _ = rn.parse_commit("1234567890", "fix!: change config", "")
    assert section == "fix" and "breaking" in text
    section, _, _ = rn.parse_commit("1234567890", "Update readme", "")
    assert section == "other"


def test_render_contains_sections_and_link():
    commits = [
        ("a" * 40, "feat: new thing", ""),
        ("b" * 40, "fix: old bug", "details here #minor"),
    ]
    notes = rn.render("0.0.2", "v0.0.1", commits, "owner/repo")
    assert "# PowerPoint Voice Controller v0.0.2" in notes
    assert "## New features" in notes and "## Bug fixes" in notes
    assert "  - details here" in notes and "#minor" not in notes
    assert "compare/v0.0.1...v0.0.2" in notes


def test_intro_says_the_model_is_downloaded_not_bundled():
    notes = rn.render("0.0.2", "v0.0.1", [], "owner/repo")
    intro = notes.split("\n\n")[1]
    assert "PowerPointVoiceController-v0.0.2.exe" in intro
    assert "downloads the speech model" in intro
    assert "bundled" not in intro


def test_hard_wrapped_bullets_are_joined():
    body = (
        "- Settings tab (auto start, start minimized, minimize to tray, sound,\n"
        "  flash, update check, theme) saved on every change\n"
        "- Remember the last microphone; on launch auto-start and\n"
        "  keep waiting for it\n"
        "- Short bullet\n"
        "\n"
        "Co-Authored-By: someone <x@example.com>\n"
    )
    _, _, detail = rn.parse_commit("a" * 40, "feat: gui", body)
    assert detail == [
        "Settings tab (auto start, start minimized, minimize to tray, sound, "
        "flash, update check, theme) saved on every change",
        "Remember the last microphone; on launch auto-start and keep waiting for it",
        "Short bullet",
    ]


def test_wrapped_paragraph_and_blank_line_separation():
    body = "First paragraph that is\nwrapped over two lines.\n\nSecond paragraph.\n- A bullet\n"
    _, _, detail = rn.parse_commit("b" * 40, "fix: thing", body)
    assert detail == [
        "First paragraph that is wrapped over two lines.",
        "Second paragraph.",
        "A bullet",
    ]


def test_release_workflow_uses_an_allowlist_of_app_paths():
    workflow = (
        Path(__file__).resolve().parent.parent / ".github" / "workflows" / "release.yml"
    ).read_text(encoding="utf-8")

    assert "paths-ignore" not in workflow
    for required in ('"src/**"', '"assets/**"', '"requirements.txt"', '"scripts/build.ps1"'):
        assert required in workflow
    for not_app in ("docs/**", "tests/**", "**/*.md"):
        assert not_app not in workflow.split("permissions:")[0].split("paths:")[1]


ROOT = Path(__file__).resolve().parent.parent


def test_model_is_not_bundled_or_fetched_by_the_release():
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    build = (ROOT / "scripts" / "build.ps1").read_text(encoding="utf-8")

    # The exe downloads the model on first run, so the release neither fetches
    # nor bundles it, and the developer download script is not part of the app.
    assert "download_model" not in workflow
    assert "vosk-model" not in workflow
    assert "models/" not in build and "download_model" not in build
    assert "THIRD_PARTY_NOTICES.md" in build and '"assets;assets"' in build


def test_download_script_verifies_the_same_checksum():
    sys.path.insert(0, str(ROOT / "src"))
    import model_manager

    script = (ROOT / "scripts" / "download_model.ps1").read_text(encoding="utf-8")
    assert model_manager.MODEL_SHA256 in script
    assert model_manager.MODEL_NAME in script
    assert "Get-FileHash" in script


def test_build_bundles_the_theme_and_the_lazily_imported_pages():
    build = (ROOT / "scripts" / "build.ps1").read_text(encoding="utf-8")
    # sv-ttk's Tcl files and sprite sheets are data files, and the pages are
    # imported by name (ui/pages/__init__.py), so PyInstaller must be told.
    assert "--collect-data sv_ttk" in build
    for page in sorted((ROOT / "src" / "ui" / "pages").glob("*.py")):
        if page.stem != "__init__":
            assert f"--hidden-import ui.pages.{page.stem}" in build, page.stem
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "sv-ttk==" in requirements and "pywinstyles==" in requirements

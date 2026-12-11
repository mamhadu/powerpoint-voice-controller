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

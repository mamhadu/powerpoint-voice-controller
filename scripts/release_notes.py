"""Generate Markdown release notes from the commits since the previous release.

Usage: python scripts/release_notes.py <version> [<previous-tag>]

Commits are grouped by their Conventional Commit type (feat, fix, ...).
Environment: GITHUB_REPOSITORY (owner/name) adds a "full changelog" link.
"""
import os
import re
import subprocess
import sys

SECTIONS = (
    ("feat", "New features"),
    ("fix", "Bug fixes"),
    ("perf", "Performance"),
    ("other", "Other changes"),
)
TYPES = {
    "feat": "feat",
    "fix": "fix",
    "perf": "perf",
    "docs": "other",
    "refactor": "other",
    "test": "other",
    "build": "other",
    "ci": "other",
    "chore": "other",
    "style": "other",
}
SUBJECT = re.compile(r"^(\w+)(?:\([^)]*\))?(!)?:\s*(.+)$")
BULLET_MARKERS = ("- ", "* ", "\u2022 ")
NOISE = re.compile(r"^(co-authored-by:|signed-off-by:)", re.IGNORECASE)


def parse_commit(sha, subject, body):
    """Return (section, text, detail_lines)."""
    match = SUBJECT.match(subject.strip())
    section, text = "other", subject.strip()

    if match and match.group(1).lower() in TYPES:
        section = TYPES[match.group(1).lower()]
        text = match.group(3)

    if match and match.group(2):
        text += " **(breaking change)**"

    detail = []
    start_new = True  # first line, or the line after a blank/noise line

    for raw in body.splitlines():
        raw = raw.strip()

        if not raw or NOISE.match(raw):
            start_new = True
            continue

        line = re.sub(r"\s*#(major|minor)\b", "", raw, flags=re.IGNORECASE)
        line = line.strip()
        if not line:
            continue

        is_bullet = raw.startswith(BULLET_MARKERS)
        line = line.lstrip("-*\u2022 ").strip() if is_bullet else line

        # Commit bodies are hard-wrapped: a line that is not a bullet and
        # does not follow a blank line continues the previous item.
        if detail and not is_bullet and not start_new:
            detail[-1] += " " + line
        else:
            detail.append(line)

        start_new = False

    return section, f"{text} (`{sha[:7]}`)", detail


def commits_since(previous_tag):
    rev = f"{previous_tag}..HEAD" if previous_tag else "HEAD"
    raw = subprocess.run(
        ["git", "log", rev, "--format=%H%x1f%s%x1f%b%x1e"],
        check=True, capture_output=True, text=True,
    ).stdout

    commits = []
    for record in raw.split("\x1e"):
        if record.strip():
            sha, subject, body = record.strip("\n").split("\x1f", 2)
            commits.append((sha.strip(), subject, body))
    return commits


def render(version, previous_tag, commits, repo=""):
    grouped = {key: [] for key, _ in SECTIONS}

    for sha, subject, body in commits:
        section, text, detail = parse_commit(sha, subject, body)
        grouped[section].append((text, detail))

    lines = [f"# PowerPoint Voice Controller v{version}", ""]
    lines += [
        f"Download **PowerPointVoiceController-v{version}.exe** below. "
        "It is a single file - no installation or Python required. On first "
        "run it downloads the speech model once (about 40 MB) and then works "
        "offline.",
        "",
    ]

    if not any(grouped.values()):
        lines += ["No notable changes.", ""]

    for key, title in SECTIONS:
        if not grouped[key]:
            continue
        lines += [f"## {title}", ""]
        for text, detail in grouped[key]:
            lines.append(f"- {text}")
            lines += [f"  - {item}" for item in detail]
        lines.append("")

    if repo and previous_tag:
        lines.append(
            f"**Full changelog:** https://github.com/{repo}/compare/"
            f"{previous_tag}...v{version}"
        )
        lines.append("")

    return "\n".join(lines)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)

    version = sys.argv[1]
    previous = sys.argv[2] if len(sys.argv) > 2 else ""
    repo = os.environ.get("GITHUB_REPOSITORY", "")

    sys.stdout.reconfigure(encoding="utf-8")
    print(render(version, previous, commits_since(previous), repo))


if __name__ == "__main__":
    main()

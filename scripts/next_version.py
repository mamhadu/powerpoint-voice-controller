"""Work out the next release version from git history.

Rules (versions are MAJOR.MINOR.PATCH, tags are ``vMAJOR.MINOR.PATCH``):
  * No tag yet                          -> 0.0.1 (the first release)
  * Any commit contains "#major"        -> MAJOR + 1
  * Else any commit contains "#minor"   -> MINOR + 1
  * Otherwise                           -> PATCH + 1

Usage: python scripts/next_version.py          # prints e.g. 0.0.2
       python scripts/next_version.py --tag    # prints the previous tag or nothing
"""
import re
import subprocess
import sys

FIRST_VERSION = (0, 0, 1)
TAG_PATTERN = "v[0-9]*.[0-9]*.[0-9]*"


def parse_tag(tag):
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag.strip())
    if not match:
        raise ValueError(f"Not a version tag: {tag!r}")
    return tuple(int(part) for part in match.groups())


def detect_level(messages):
    text = "\n".join(messages).lower()

    if "#major" in text:
        return "major"
    if "#minor" in text:
        return "minor"
    return "patch"


def bump(version, level):
    major, minor, patch = version

    if level == "major":
        return (major + 1, 0, 0)
    if level == "minor":
        return (major, minor + 1, 0)
    return (major, minor, patch + 1)


def format_version(version):
    return ".".join(str(part) for part in version)


def git(*args):
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def previous_tag():
    try:
        tag = git("describe", "--tags", "--abbrev=0", "--match", TAG_PATTERN)
    except subprocess.CalledProcessError:
        return ""
    return tag.strip()


def main():
    tag = previous_tag()

    if "--tag" in sys.argv:
        print(tag)
        return

    if not tag:
        print(format_version(FIRST_VERSION))
        return

    messages = git("log", f"{tag}..HEAD", "--format=%B").split("\n\n")
    print(format_version(bump(parse_tag(tag), detect_level(messages))))


if __name__ == "__main__":
    main()

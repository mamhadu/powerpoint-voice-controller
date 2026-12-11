# Contributing

## Setup

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
.\scripts\download_model.ps1
pytest
```

## Commit messages and releases

A push to `main` is built and published automatically as a new GitHub release
(with the executable attached) **only if it changes something that ends up in
the app**: `src/`, `assets/`, `requirements.txt`, `scripts/build.ps1`,
`scripts/download_model.ps1` or `THIRD_PARTY_NOTICES.md`. Changes to docs,
tests, CI configuration or release tooling do not create a release. A release
can also be started by hand from the Actions tab ("Release" -> "Run workflow").
**The release notes are written from your commit messages**, so make them
descriptive.

Use [Conventional Commits](https://www.conventionalcommits.org/):

| Prefix | Appears under |
|---|---|
| `feat:` | New features |
| `fix:` | Bug fixes |
| `perf:` | Performance |
| `docs:` `refactor:` `test:` `build:` `ci:` `chore:` | Other changes |

Put extra detail in the commit body, one bullet per line; the bullets are
copied into the release notes. A `!` after the type (for example `feat!:`)
marks a breaking change.

### Version numbers

The version is `MAJOR.MINOR.PATCH`. The first release is `0.0.1`; after that:

| Commit contains | Next version |
|---|---|
| nothing special | patch bump: `0.0.1` -> `0.0.2` |
| `#minor` | minor bump: `0.0.2` -> `0.1.0` |
| `#major` | major bump: `0.1.0` -> `1.0.0` |

Use pull requests where possible; the CI workflow runs the tests on each one.

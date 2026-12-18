# Contributing

## Setup

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
ruff check src tests scripts    # lint (rules in pyproject.toml)
pytest
.\scripts\download_model.ps1   # only to run the app from source
```

The tests and the build do not need the speech model. The released exe
downloads it on first run (`src/model_manager.py`); `download_model.ps1`
puts it in `models\` for running from source and verifies the same SHA-256
as `MODEL_SHA256`. If you change the model, update both.

## Commit messages and releases

A push to `main` is built and published automatically as a new GitHub release
(with the executable attached) **only if it changes something that ends up in
the app**: `src/`, `assets/`, `requirements.txt`, `scripts/build.ps1` or
`THIRD_PARTY_NOTICES.md`. Changes to docs,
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

## Errors and logging

Use `log = app_log.get(__name__)` in a module. A broad `except Exception`
must log what it caught with the traceback (`log.debug(..., exc_info=True)`
for harmless cases, `log.warning`/`log.exception` when something did not
work); ruff's `BLE` rule enforces this. Catch specific exceptions where the
failure is expected (for example `tk.TclError` or `sd.PortAudioError`). The
app writes the log to `%APPDATA%\PowerPointVoiceController\logs\app.log`.

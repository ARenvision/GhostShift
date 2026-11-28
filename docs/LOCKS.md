# Dependency locks

## Python

- Direct dependencies are pinned in `requirements.in`.
- `requirements.lock.txt` is generated with `pip-compile --generate-hashes` (output: `docs/lock-compile.txt`).
- Install with: `.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock.txt`
- Evidence: `pip install --dry-run --require-hashes -r requirements.lock.txt` reported every pin as already satisfied, EXIT=0 (`docs/lock-dryrun.txt`). The venv was not changed.
- `pyproject.toml` sets `requires-python = ">=3.14,<3.15"`.
- pip-compile printed a `--strip-extras` warning. It is informational only and does not affect the lock.

## Frontend

- `frontend/package-lock.json` is the lock. Install with `npm ci`.
- `frontend/package.json` pins every dependency and devDependency to the exact installed version (no `^`), and declares `engines.node` as `>=25 <26`.
- Evidence: `npm ls --depth=0` EXIT=0 with the pinned versions (`docs/npm-ls0.txt`).
- Note: `package-lock.json` may still record the earlier `^` ranges in its root package entry. The resolved versions are identical. Running `npm install --package-lock-only` later would sync them.

## Decisions

- Keep httpx 0.28.1 for Milestone 1. Starlette emits a `StarletteDeprecationWarning` recommending httpx2. Revisit in Milestone 2.

# Versions actually used

Source: `requirements.lock.txt` (hash-locked), `frontend/package.json`, `docs/npm-ls0.txt`, and the Owner's toolchain (DDR-1, DDR-2).

## Runtimes

| Tool | Version |
| --- | --- |
| Python | 3.14.6 |
| Node | v25.6.0 |
| npm | 11.8.0 |

## Python pins (requirements.lock.txt)

NumPy is pinned at **numpy 2.5.5**. Replay-from-seed is guaranteed only with this version (DDR-3).

| Package | Version |
| --- | --- |
| annotated-doc | 0.0.7 |
| annotated-types | 0.8.0 |
| anyio | 4.16.0 |
| build | 1.6.1 |
| certifi | 2026.10.23 |
| click | 8.5.1 |
| cloudpickle | 3.1.3 |
| colorama | 0.4.6 |
| fastapi | 0.165.0 |
| h11 | 0.16.0 |
| httpcore | 1.0.9 |
| httpx | 0.28.1 |
| hypothesis | 6.170.16 |
| idna | 3.20 |
| iniconfig | 2.3.1 |
| joblib | 1.6.0 |
| narwhals | 2.29.0 |
| numpy | 2.5.5 |
| opentelemetry-api | 1.45.2 |
| packaging | 26.3 |
| pip-licenses | 5.5.5 |
| pip-tools | 7.7.0 |
| pluggy | 1.7.0 |
| prettytable | 3.19.0 |
| pydantic | 2.14.4 |
| pydantic-core | 2.50.5 |
| pygments | 2.21.0 |
| pyproject-hooks | 1.3.3 |
| pytest | 9.2.0 |
| scikit-learn | 1.9.1 |
| scipy | 1.18.1 |
| sortedcontainers | 2.4.0 |
| starlette | 1.10.0 |
| threadpoolctl | 3.8.0 |
| typing-extensions | 4.16.0 |
| typing-inspection | 0.4.5 |
| uvicorn | 0.54.0 |
| wcwidth | 0.9.4 |
| wheel | 0.48.0 |
| pip | 26.3 |
| setuptools | 84.2.1 |

## Frontend (docs/npm-ls0.txt)

| Package | Version |
| --- | --- |
| @fontsource/barlow | 5.3.0 |
| @fontsource/ibm-plex-mono | 5.3.0 |
| @playwright/test | 1.65.1 |
| @tanstack/react-query | 5.108.1 |
| @testing-library/react | 16.3.3 |
| @types/react | 19.3.0 |
| @types/react-dom | 19.3.0 |
| @vitejs/plugin-react | 6.3.0 |
| fast-check | 4.10.3 |
| jsdom | 29.1.1 |
| react | 19.3.1 |
| react-dom | 19.3.1 |
| react-router-dom | 7.18.6 |
| recharts | 3.11.0 |
| typescript | 7.0.2 |
| vite | 8.3.8 |
| vitest | 4.1.12 |

## Lock verification

| Check | Command | Status |
| --- | --- | --- |
| Current environments (`.venv` pip freeze vs lock, `npm ls --depth=0` vs package.json) | `.venv\Scripts\python.exe scripts\verify_locks.py --current` | Passed, exit 0 (`docs/verify-locks-current.txt`) |
| Clean venv with `--require-hashes` and clean `npm ci` reproduction | `.venv\Scripts\python.exe scripts\verify_locks.py` | **Pending**, deferred to Milestone 2 verification (task 24.1) |

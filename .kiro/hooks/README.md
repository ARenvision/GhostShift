# GhostShift Kiro hooks (DDR-4)

Schema v1 files, trigger `PostFileSave`, `command` actions. The `matcher` is a regex tested against the saved file path.

| File | Runs when | Command |
| --- | --- | --- |
| `ghostshift-engine-check.json` | engine `.py` saved | pytest `backend/tests/engine` and `backend/tests/lint` |
| `ghostshift-persistence-check.json` | persistence or services `.py`/`.sql` saved | pytest `backend/tests/persistence` and `backend/tests/services` |
| `ghostshift-forecast-check.json` | forecast `.py` saved | pytest `backend/tests/forecast` |
| `ghostshift-frontend-check.json` | `frontend/src/{animation,state,components}` `.ts`/`.tsx` saved | `npm --prefix frontend run test -- --run` |

Python commands call `.venv\Scripts\python.exe` explicitly.

## Pending verification

- The working directory of command hooks is not yet verified. The commands assume the workspace root. If a hook does not run from the root, prefix each command with `cd /d C:\Contests\Ghostshift &&`.
- The stdin payload that Kiro sends to command hooks is not yet verified. The commands do not read stdin.

To verify, save a file under `backend/ghostshift/engine/` and read the hook output.

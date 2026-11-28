# GhostShift Milestone 1

Status: implementation complete and verified as recorded below. On 2026-11-27 the Owner accepted the current interface (see Interface closeout). Task 23 (Milestone 1 Owner review) and the final acceptance steps remain pending. Milestone 2 has not started.

## Launch

One-time setup on Windows, from the project root:

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock.txt
cd frontend
npm ci
npm run build
```

Launch command: `python app.py`. It hands off to `.venv\Scripts\python.exe`, serves http://127.0.0.1:8765 (`GHOSTSHIFT_PORT` overrides the port), waits for `/api/health`, then opens the browser. Launch never builds the frontend; a missing `.venv` or `frontend\dist\index.html` prints the setup commands.

Optional demonstration history: `.venv\Scripts\python.exe scripts\generate_production_history.py --count 6`. Runs created this way are labeled simulation run (generated).

Supported runtimes: Python 3.14.6 and Node 25.6.0 (`docs/VERSIONS.md`, `docs/compatibility-report.md`).

## Approved operating defaults in use

| ID | Default |
| --- | --- |
| PD-1 | Two dedicated Line_Operators and one dedicated Correction_Worker |
| PD-2 | 400-minute ideal line time (240,000 ticks) for 5,000 packages |
| PD-3 | Four Checkpoints, each with a 50 percent independent interruption probability |
| PD-4 | Additional staffing adds Correction_Workers and keeps the two Line_Operators |
| PD-5 | A small local neural network (MLP) and a rolling arithmetic-mean baseline |
| PD-6 | Local browser application: Python backend, React interface, SQLite history |

Labor figures are modeled assigned employee-hours, not measured or payroll hours.

## Completed functionality

- **Engine:** integer ticks (10 per second) through `ghostshift.engine.units`; one shift of 5,000 packages; the four Event_Phases with tie-breaks by Package ID, worker ID, then event ID; exact-fraction metrics; Staffing_Analysis with the Line-overrun and late-arrival constraints and the `ceil(L / 288,000)` capacity reference.
- **Persistence:** SQLite schema, triggers, the one-Active_Run index, numbered migrations, a unit of work that rolls back on a failed COMMIT, and comparable-history selection.
- **Services:** forecast before execution (plan, then start), plan freeze and staleness, the run lifecycle (start, pause, resume, cancel, immediate finish), committed clock samples, completion, crash recovery, and replay.
- **Forecasting:** MLP and mean baseline, forecast bounds, category forecast, forecast archive, evaluation with bounded predictions primary and raw predictions retained, and a separate walk-forward check.
- **API:** FastAPI with the Playback_Snapshot plus event cursor, SSE with `Last-Event-ID` resume and reset, summary, staffing, replay, and evaluation. Errors use `{code, message, details}`. Summaries include `plan_comparison.variance` computed at read time.
- **Launcher:** `app.py` with venv hand-off, missing-venv and missing-build messages (exit 2), the port check, and the health check before the browser opens.
- **Interface:** Planning, Live Floor, Results, and History views; buffered interpolation; snapshot reconciliation; a canvas conveyor with ghost effects per Error_Category; charts with toggleable tables; reduced-motion support; self-hosted Barlow and IBM Plex Mono; layouts for 1366x768 and 390x844.
- **Scripts:** `scripts/generate_production_history.py` (generated history through the same service path) and `scripts/verify_fresh_setup.ps1` (scripted setup, two launches, persistence check, checked shutdown).

## Verification results

Checkpoint 21 (task 21), run on 2026-11-24 against revision `dc4d610249a77e67`:

| Check | Command | Result | Log |
| --- | --- | --- | --- |
| Backend suite | `.venv\Scripts\python.exe scripts\run_checks.py checkpoint-21-backend backend/tests -q` | 508 passed, 0 failed, 0 skipped, 1 warning; `CHILD_EXIT=0`, revision unchanged | `docs/checks/checkpoint-21-backend.txt` |
| TypeScript | `npx tsc --noEmit -p .` in `frontend` | `TSC_EXIT=0` | `docs/checks/checkpoint-21-tsc.txt` |
| Frontend unit tests | `npx vitest run` in `frontend` | 24 files, 164 passed; `VITEST_EXIT=0` | `docs/checks/checkpoint-21-vitest.txt` |
| Browser tests | `npx playwright test` in `frontend` | 60 tests: 30 passed, 30 skipped, 0 failed; `PW_EXIT=0` | `docs/checks/checkpoint-21-playwright.txt` |

The backend warning is the known `StarletteDeprecationWarning` from httpx 0.28.1. The 30 Playwright skips are by design: the playback specs (6 tests) and offline-font specs (4 tests) run only in the laptop-1366x768 project. The 30 passes are 6 playback, 4 offline-font, 16 viewport (4 views in 4 viewports), and 4 static smoke tests.

Other checks for this milestone:

| Check | Result | Log |
| --- | --- | --- |
| `npm run build` after the last source change | `BUILD_EXIT=0` | `docs/checks/e2e-20-3-build.txt` |
| `npm run check:dist-fonts` (built files) | `DIST_EXIT=0`; 6 woff2 files; no remote font references | `docs/checks/e2e-20-3-dist.txt` |
| Setup script static tests | 5 distinct tests collected and passed | `docs/checks/verify-script-tests.txt` |
| Setup script guard (`-ProjectRoot C:\Contests\Ghostshift`) | `RESULT=FAIL reason=refused-dev-workspace`, `SCRIPT_EXIT=1` (expected); refused before any step | `docs/checks/verify-guard.txt` |
| Fresh-copy setup and launches (task 20.4) | `RESULT=PASS`, `SCRIPT_EXIT=0` | `docs/checks/verify-fresh-setup.txt`, `docs/checks/verify-fresh-console.txt` |
| Leftover processes after the fresh-copy run | 0 processes for the copy; 0 listeners on port 8765 | `docs/checks/verify-fresh-leftovers.txt` |

Fresh-copy run: `powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\Contests\GhostshiftFresh\scripts\verify_fresh_setup.ps1 -ProjectRoot C:\Contests\GhostshiftFresh -LogPath C:\Contests\Ghostshift\docs\checks\verify-fresh-setup.txt`. The copy was made with robocopy and excluded `.venv`, `node_modules`, `data`, `frontend\dist`, and `docs` (`docs/checks/verify-copy.txt`). Every setup step exited 0: venv creation, `pip install --require-hashes`, `npm ci` (157 packages, 0 vulnerabilities), `npm run build`, and seeding 2 generated runs. Both launches answered `/api/health`, and both read `used_count=2` with the same two run IDs, so history persisted across the restart.

Shutdown: for launch 1, taskkill returned exit 128 (process not found) for the recorded PID 16820. The script then confirmed that the PID had exited and port 8765 was free. For launch 2, taskkill returned 0. The later leftover check found nothing. The explanation for exit 128 is unconfirmed: the recorded `python` PID may have been an intermediate launcher that had already exited while the uvicorn server ran as a separate process (PID 19720 in the launch log).

## First-run Planning correction (before Owner review)

Requested by the Owner after the Planning-screen trace. The approved values (PD-1 to PD-6) are unchanged.

- **Empty history:** the create form selects "Use entered targets" and explains that targets must be supplied to start the first simulation. The five fields start empty and are never prefilled from a prediction. Each is validated as a number of zero or more, and the message names every missing or invalid field. The form uses its own validation (noValidate) because the browser's min check blocked submission without a message.
- **Forecast choices:** Baseline needs at least 1 completed comparable run. Neural needs at least 5 and is still subject to backend availability. The minimums come from GET /api/config (forecast_requirements, from BASELINE_MIN_RUNS and MIN_COMPARABLE_RUNS). Unavailable choices are disabled and show their requirement. When history exists, Baseline is the default if it is available.
- **Target origin:** the plan view returns target_origin and initial_target_origin. Forecast bases show that the targets were copied from the forecast, a prediction. Entered targets of generated runs are shown as script-generated (nominal values from scripts/generate_production_history.py). All other entered targets are shown as "Stored targets", because the records do not say who entered them. The label "Entered by the planner" was removed; the entered basis is labeled "Your targets".
- **Fixed settings:** the section is titled "Fixed simulation settings" and adds a list of how each run is simulated. Values are unchanged.
- **Files:** backend/ghostshift/forecast/baseline.py, backend/ghostshift/api/routers/config.py, backend/ghostshift/api/routers/plans.py, scripts/e2e_server.py (--seed-count), frontend/src/api/types.ts, frontend/src/views/PlanningView.tsx and PlanningView.test.tsx; new: frontend/src/views/planningLabels.ts, frontend/src/views/TargetEditor.tsx, backend/tests/api/test_first_run_workflow.py, frontend/playwright.firstrun.config.ts, frontend/e2e-firstrun/first-run.spec.ts.

Results on 2026-11-24, backend revision 462e773e72138515, logs in docs/checks:

| Check | Result | Log |
|---|---|---|
| Backend full suite | 511 passed, DONE EXIT=0 | firstrun-backend-all.txt |
| Backend api, scripts and lint | 117 passed, DONE EXIT=0 | firstrun-backend.txt |
| tsc | TSC_EXIT=0 | firstrun-tsc-b.txt |
| Vitest, Planning view | 16 passed | firstrun-planning-vitest-c.txt |
| Vitest, all | 24 files, 171 passed | firstrun-vitest-all.txt |
| Build | BUILD_EXIT=0 | firstrun-build.txt |
| Playwright, main suite | 30 passed, 30 skipped, PW_EXIT=0 | firstrun-playwright.txt |
| Playwright, empty history (port 8767, 0 seeded runs) | 1 passed, PW_EXIT=0 | firstrun-e2e.txt |

The empty-history browser check covers entered targets, an empty submit refused with a message, creation, start, immediate finish, the run in History, and then Baseline enabled (and default) with Neural still disabled after one completed run. The API test also covers Neural becoming available at 5 runs.

## Interface closeout (Clarifications 22 and 23)

**Owner acceptance.** On 2026-11-27 the Owner reviewed and accepted the current Warehouse, planning, Results, History, and How to use guide interface. This acceptance covers the interface only. It does not establish that the full workflow, deployment, demo video, or submission is complete, so task 23 stays pending.

**Final fixes made outside Kiro.** The last frontend fixes were made outside Kiro and delivered through `fix-warehouse.cjs` in the project root. They are kept as delivered. They cover:

- The Warehouse layout, with planning access visible in every Warehouse state.
- The updated planning presentation and the explanation of Neural forecast availability.
- History charts in chronological (completion) order, with clearer category labeling.
- Cleaner Results text formatting.
- Start fresh and Restore at the top of the Warehouse page, including the live view. They use the existing confirmation and archive workflow (DDR-18); backend behavior is unchanged.

**Deferred by the Owner.** Clearing completed runs separately (without Start fresh) was intentionally deferred. It is not implemented and is not a submission blocker.

**Task status.** Tasks 22.2 to 22.7 and 22.9 to 22.13 are marked complete, based on existing evidence and the Owner's acceptance. Task 22.8 stays open: the Demo-speed measurements are recorded in `docs/checks/` (for example the DEMO_MEASURE lines in the Playwright logs), but this document has no playback-performance section with the values listed in Requirement 30.19. Task 23 stays pending.

**Verification evidence.**

- **Latest checks, on the external fixes (performed outside Kiro):** targeted component tests, browser checks with simulated API responses, TypeScript checks, and successful production builds on the updated frontend. The TypeScript check excluded the units test whose backend fixture was unavailable. The updated installer was also exercised on an isolated project copy. These checks did not use the Owner's live database or the real backend workflow, so they are not Owner-machine validation.

**Earlier Kiro evidence** (recorded in `docs/checks/`, from before `fix-warehouse.cjs`; historical, not the latest results for the external fixes):

- Last frontend results before the external fixes: TypeScript EXIT=0 (`c22-13-tsc-e.txt`), Warehouse and live-floor component tests 4 files and 24 tests passed (`c22-13-vitest-e.txt`), production build EXIT=0 (`c22-13-build-g.txt`). The component tests use a mocked fetch and are not backend validation.
- Last full Vitest run: 31 files and 206 tests passed (`c22-13-vitest-c.txt`), before the final banner and layout edits.
- Browser: the last focused run (`c22-13-wh-final.txt`) passed the 1366x768 layout-fit check. The paused-banner test (i) failed on its width measurement, which divided by the window width instead of the Warehouse content width, and test (j) at 1867x827 did not run. A corrected rerun was interrupted before it reported. Browser tests use isolated temporary databases on ports 8766 to 8768.
- Read-only owner-copy check (`c22-13-owner-copy.txt`): 1 passed; the copy showed the Idle state, so it did not exercise a paused run.
- Backend: workspace and API tests 50 passed (`ws-fix.txt`), including the Windows Restore lock reproduction. The full backend suite had 535 passed and 1 failed on the unit lint (`ws-fix-full.txt`); the lint fix then passed on its own (`ws-fix-lint.txt`). The full backend suite was not rerun after that fix.

## Steering and hooks

- `.kiro/steering/`: `product-scope.md`, `units-and-accounting.md`, `forecast-isolation.md`, `launch-behavior.md`.
- `.kiro/hooks/`: `ghostshift-engine-check.json`, `ghostshift-persistence-check.json`, `ghostshift-forecast-check.json` (Python test runs on save), and `ghostshift-frontend-check.json` (vitest on save under `frontend/src/animation`, `state`, and `components`). All four are active at the end of the milestone. They were paused during some runs so each check had a single execution owner (`docs/checks/hooks-toggle.txt`).
- Test runner: `scripts/run_checks.py` writes `docs/checks/<label>.txt` and appends to `docs/checks/ledger.txt`.

## Outstanding manual and pending checks

- **Browser opening:** not observed. `app.py` calls `webbrowser.open` after `/api/health` answers, and the setup script records `BROWSER_OPEN=pending-manual-confirmation`. The Owner needs to confirm that a browser tab opens on `python app.py`.
- **Clean Windows user profile:** the fresh setup ran in a clean project copy on this machine, with warm pip and npm caches, not in a clean user profile.
- **Real-launch port-conflict and missing-build checks (exit 2):** covered by launcher unit tests only; the real launch checks are task 24.4.
- **Hook firing behavior** (working directory and payload of Kiro command hooks): not recorded; task 24.4.
- **Clean-environment lock reproduction:** deferred to task 24.1. `scripts/verify_locks.py --current` passed earlier (`docs/verify-locks-current.txt`).
- **License check and the MIT license:** task 26.4. MIT is recommended, pending Owner approval.
- **Task 1.4** (compatibility integration test) is optional and was not done.
- **Next validation step:** the Owner-machine workflow walkthrough in the next item. Run further checks only to address a specific failure or unresolved concern.
- **Task 23 and final acceptance:** an end-to-end workflow walkthrough on the Owner's machine, deployment, the demo video, and the submission are still pending. The Owner's interface acceptance does not cover them.

## Known issues and limitations

- API gaps shown by the views. The frontend computes none of these values:
  - No API field states the category forecast method; the History view shows fixed text from the design.
  - Labor is not a plan or forecast outcome, so the Results view shows actual labor only.
  - There is no overtime figure for the minimum staffing, so that comparison uses completion time.
  - The Line-overrun constraint identifies no package; the late-arrival constraint does.
  - There is no current-plan endpoint; the Planning view uses the newest planned run.
  - Small-sample and experimental flags come only from `/api/evaluation`, and the numeric forecast bounds are not in the API.
- Immediate finish is disabled while paused, because `/finish` completes only a running Run; the view shows Resume to finish immediately.
- The neural forecast needs 5 comparable runs, so the first 5 generated runs are not scored in the evaluation.
- httpx 0.28.1 emits a `StarletteDeprecationWarning` in tests; kept for Milestone 1.
- The frontend bundle is 829 kB, over the Vite 500 kB warning.
- The SSE stream also polls the committed Run row every 5 seconds to pick up changes made outside the clock.
- Tooling: late in the milestone, sub-agent file writes stopped reaching disk. The remaining files (the task 20.3 edits, `scripts/verify_fresh_setup.ps1`, its test, and this document) were written with the one-off helpers `docs/checks/apply_edit.ps1` and `docs/checks/write_file.ps1` under Owner approval. The clean copy `C:\Contests\GhostshiftFresh` is still on disk and can be deleted.

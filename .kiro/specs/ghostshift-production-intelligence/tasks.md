# Implementation Plan: GhostShift Production Intelligence

## Overview

This plan implements GhostShift in the order set by the Owner: environment setup and the Python 3.14 / Node 25 compatibility check (DDR-1), dependency locks (DDR-2), steering and hooks (DDR-12, DDR-4), the engine (units first), persistence, services, forecaster, API, launcher, frontend, generated history, and end-to-end checks. It then adds the Milestone 1 completion checkpoint, Milestone 2 verification, and Milestone 3 refinement and submission preparation. Each milestone needs Owner review before the next one starts (Requirement 21.8). PD-1 through PD-6 are approved operating defaults for Milestone 1.

Implementation language: **Python 3.14** for the backend (FastAPI, SQLite, NumPy, scikit-learn, Hypothesis) and **TypeScript** with React for the frontend (Vite, Vitest, fast-check, Playwright). The design uses these concrete languages, so no language question applies.

Conventions that apply to every task:

- Python install, test, script, and hook commands use the project interpreter `.venv\Scripts\python.exe`. The normal application launch is plain `python app.py`, which hands off to the project interpreter (task 16). Node packages install into local `frontend\node_modules`. The shell is `cmd.exe`. Use `powershell.exe -NoProfile -Command "..."` only when PowerShell is needed.
- Hand-calculated fixtures (F1 to F16, DDR-8) are written and passing before the broad Hypothesis property tests of the same component (Requirement 20.1).
- Tasks that depend on PD-1 to PD-6 are labeled **(approved operating default PD-n)** (Requirement 1.10).
- Every property test carries the comment `Feature: ghostshift-production-intelligence, Property N: <title>`.
- All planned correctness tests (property-based, integration, and unit tests) are required. The only optional sub-task is the compatibility-report self-test in task 1.4 (`*`).
- No task may modify `requirements.md` or `design.md`. Results of checks (compatibility, licenses, verification) go into `docs/`.

## Tasks

- [x] 1. Environment setup and compatibility check (DDR-1, first task group)
  - [x] 1.1 Create the isolated Python environment and install the selected Python dependencies
    - Record `python --version`, `node --version`, `npm --version` first.
    - Run `python -m venv .venv`, then `.venv\Scripts\python.exe -m pip install --upgrade pip`.
    - Run `.venv\Scripts\python.exe -m pip install --only-binary=:all: numpy scikit-learn scipy`. A required source build counts as a recorded failure.
    - Install `fastapi uvicorn pydantic pytest hypothesis httpx pip-tools pip-licenses` with the project interpreter.
    - Run the import check (DDR-1 step 6) and `.venv\Scripts\python.exe -m pytest --version`. Save each command, exit code, and full error text to a working log that task 1.3 turns into the report.
    - _Requirements: 19.1, 19.10, 19.11, 19.12, 21.1, 25.2_
  - [x] 1.2 Install the selected frontend dependencies into local node_modules and run the frontend smoke steps
    - In `frontend`, create `package.json` and run `npm install` for React, React DOM, React Router, TanStack Query, Recharts, Vite, TypeScript, Vitest, React Testing Library, fast-check, Playwright, `@fontsource/barlow`, and `@fontsource/ibm-plex-mono`. Nothing is installed globally.
    - Run `npm ls`, a trivial `npm run build`, a trivial `npm test -- --run`, and `npx playwright install chromium` with one Playwright smoke test (DDR-1 steps 9 and 10).
    - Append every command, exit code, package, version, and error text to the working log. Record peer-dependency or `engines` warnings as warnings, not failures.
    - _Requirements: 19.2, 19.10, 19.11, 21.1, 25.2_
  - [x] 1.3 Write `scripts/check_compat.py` and the compatibility report `docs/compatibility-report.md`
    - The script performs DDR-1 steps 1 to 10 using `.venv\Scripts\python.exe`, including the smoke script (MLPRegressor fit with the Requirement 13.2 parameters, `Generator(PCG64(SeedSequence(1).spawn(4)[0]))`, a test uvicorn start, one Hypothesis test).
    - The report lists, per step, the exact command, exit code, package and version, and the exact error or warning text, followed by a "Result" line. It notes that Node 25 is a non-LTS line as information only.
    - Run the script and commit the generated report with the actual results.
    - _Requirements: 19.10, 19.11, 19.12, 20.34, 21.1, 25.2_
  - [ ]* 1.4 Write the integration test `test_compat_report` for the compatibility check
    - Run the script in a temporary copy of the project and assert that the report exists, lists each command with exit code and error text, and contains a "Result" line. Mark the test slow.
    - _Requirements: 19.10, 19.11, 19.12, 20.34_

- [x] 2. Checkpoint - Compatibility gate (stop and ask the Owner only on a recorded failure)
  - Read `docs/compatibility-report.md`. If it records no concrete failure, Python 3.14.x and Node 25.x are the supported runtimes. Continue.
  - Only if a concrete failure is recorded (package, version, command, error text), stop and ask the Owner to approve the fallback runtime (proposed: Python 3.12 and Node 22 LTS) using the user_input tool. Do not switch runtimes without that approval. Otherwise continue without asking.
  - This gate blocks every later task: all tasks numbered 3 and above depend on it.
  - _Requirements: 19.10, 19.11, 21.1, 25.2, 25.11_

- [x] 3. Project skeleton and dependency locks (DDR-2)
  - [x] 3.1 Create the project skeleton
    - Create `pyproject.toml` (pytest configuration, `pythonpath`), `.gitignore` (`.venv/`, `data/`, `frontend/dist/`, `frontend/node_modules/`, caches), the `backend/ghostshift/` package tree (`engine`, `forecast`, `persistence`, `services`, `api`), the `backend/tests/` tree (`engine`, `forecast`, `persistence`, `services`, `api`, `lint`, `fixtures`), `docs/`, and `scripts/`.
    - Keep the `.kiro` directory tracked. Ensure runtime data goes to `<project>/data/`, outside tracked source.
    - _Requirements: 19.13, 19.14, 22.2_
  - [x] 3.2 Create dependency locks for Python and the frontend
    - Write `requirements.in` with the direct dependencies. Compile `requirements.lock.txt` with `.venv\Scripts\python.exe -m piptools compile --generate-hashes`. Install from it with `--require-hashes`.
    - Commit `frontend/package-lock.json` and install with `npm ci`.
    - Set `requires-python` and `engines` to the series verified by task 1.3.
    - _Requirements: 19.3, 19.12, 25.3_
  - [x] 3.3 Write `scripts/verify_locks.py` and `docs/VERSIONS.md`
    - The script creates a clean venv with the same base interpreter, installs from the lock, and compares `pip freeze` with the lock. It runs `npm ci` in a clean copy and compares `npm ls --all --json` with the lock. A mismatch fails the script.
    - Generate `docs/VERSIONS.md` with the versions actually used.
    - _Requirements: 19.3, 25.3_

- [x] 4. Steering files and Kiro hooks (DDR-12, DDR-4)
  - [x] 4.1 Write the steering files in `.kiro/steering/`
    - Create `product-scope.md`, `units-and-accounting.md`, `forecast-isolation.md`, and `launch-behavior.md`. Keep each short. Cover scope (5,000 packages, PD tags as approved operating defaults), units (ticks, 10 per second, "modeled assigned employee-hours"), accounting invariants (four states sum to 5,000), forecasting isolation (no seed, no future data, no replay or what-if in history), and the launch command `python app.py` (test, install, and hook commands use `.venv\Scripts\python.exe`).
    - _Requirements: 21.2, 1.10_
  - [x] 4.2 Create the Kiro hooks in `.kiro/hooks/*.json` using the v1 schema
    - Create `ghostshift-engine-check.json`, `ghostshift-persistence-check.json`, `ghostshift-forecast-check.json`, and `ghostshift-frontend-check.json` with `"version": "v1"`, trigger `PostFileSave`, the matchers listed in DDR-4, and `command` actions.
    - The Python hooks run targeted pytest through `.venv\Scripts\python.exe -m pytest ... -q -x` when engine, persistence and services, or forecast files change. The frontend hook runs `npm --prefix frontend run test -- --run`.
    - Whether command hooks run from the workspace root is pending verification. If not, prefix each command with `cd /d <project path> &&`.
    - _Requirements: 21.3, 25.4, 19.12_
  - [x] 4.3 Write `scripts/validate_hooks.py` and its test
    - Check the JSON shape (`version`, `hooks`, `name`, `trigger`, `matcher`, `action`) and that each matcher matches the intended paths and no others. Check that every Python command names `.venv\Scripts\python.exe`.
    - _Requirements: 21.3, 25.4_

- [x] 5. Engine units module (Requirement 26, DDR-8, first engine task)
  - [x] 5.1 Implement `backend/ghostshift/engine/units.py` and the golden-vector file
    - Define `TICKS_PER_SECOND`, `TICKS_PER_MINUTE`, `TICKS_PER_HOUR`, `SHIFT_TICKS`, `SHIFT_SECONDS`, `IDEAL_LINE_TICKS` (approved operating default PD-2), `ticks_to_seconds`, `ticks_to_minutes`, `ticks_to_employee_hours` (all `Fraction`), `seconds_to_ticks`, `minutes_to_ticks` (integer result required), and `ticks_to_minutes_float` (the only float boundary).
    - Write `backend/tests/fixtures/units_golden.json` (for example ticks 600, 36,000, 240,000, 288,000 and their converted values) for the later `units.ts` check.
    - _Requirements: 26.1, 26.2, 26.3, 26.4, 26.5, 7.8, 23.11, 25.8_
  - [x] 5.2 Write the no-inline-conversion-literals lint test and the float scan
    - Create `backend/tests/lint/test_no_inline_units.py` as a single non-parameterized test (or a session-scoped fixture) that runs once per test-suite execution and is never invoked from inside a property test. Parse every `.py` under `backend/ghostshift` except `engine/units.py` with `ast`. Fail on the constants 3600, 36000, 28800, 288000, 240000 and on `*`, `/`, `//` with the constant 60, 600, or 10 as a conversion factor. Add a regular-expression scan of `frontend/src` except `units.ts` (active once the frontend exists). List each offending file and line.
    - Add a float scan: no float literals or `float(` calls in `ghostshift/engine` outside `units.py` and display formatting.
    - _Requirements: 26.7, 7.8, 20.28, 25.8_
  - [x] 5.3 Write unit tests for the F13 and F14 conversion fixtures
    - Assert 10 ticks = 1 s, 600 ticks = 1 min, 36,000 ticks = 1 employee-hour, 288,000 ticks = 28,800 s = 480 min = 8 h, 240,000 ticks = 400 min, `E = 5,700 / 600 = 9.5`, and 400 minutes with two Line_Operators gives 13.333333 modeled assigned employee-hours (approved operating defaults PD-1 and PD-2).
    - _Requirements: 26.1, 26.2, 26.3, 26.4, 26.5, 26.6, 20.28_
  - [x] 5.4 Write property test for unit conversions
    - **Property 28: Unit conversions and no inline conversion literals**
    - Cover exact `Fraction` identities, whole-second and whole-minute round trips, the `SHIFT_TICKS` and `IDEAL_LINE_TICKS` equivalences, and `k * t / 36,000` labor. These randomized Hypothesis tests cover conversion arithmetic only. The static no-inline-literal lint (task 5.2) runs once per suite execution and is not invoked from the property.
    - **Validates: Requirements 26.1, 26.2, 26.3, 26.4, 26.5, 26.6, 26.7, 20.28, 7.8**

- [x] 6. Configuration, realization, streams, and Test_Configuration kit
  - [x] 6.1 Implement `engine/config.py`
    - Define `ScenarioSpec` (5,000 packages, `line_interval_ticks = 48`, 2 Line_Operators, 1 Correction_Worker, `slowdown_speed = Fraction(1, 2)`; approved operating defaults PD-1, PD-2), `NORMAL_SCENARIO`, `InterruptionSpec`, `DefectSpec`, `Realization`, the eight Error_Category names, and the interruption type duration ranges as range tuples. Validate that slowdown work stays integer.
    - _Requirements: 1.1, 1.2, 1.3, 1.5, 1.6, 1.7, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 6.2, 6.3, 6.4, 6.5, 6.6, 6.19_
  - [x] 6.2 Implement `engine/realization.py` with seeded independent streams
    - Implement `draw_realization(root_seed)` using `SeedSequence(root_seed).spawn(4)` and `Generator(PCG64)` for defects, categories, durations, and equipment, in the fixed draw order of the design (all three equipment draws per checkpoint, even when no interruption occurs). Assign event IDs 1..k in ascending checkpoint order. Apply the 50% checkpoint probability (approved operating default PD-3). Add a canonical realization hash and the `rng_details` record (DDR-3).
    - The model seed of the Forecaster is not derived from the Root_Seed.
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 5.1, 5.2, 5.5, 6.1, 6.2, 23.9_
  - [x] 6.3 Implement `engine/testkit.py` (`build_fixture`)
    - Build Test_Configurations that skip the production range checks (zero defects, out-of-range durations, long stops, large line intervals) and still validate structure (unique IDs, IDs within `package_count`, non-overlapping interruptions). Production code builds only through `draw_realization`.
    - _Requirements: 9.15, 20.8, 20.9, 29.1, 25.10_
  - [x] 6.4 Write property test for realization ranges and category accounting
    - **Property 2: Realization ranges and category accounting**
    - **Validates: Requirements 1.4, 1.5, 1.6, 2.2, 2.3, 2.4, 2.6, 2.7, 3.9, 20.3, 20.4**
  - [x] 6.5 Write property test for interruption realization structure
    - **Property 3: Interruption realization structure**
    - **Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.13, 6.14, 23.9**
  - [x] 6.6 Write property test for stream independence (random-stream behavior)
    - **Property 4: Stream independence**
    - **Validates: Requirements 5.1**
  - [x] 6.7 Write the golden realization hash test
    - Commit `backend/tests/fixtures/golden_realization.sha256` for a fixed Root_Seed. The test fails if NumPy changes the stream. Also add a statistical sanity example for category and interruption-type frequencies (1/8 and 1/4).
    - _Requirements: 5.3, 5.6, 25.2, 2.5, 6.2_

- [x] 7. Four-phase simulation with tie-breaks and hand-calculated fixtures
  - [x] 7.1 Implement `engine/simulate.py`
    - Implement the work-ledger line timing, the four Event_Phases (a) corrections then recoveries, (b) releases and Inspection, (c) interruptions, (d) FIFO assignment to the lowest idle worker, with the tie-break rules of Requirement 23. All values are integer ticks. Package release equals Inspection instant.
    - Handle empty schedules without special cases: `T_finish = max(T_line, max(finishes, default=0))` (never `max()` of an empty sequence). Record interruptions with event ID, type, start, end, and delay. Slowdown preserves partial progress.
    - Produce the immutable `Timeline` with per-package release, category, duration, worker, start, finish, and the ordered event list.
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 6.7, 6.8, 6.9, 6.10, 6.11, 6.12, 6.13, 6.18, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 23.1, 23.2, 23.3, 23.4, 23.5, 23.6, 23.7, 23.8, 23.10, 23.11, 29.1_
  - [x] 7.2 Implement `engine/snapshot.py`
    - Implement `snapshot(tl, t_ticks)` giving the four package-state counts, processed and detected counts, per-category counts, corrections completed, interruptions started, queue, workers, and line state after all events at or before the tick. Include acceptances at exactly the queried tick.
    - _Requirements: 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 8.7, 17.3, 17.4_
  - [x] 7.3 Write fixture tests F2 and F3 (FIFO, concurrency, same-instant free-then-queue)
    - F2: defects at packages 10, 11, 12 with durations 1,200, 3,000, 1,500 for `r = 1` and `r = 2`, with the hand-calculated starts and finishes. F3: packages 1 and 26 where the worker frees at tick 1,248 and package 26 is released at the same tick, so phase (a), (b), (d) order applies.
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 20.5, 20.25_
  - [x] 7.4 Write fixture tests F4, F5, and F6 (Full_Stop and Production_Slowdown)
    - F4: Conveyor_Jam of 3,000 ticks after package 1,000 gives `T_line = 243,000`. F5: slowdown of 6,000 ticks gives 62 releases at 96-tick spacing and a release 24 ticks after the slowdown end. F6: slowdown of 12,000 ticks ends at a release instant, so phase (a) precedes phase (b). Assert the exact full-stop and slowdown examples (approved operating defaults PD-2, PD-3).
    - _Requirements: 6.3, 6.7, 6.8, 6.9, 6.10, 6.15, 6.16, 6.17, 20.6, 23.5_
  - [x] 7.5 Write fixture test F7 (every simultaneous-event tie-break)
    - Choose the two durations by hand so that two completions on workers 1 and 2 end at the same tick, and recompute by hand. Cover ascending worker ID completions, completions before recoveries, recoveries ordered by Interruption event ID, releases by Package ID, interruptions by event ID, FIFO ties by Package ID, and lowest-worker assignment. Record the derivation in the fixture file.
    - _Requirements: 23.2, 23.3, 23.4, 23.5, 23.6, 23.7, 23.8, 20.25_
  - [x] 7.6 Write property test for package conservation and state exclusivity
    - **Property 1: Package conservation and state exclusivity**
    - **Validates: Requirements 2.1, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 20.2**
  - [x] 7.7 Write property test for line timing identity and interruption behavior
    - **Property 6: Line timing identity and interruption behavior** (approved operating defaults PD-2, PD-3)
    - **Validates: Requirements 6.7, 6.8, 6.9, 6.10, 6.15, 6.16, 6.17, 20.6, 23.11**
  - [x] 7.8 Write property test for FIFO assignment and worker concurrency
    - **Property 7: FIFO assignment and worker concurrency**
    - Compare with an independent reference schedule implementation, including zero-defect fixtures and `r` from 1 to `max(n, 1)`.
    - **Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 6.11, 20.5, 23.7, 23.8**
  - [x] 7.9 Write property test for same-instant ordering and mode independence
    - **Property 9: Same-instant ordering is deterministic and mode-independent**
    - Include stop-serialize-resume equality and `build_fixture` generators that force simultaneous events.
    - **Validates: Requirements 23.1, 23.2, 23.3, 23.4, 23.5, 23.6, 23.7, 23.8, 23.10, 6.18, 11.12, 20.25**

- [x] 8. Metrics and zero-defect handling
  - [x] 8.1 Implement `engine/metrics.py` with `safe_ratio`
    - Implement correction effort, modeled assigned line and correction labor (approved operating default PD-1), idle time, elapsed and employee overtime, shift throughput (accepted at 288,000 ticks inclusive), line availability, schedule efficiency (approved operating default PD-2), correction utilization, and queue peak, all through `units` helpers and `Fraction`. Keep exact numerator and denominator in `metrics_json`.
    - `safe_ratio(numerator, denominator)` returns `Fraction(0)` with `empty_schedule=True` when `L == 0`, and applies to every ratio whose divisor is `L` or `r * T_finish`. Utilization label is "no corrections scheduled".
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11, 29.1, 29.3, 29.4_
  - [x] 8.2 Write fixture tests F1, F11, F14, and the F10b shift-end throughput check
    - F1: zero defects, no interruptions, `r = 1` and `r = 3`: `T_finish = T_line = 240,000`, `L = 0`, effort 0, availability 1, efficiency 1, utilization 0 with `empty_schedule`, no exception. F11: labor 13.333333, 6.666667, 0.158333, idle 6.508333, utilization 0.02375. F10b (Test_Configuration with `line_interval_ticks = 57`, so package 5,000 releases at tick 285,000, one defect at package 5,000 with a 3,000-tick correction finishing at tick 288,000): acceptance at exactly 288,000 ticks counts (inclusive), `accepted(288,000) = 5,000`, throughput 625 packages/hour.
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.7, 8.10, 20.6, 20.7, 20.28, 20.31, 20.32, 29.1, 29.3_
  - [x] 8.3 Write property test for labor and performance metric reconciliation
    - **Property 8: Labor and performance metric reconciliation**
    - Reconcile against an independent per-worker interval sum that does not use the production formulas.
    - **Validates: Requirements 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11, 8.13, 20.7, 20.32**
  - [x] 8.4 Write property test for zero-defect and empty-schedule safety
    - **Property 32: Zero-defect and empty-schedule safety**
    - Vary `r`, `line_interval_ticks`, and use interruption-free zero-defect fixtures. Assert no division by zero and no `min()` or `max()` of an empty sequence.
    - **Validates: Requirements 29.1, 29.2, 29.3, 29.4, 20.31**

- [x] 9. Staffing analysis with feasibility checks
  - [x] 9.1 Implement `engine/staffing.py`
    - Implement `correction_schedule` and `staffing_analysis` with the line-overrun check (`T_line > 288,000`), the late-arrival check (`arrival + duration > 288,000`, equality is on time), the linear search over `r` from 1 to `max(n, 1)` reusing the original arrivals and durations, additional employees `r_min - 1` (approved operating default PD-4), the `ceil(L / 288,000)` capacity reference (0 when `L = 0`), and the constraint results that never present a staff count as sufficient. Zero defects return `r_min = 1` and 0 additional employees.
    - _Requirements: 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.11, 9.15, 29.2_
  - [x] 9.2 Write fixture tests F8, F9, F10, and F10b through Test_Configurations
    - F8 (`line_interval_ticks = 56`, three late defects of 3,000 ticks): `r_min = 2` while the capacity reference is 1. F9 (`line_interval_ticks = 58`): `line_overrun`. F10 (Test_Configuration with `line_interval_ticks = 57`, package 5,000 releases at tick 285,000, one defect at package 5,000 with a 3,300-tick correction finishing late at tick 288,300): `late_arrival` reported for package 5,000 for every `r`, and no staff count is presented as sufficient. F10b (same configuration, 3,000-tick correction finishing exactly at shift end, tick 288,000): no `late_arrival`, `r_min = 1`, accepted at tick 288,000 = 5,000 (inclusive), throughput 625 packages/hour.
    - _Requirements: 9.4, 9.5, 9.6, 9.8, 9.9, 9.11, 9.15, 20.8, 20.9, 20.32_
  - [x] 9.3 Write property test for staffing minimality, feasibility, and monotonicity
    - **Property 10: Staffing minimality, feasibility, and monotonicity**
    - **Validates: Requirements 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.15, 20.8, 20.9**

- [x] 10. Checkpoint - Engine complete
  - Run `.venv\Scripts\python.exe -m pytest backend/tests/engine backend/tests/lint -q`. If all pass, continue. If a failure cannot be fixed, stop and report.
  - _Requirements: 20.1, 20.2, 20.5, 20.6, 20.25_

- [x] 11. Persistence layer (schema, triggers, one-Active_Run index, migrations)
  - [x] 11.1 Write the initial schema and migration runner
    - Create `persistence/schema/0001_initial.sql` with the tables of the design (`schema_migration`, `ledger`, `config_snapshot`, `plan`, `plan_change`, `forecast`, `forecast_value`, `forecast_category`, `run`, `package`, `interruption`, `run_event`, `run_summary`, `staffing_analysis`, `whatif_result`) with `_ticks` and `_min` naming, schema versions, and stable IDs. Implement `migrate.py` applying numbered files in order inside a transaction, recording `schema_migration` and `PRAGMA user_version`.
    - _Requirements: 11.1, 11.18, 11.19, 5.2, 7.9, 24.2_
  - [x] 11.2 Implement the connection factory, `unit_of_work`, and repositories
    - Connections set WAL, `foreign_keys=ON`, `synchronous=NORMAL`, `busy_timeout=5000`. `unit_of_work(write=True)` issues `BEGIN IMMEDIATE`, commits on success, and rolls back on exception. Implement `ConfigRepo`, `PlanRepo`, `ForecastRepo`, `RunRepo`, `TimelineRepo`, `SummaryRepo`, `AnalysisRepo`. Repositories never commit. Resolve the database path from the project location (`data/ghostshift.sqlite3`).
    - _Requirements: 11.18, 11.20, 19.13, 19.14, 19.15_
  - [x] 11.3 Add the triggers: immutability, state transitions, completion, and plan freeze
    - Add `BEFORE UPDATE` and `BEFORE DELETE` aborts on `forecast`, `forecast_value`, `forecast_category`, `package`, `interruption`, `run_event`, `run_summary`, and on protected `run` columns (`root_seed`, `realization_hash`, `plan_id`).
    - Add the Run_State transition trigger, the completion triggers (summary must exist, summary only for a running Run), and the plan freeze triggers `plan_freeze_insert_change`, `plan_freeze_update`, the immutable-column trigger, `plan_change_append_only`, and `plan_frozen_at_start` (all raising `PLAN_FROZEN` where specified).
    - _Requirements: 11.2, 11.3, 11.5, 11.6, 11.14, 11.20, 15.2, 28.1, 28.2, 28.3_
  - [x] 11.4 Add the one-Active_Run unique index and the comparable-history query
    - Add `CREATE UNIQUE INDEX one_active_run ON run((1)) WHERE state IN ('running','paused')`. Implement the comparable-history query (completed Runs of the matching `comparable_key`, ordered by `completion_seq`, latest N, returned oldest first) used for both display and the Forecast_Fingerprint. `comparable_key` includes volume, line speed, Staffing_Configuration, distributions, interruption configuration, and engine major version. Cancelled, failed, running, paused, and planned Runs, replays, and what-ifs are never returned.
    - _Requirements: 11.4, 11.15, 12.1, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 12.11, 11.21_
  - [x] 11.5 Write migration tests
    - Apply migrations to an empty database, verify order, `schema_migration`, `PRAGMA user_version`, and that re-running is a no-op.
    - _Requirements: 11.18, 11.19_
  - [x] 11.6 Write trigger tests for immutability, transitions, completion, and plan freeze
    - Direct `UPDATE` and `DELETE` on immutable tables fail. Every transition not listed in Requirement 11.2 fails. A second Active_Run insert fails through the index. `UPDATE plan` and `INSERT INTO plan_change` for a Run that is not `planned` fail with `PLAN_FROZEN`. `plan_change` is append-only.
    - _Requirements: 11.2, 11.3, 11.4, 11.5, 15.2, 20.20, 20.21, 28.3_
  - [x] 11.7 Write property test for persistence and serialization round trip
    - **Property 24: Persistence and serialization round trip**
    - **Validates: Requirements 5.2, 7.8, 7.9, 15.1, 11.19**

- [x] 12. Application services (plan, start, clock, lifecycle, completion, recovery, replay)
  - [x] 12.1 Implement `services/plans.py`: plan creation (T1), Forecast_Fingerprint, and refresh
    - `create_plan` reads a consistent history snapshot, obtains forecasts through a `ForecastProvider` interface (wired to the real Forecaster in task 13.6), and commits the Plan, both forecasts or their availability reasons, history IDs, configuration, fingerprint, and a `planned` Run in one `BEGIN IMMEDIATE` transaction. The Realization is not generated here. Assert `spec == NORMAL_SCENARIO`.
    - `Forecast_Fingerprint = sha256(canonical_json({config_fingerprint, window_length, history_run_ids}))`. `stale` is a derived flag. `refresh` creates a new Plan, supersedes the older `planned` Run (`planned -> cancelled`), and keeps the older forecasts archived.
    - _Requirements: 10.1, 10.2, 10.4, 10.5, 10.6, 10.7, 10.12, 10.16, 10.17, 1.11, 12.2, 12.3_
  - [x] 12.2 Implement plan target edits with plan freeze (`PLAN_FROZEN`)
    - `edit_targets` runs `BEGIN IMMEDIATE`, reads the Run state, returns `PLAN_FROZEN` without any write unless `planned`, and otherwise appends a `plan_change` row and updates the Plan in the same transaction. `initial_*` columns never change.
    - _Requirements: 10.3, 28.1, 28.2, 28.3_
  - [x] 12.3 Implement `RunService.start` (T2) with the atomic stale check
    - In one `BEGIN IMMEDIATE` transaction: reject `ALREADY_STARTED` (running, paused, completed), `ILLEGAL_TRANSITION` (cancelled, failed), `ACTIVE_RUN_EXISTS`, and `STALE_FORECAST` (fingerprint recomputed over configuration, window length, and eligible history IDs). Only then draw the Realization from a fresh 128-bit Root_Seed, simulate, insert `realization_hash`, `package`, `interruption`, and `run_event` rows, set `frozen_seq`, and move `planned -> running`. A rejected start creates no rows.
    - _Requirements: 10.7, 10.11, 10.12, 10.13, 10.14, 10.15, 11.4, 11.13, 5.2, 28.2_
  - [x] 12.4 Implement pause, resume, and cancel
    - Pause stores the clock position. Resume works from a paused or recovered Run. Cancel commits the cancelled state, last committed progress, and the original Realization in one transaction and frees the Active_Run slot. A cancelled Run cannot resume. Disallowed transitions return `ILLEGAL_TRANSITION` and leave the state unchanged.
    - _Requirements: 11.2, 11.3, 11.5, 11.6, 11.7, 11.8, 11.9, 17.12_
  - [x] 12.5 Implement `RunClock` with progress commits and the playback snapshot builder
    - One asyncio task for the Active_Run. Commit `clock_ticks`, `event_cursor`, and `sample_id` as one sample once per wall-second while running and at every state transition (DDR-9). Publish only after the commit. Speeds 1, 2, 4, 8, 16 change only presentation rate. Implement `services/playback.py` to build the Playback_Snapshot (counters, queue, workers, line, last 400 revealed events, epoch, sample ID) and to serve events after a cursor, never beyond the committed cursor.
    - _Requirements: 10.8, 11.16, 11.17, 17.5, 17.9, 17.11, 27.1, 25.9_
  - [x] 12.6 Implement completion (T3), immediate finish, and idempotent completion
    - Compute the summary and staffing analysis from the stored timeline, insert `run_summary` and `staffing_analysis`, assign `completion_seq`, and set `running -> completed` in one transaction. Repeated completion returns the stored summary and writes nothing. Immediate finish commits `T_finish` and the final cursor, then completes, using the same stored timeline. Join actuals to the saved Plan and predictions.
    - _Requirements: 10.9, 10.10, 11.14, 11.20, 17.6, 17.13, 8.13_
  - [x] 12.7 Implement crash recovery on startup
    - For each Run in `running`: verify the realization hash, 5,000 package rows, and event count. If consistent, set `paused` at the last committed progress and increment `recovery_epoch`. Otherwise set `failed` with `failure_reason`. Resuming continues from the committed position with the same completed totals.
    - _Requirements: 11.10, 11.11, 11.12, 19.15_
  - [x] 12.8 Implement `StaffingService` and `ReplayService` with isolation
    - Recompute what-if schedules and replays from the stored Realization with a tripwire on random calls. Store results only in `whatif_result` (kind `what_if` or `replay`, linked to the Run), labeled "not part of production history". The original summary, Plan, and archived forecasts stay unchanged.
    - _Requirements: 5.4, 9.7, 9.12, 24.1, 24.2, 24.3, 24.5, 24.6_
  - [x] 12.9 Write tests for start preconditions and the second-tab stale rejection
    - A start on a Run in `running`, `paused`, or `completed` returns `ALREADY_STARTED` even when the fingerprint is also stale. A planned Run with a changed configuration, window length, or eligible ID list returns `STALE_FORECAST` and creates no Run or realization rows. Include a second-tab start from a separate connection and completion of a generated Comparable_Run that makes an older plan stale.
    - **Property 15: Stale forecast rejection at start**
    - **Validates: Requirements 10.12, 10.13, 10.14, 10.16, 11.13, 20.24**
  - [x] 12.10 Write property test for forecast commit preceding realization
    - **Property 16: Forecast commit precedes realization**
    - Include fault injection inside T1, T2, and T3 (a wrapper connection that raises after N statements) asserting all-or-nothing.
    - **Validates: Requirements 10.4, 10.5, 10.6, 10.7, 10.9, 10.10, 11.20, 20.13**
  - [x] 12.11 Write property test and fixture F16 for plan freeze and atomic rejection
    - **Property 29: Plan freeze and atomic rejection**
    - Include F16: an edit and a start released together by a barrier on two connections, over many repetitions, with only "edit then start" or "start then rejected edit" as outcomes. Assert byte-equal Plan, `plan_change`, and forecast tables after rejected edits, and no partial row after a fault inside the edit transaction.
    - **Validates: Requirements 10.3, 10.11, 28.1, 28.2, 28.3, 20.30**
  - [x] 12.12 Write property test for the Run state machine
    - **Property 13: Run state machine**
    - Use a Hypothesis `RuleBasedStateMachine` against a model of the transition table.
    - **Validates: Requirements 11.1, 11.2, 11.3, 11.4, 11.5, 11.9, 10.15, 20.20, 20.21**
  - [x] 12.13 Write property test for pause, cancel, and crash recovery
    - **Property 25: Pause, cancel, and crash recovery preserve outcome**
    - **Validates: Requirements 11.6, 11.7, 11.8, 11.10, 11.11, 11.12, 20.12, 20.22, 20.23**
  - [x] 12.14 Write property test for what-if and replay reusing the original realization
    - **Property 11: What-if and replay reuse the original realization**
    - **Validates: Requirements 5.4, 24.1, 20.11**
  - [x] 12.15 Write property test for replay and what-if isolation from history
    - **Property 12: Replay and what-if isolation from production history**
    - **Validates: Requirements 12.9, 24.2, 24.3, 24.4, 24.5, 20.26**
  - [x] 12.16 Write property test for comparable history selection
    - **Property 17: Comparable history selection**
    - **Validates: Requirements 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 11.15, 15.12**
  - [x] 12.17 Write property test for replay determinism
    - **Property 5: Replay determinism**
    - Drawing and simulating twice from one Root_Seed gives identical Realizations, event logs, and summaries. Replaying a persisted Run from its stored Realization alone reproduces the stored summary and event log with no random value drawn.
    - **Validates: Requirements 5.3, 24.1, 20.10**

- [x] 13. Forecaster (features, neural, baseline, bounds, categories, archive, evaluation)
  - [x] 13.1 Implement `forecast/features.py` and `forecast/scaler.py`
    - Build `HistorySummary` using `ticks_to_minutes_float` for `E`, `F`, `S`, and `C`. Build the outcome vector `[n, E, F, S, C]` and input vector `[n, E, F + S]`, `m - 1` examples from consecutive pairs, and the forecast input from the most recent run. Standardize inputs and targets with statistics from the current window only. Exclude the Root_Seed and any non-completed Run.
    - _Requirements: 13.3, 13.4, 13.5, 13.6, 13.7, 13.12, 5.5, 26.3_
  - [x] 13.2 Implement `forecast/neural.py`
    - `MLPRegressor(hidden_layer_sizes=(4,), activation="tanh", solver="lbfgs", alpha=1.0, max_iter=2000, early_stopping=False, random_state=MODEL_SEED)` (approved operating default PD-5). Capture warnings with `warnings.catch_warnings(record=True)` and store their text. Return `unavailable` with `insufficient_history` for fewer than five Comparable_Runs, or with the error text when fitting fails. Record `fallback_identity` only if a different predictor is ever used.
    - _Requirements: 13.1, 13.2, 13.8, 13.9, 13.10, 13.11_
  - [x] 13.3 Implement `forecast/baseline.py` and `forecast/categories.py`
    - Baseline is the arithmetic mean of each outcome over the window (available from one run). The category forecast distributes the adjusted defect count by the window's observed category shares and keeps fractional expectations.
    - _Requirements: 14.1, 14.14, 14.15, 14.16_
  - [x] 13.4 Implement `forecast/bounds.py` (`apply_bounds`)
    - One function for both methods: `n` in 100 to 200, `E` in `2n` to `5n`, `F` and `S` at least 0, `F + S <= 60` with proportional scaling (approved operating default PD-3), `predicted_line_finish = 400 + F + S` (approved operating default PD-2), then `C` within `[max(line_finish, E / r), line_finish + E]` using the `r` of the Plan's configuration. Record `{outcome, rule, before, after}` only when a value changes, and preserve raw values.
    - _Requirements: 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8, 14.9, 14.10, 14.11, 14.12, 14.13, 14.15_
  - [x] 13.5 Write fixture tests F15 and F12 and the HistorySummary conversion test
    - F15: `r = 1`, `E = 600`, raw `C = 400` gives adjusted 600 with the raw value and "below minimum_finish" reason, for both methods. `r = 3` leaves 400 with no adjustment record. Raw 1,200 with `r = 1` gives 1,000 ("above maximum_finish"). F12: errors +2 and -3, MAE 2.5, RMSE 2.5495. Conversion test: `E = 9.5`, `F = 5`, `S = 5`, `C = 405` minutes from tick values.
    - _Requirements: 14.9, 14.10, 14.12, 14.17, 15.5, 15.6, 20.14, 20.29_
  - [x] 13.6 Implement the Forecast_Archive writer and wire the Forecaster into `PlanService`
    - Store model parameters, scaling values, training-run IDs, library versions, forecast time, configuration fingerprint, Forecast_Fingerprint, raw and final predictions, adjustments, and warnings. Implement the real `ForecastProvider` and pass it to `PlanService.create_plan` and `refresh`. Retraining never alters archived rows.
    - _Requirements: 15.1, 15.2, 10.5, 10.6, 10.17, 13.10_
  - [x] 13.7 Implement `forecast/evaluate.py` and the `v_forecast_error` view
    - Add a migration `0002_forecast_error_view.sql` for `v_forecast_error`. Score a Target_Run only when it is completed and both methods are available and saved before execution (`commit_seq < started_seq`). Compute signed error (actual minus predicted), absolute error, MAE, RMSE, units, and `n_scored` on the same Target_Run IDs for both methods. Bounded predictions are primary (`basis=bounded`). Raw is secondary (`basis=raw`).
    - _Requirements: 15.3, 15.4, 15.5, 15.6, 15.7, 15.9, 15.11, 14.13_
  - [x] 13.8 Implement the walk-forward evaluation
    - Retrain at each step using only earlier runs, score the next run, write nothing to `forecast`, and expose it separately from the live evaluation.
    - _Requirements: 15.8, 13.3_
  - [x] 13.9 Write forecaster unit tests
    - Verify the Requirement 13.2 `MLPRegressor` parameters, a forced non-convergence case (`max_iter=1`, test only) whose warning is stored, scaler statistics from hand fixtures, bounded-primary versus raw-secondary evaluation tables, and the walk-forward example with no archive write.
    - _Requirements: 13.2, 13.3, 13.9, 15.6, 15.8, 20.14_
  - [x] 13.10 Write property test for training set and scaling using only the window
    - **Property 18: Training set and scaling use only the window**
    - **Validates: Requirements 13.3, 13.4, 13.5, 13.6, 13.7, 20.14**
  - [x] 13.11 Write property test for baseline equal to the window mean
    - **Property 19: Baseline equals the window mean**
    - **Validates: Requirements 14.1**
  - [x] 13.12 Write property test for equal bounds application and recording
    - **Property 20: Bounds are applied equally and recorded**
    - **Validates: Requirements 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8, 14.9, 14.10, 14.12, 14.13, 14.15, 14.17, 20.29**
  - [x] 13.13 Write property test for category forecast
    - **Property 21: Category forecast preserves total and shares**
    - **Validates: Requirements 14.12, 14.14**
  - [x] 13.14 Write property test for saved predictions being immutable
    - **Property 22: Saved predictions are immutable**
    - **Validates: Requirements 15.1, 15.2**
  - [x] 13.15 Write property test for evaluation arithmetic and shared targets
    - **Property 23: Evaluation arithmetic and shared targets**
    - The report must be valid whichever method has the lower error. No assertion may require the neural model to win.
    - **Validates: Requirements 15.3, 15.4, 15.5, 15.6, 15.7, 15.8, 15.9, 15.11, 20.27**

- [x] 14. Checkpoint - Persistence, services, and forecaster complete
  - Run `.venv\Scripts\python.exe -m pytest backend/tests -q`. If all pass, continue. If a failure cannot be fixed, stop and report.
  - _Requirements: 20.12, 20.13, 20.14, 20.20, 20.21, 20.22, 20.23, 20.24, 20.26, 20.27, 20.29, 20.30_

- [x] 15. Backend API (snapshot plus event cursor, SSE with Last-Event-ID)
  - [x] 15.1 Create the FastAPI app factory, error mapping, schemas, and the config, history, and plan endpoints
    - Create `api/main.py`, `errors.py`, `schemas.py` (all request models with `extra="forbid"` and no scenario field), router modules for each group, `GET /api/health`, `GET /api/config`, `GET /api/history?window=N` (with `used_count`), `POST /api/plans`, `POST /api/plans/{id}/changes`, `POST /api/plans/{id}/refresh`, `GET /api/plans/{id}` (derived `stale` and `frozen`). Error body `{code, message, details}` with the 409 codes of the design. Run recovery in the app lifespan.
    - _Requirements: 1.11, 10.1, 10.2, 10.3, 10.16, 12.2, 12.5, 28.3, 2.8, 11.10_
  - [x] 15.2 Implement the run lifecycle endpoints
    - `POST /api/runs/{id}/start`, `/pause`, `/resume`, `/cancel`, `/playback`, `/finish`, `GET /api/runs/active`, `GET /api/runs`, `GET /api/runs/{id}` with the 409 codes `ACTIVE_RUN_EXISTS`, `STALE_FORECAST`, `ALREADY_STARTED`, `ILLEGAL_TRANSITION`. The playback endpoint changes only presentation speed.
    - _Requirements: 10.12, 10.13, 10.14, 10.15, 11.4, 11.5, 11.13, 17.5, 17.6, 16.13_
  - [x] 15.3 Implement the snapshot and event-cursor endpoints
    - `GET /api/runs/{id}/snapshot` returns the authoritative Playback_Snapshot at the committed position. `GET /api/runs/{id}/events?after=` returns only events with `seq > after` and `seq <= event_cursor`. A cursor ahead of the server returns 409 `CURSOR_AHEAD` with the snapshot. Never return unrevealed values.
    - _Requirements: 11.16, 11.17, 27.1, 27.2, 17.8_
  - [x] 15.4 Implement the SSE stream with `Last-Event-ID`
    - `GET /api/runs/{id}/stream` sends `snapshot`, `reset`, `event`, and `sample` messages with `id: <epoch>:<event_cursor>`. Resume resends missing events when the epoch matches and the cursor is not ahead. Send `reset` on an epoch mismatch, a cursor ahead of the server, or a cursor older than the retained window. Publish only after the sample transaction commits.
    - _Requirements: 27.1, 27.2, 27.3, 27.4, 11.17_
  - [x] 15.5 Implement summary, staffing, replay, and evaluation endpoints
    - `GET /api/runs/{id}/summary` (409 `RUN_NOT_COMPLETED` before completion), `/staffing`, `POST /api/runs/{id}/replay`, `GET /api/evaluation?basis=bounded|raw`, `GET /api/evaluation/walk-forward` (separate path). Replay and what-if results are labeled "not part of production history".
    - _Requirements: 9.1, 9.10, 9.12, 15.7, 15.8, 15.9, 14.13, 24.2, 24.6, 20.18_
  - [x] 15.6 Write API tests for input restriction, import boundary, and error codes
    - A request carrying `scenario`, package volume, defect range, or duration range returns 422. An AST test fails if any module under `ghostshift.api` or `ghostshift.services` imports `ghostshift.engine.testkit`. Test each 409 code, `PLAN_FROZEN`, and `RUN_NOT_COMPLETED`.
    - _Requirements: 1.11, 9.15, 10.15, 28.3, 25.10_
  - [x] 15.7 Write property test for reveal-only-elapsed events
    - **Property 26: Reveal-only-elapsed events**
    - Concatenating responses of any reconnection pattern, with duplicates removed by `seq`, must equal the event log prefix up to the committed cursor. No summary values before completion.
    - **Validates: Requirements 11.16, 11.17, 17.11, 27.1, 27.4**
  - [x] 15.8 Write SSE tests for resume, reset, and publish-after-commit
    - Cover `Last-Event-ID` resume in the same epoch, `reset` on an epoch mismatch, `reset` when the client cursor is ahead of the server, and that no message is sent before its sample's transaction commits.
    - _Requirements: 27.1, 27.2, 27.3, 27.6, 20.15_

- [x] 16. Launcher `app.py`
  - [x] 16.1 Implement `app.py`
    - Plain `python app.py` is the normal launch. If the running interpreter is not the project `.venv\Scripts\python.exe`, re-execute `app.py` with that interpreter, passing the arguments through and returning its exit code. Guard against loops with an environment variable (for example `GHOSTSHIFT_REEXEC=1`). If `.venv` is missing, print an actionable setup message with the exact setup commands (`python -m venv .venv`, `.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock.txt`, `cd frontend`, `npm ci`, `npm run build`) and exit non-zero. Resolve the project root from `__file__` and the data directory `<project>/data`. Bind-test port 8765 on `127.0.0.1` (`GHOSTSHIFT_PORT` overrides). On conflict print the message naming the actual port and exit with code 2. If `frontend/dist/index.html` is missing, print the one-time setup message and exit with code 2 (launch never builds). Start uvicorn, poll `/api/health`, then call `webbrowser.open`.
    - _Requirements: 19.4, 19.5, 19.7, 19.8, 19.9, 19.12, 19.13, 19.14, 19.15_
  - [x] 16.2 Write launcher unit tests
    - Test the hand-off decision (re-exec when the interpreter is not the project `.venv` interpreter, no re-exec when it is, no re-exec when the loop-guard variable is set, arguments and exit code passed through), the missing-venv message (contains the exact setup commands, exit code non-zero), the port-conflict message (names the port), the missing-build message and exit code, the data path outside tracked source, and that the browser opens only after the health check passes (mocked). Real launch checks stay pending (task 20.4).
    - _Requirements: 19.5, 19.7, 19.8, 19.9, 19.12, 19.14_

- [x] 17. Checkpoint - Backend and launcher complete
  - Run `.venv\Scripts\python.exe -m pytest backend/tests -q`. If all pass, continue. If a failure cannot be fixed, stop and report.
  - _Requirements: 20.12, 20.15, 19.4_

- [x] 18. Frontend (views, buffered interpolation, reconciliation, accessibility)
  - [x] 18.1 Create the Vite app shell, routing, theme, self-hosted fonts, and `units.ts`
    - Create the React and TypeScript app with a router and route placeholders for the four views. Dark industrial theme with one concise header. Self-host Barlow and IBM Plex Mono through `@fontsource` (woff2, latin subset, no CDN), with the fallback stacks. Add `src/units.ts` mirroring the backend constants for presentation only, and a vitest that reads `units_golden.json`. Activate the frontend half of the lint test.
    - _Requirements: 16.1, 16.2, 16.3, 19.2, 25.5, 26.7_
  - [x] 18.2 Implement the API client and TanStack Query hooks with typed responses
    - Types for plans, forecasts, runs, snapshots, events, summaries, staffing, and evaluation. Handle the 409 codes. Compute no operational results.
    - _Requirements: 17.9, 10.12, 10.15, 28.3_
  - [x] 18.3 Implement `state/eventLog.ts`, `samples.ts`, `clock.ts`, and `countersFold.ts`
    - Keep revealed events keyed by `(epoch, seq)` with a duplicate filter, committed samples with arrival wall times, and a counter fold equal to the snapshot counters plus counting revealed events after the snapshot cursor at or before displayed time.
    - _Requirements: 17.8, 17.10, 27.4_
  - [x] 18.4 Implement `state/interpolation.ts` (buffered interpolation)
    - Display time one render delay (one sample interval) behind the newest committed sample: `d = min(next.clock_ticks, prev.clock_ticks + prev.speed * BASE_RATE * (w - D - w_prev))`, never above the latest committed clock, non-decreasing within an epoch, frozen at the pause position while paused. `BASE_RATE = minutes_to_ticks(1)` per wall-second was the original presentation constant; task 22.4 replaces it with `TICKS_PER_SECOND` (DDR-17).
    - _Requirements: 27.5, 17.10, 17.12, 27.1_
  - [x] 18.5 Write property test for buffered interpolation bounds
    - **Property 30: Buffered interpolation bounds**
    - Use fast-check with a fake wall clock and random sample jitter and speed changes.
    - **Validates: Requirements 27.1, 27.5, 17.12, 17.10**
  - [x] 18.6 Implement `state/reconcile.ts`
    - On page load, SSE reconnect, `reset`, `CURSOR_AHEAD`, or a sequence gap: fetch the snapshot, roll back (replace counters, queue, workers, line, scene, last sequence number, displayed time) when the epoch differs, `S.event_cursor < local.lastSeq`, or `S.clock_ticks < local.latestCommittedClock`, otherwise fetch `events?after=lastSeq`, append in order, ignore duplicates, and treat a fold mismatch as a roll back. Counters may decrease.
    - _Requirements: 27.2, 27.3, 27.4, 17.11_
  - [x] 18.7 Write property test for snapshot reconciliation and duplicate suppression
    - **Property 31: Snapshot reconciliation and duplicate suppression**
    - Include the recovery case: display up to clock `c1`, recover from `c0 < c1` with an incremented epoch, receive `reset`, replace counters, and reach the same final totals as an uninterrupted run. Cover duplicates, drops, and reconnects.
    - **Validates: Requirements 27.2, 27.3, 27.4, 27.6, 17.11, 20.15**
  - [x] 18.8 Implement `animation/deriveScene.ts`, the canvas renderer, `ConveyorCanvas`, and `GhostLayer`
    - `deriveScene` is a pure function from `(events, simTime)` to at most about 60 moving packages. The ghost effect starts at a `defect_detected` event, colored and shaped by Error_Category. Counters use all elapsed events, not drawn ones. Under `prefers-reduced-motion`, switch to step updates and keep all information and controls.
    - _Requirements: 17.1, 17.2, 17.7, 17.8, 17.10, 17.14, 18.3_
  - [x] 18.9 Implement the shared components: `ChartWithTable`, `MethodologyPanel`, and `StalenessBanner`
    - `ChartWithTable` renders a chart and a toggleable table of the same values (Recharts), with text equivalents for color-only status. `MethodologyPanel` states the distributions (count, selection, categories, durations, interruptions), the calculation methods, the forecast bounds with the minimum and maximum used, and that the maximum bound is conservative when `r > 1`. `StalenessBanner` disables Start and offers "Refresh forecast".
    - _Requirements: 16.10, 18.4, 2.8, 14.11, 14.16, 10.16, 26.7_
  - [x] 18.10 Implement `PlanningView`
    - Show the configuration, the eight-hour target, the History_Window selector (5 to 20), "Using m of N comparable runs" from `used_count`, the saved Plan, both forecasts with the unavailable state and small-sample and experimental notices, the stale banner, a Start control disabled while an Active_Run exists with its status, and forecast or entered target basis. Inputs are editable only while the Run is `planned`, read-only when `frozen`. A `PLAN_FROZEN` response shows a message and reloads the frozen Plan. Generated runs are labeled "simulation run (generated)". Plain wording, "affected packages".
    - _Requirements: 10.1, 10.2, 10.3, 10.16, 12.2, 12.5, 13.8, 13.11, 16.4, 16.9, 16.11, 16.12, 16.13, 28.1, 28.3_
  - [x] 18.11 Implement `LiveFloorView`, `Accumulator`, `StatusBar`, and `PlaybackControls`
    - Show moving packages, Inspection, diversion, corrections, and accepted output. The accumulator shows the eight category counts, total affected packages, corrective work discovered and completed, queue size, and interruption count. The status bar shows processed and accepted counts, Line state, simulated time, progress, and overtime status. Controls: pause, resume, playback speed, and immediate finish. Subscribe through SSE and reconcile on reconnect.
    - _Requirements: 17.1, 17.2, 17.3, 17.4, 17.5, 17.6, 17.12, 17.13, 18.4, 27.2_
  - [x] 18.12 Implement `ResultsView` and `StaffingCard`
    - Compare Plan, Baseline_Forecast, Neural_Forecast, and actual values for affected packages, labor, delays, and completion. Show category distribution and the overtime-versus-staffing comparison. Label labor "modeled assigned employee-hours" with units and definitions. Label positive variances ("+N additional minutes", "+N additional affected packages"). Show the Line-overrun and late-arrival constraints (identifying the package) and never present a staff count as sufficient then. Show `ceil(L / 288,000)` as a capacity reference, not the staffing result, label forecast-derived recommendations as estimates, and label the zero-correction utilization "no corrections scheduled". Label replays and what-ifs as not part of production history. Provide bounded-primary evaluation with a raw toggle labeled "before bounds".
    - _Requirements: 8.12, 9.1, 9.4, 9.5, 9.6, 9.10, 9.11, 9.12, 9.13, 16.5, 16.6, 16.8, 16.12, 15.7, 15.9, 24.6, 29.3_
  - [x] 18.13 Implement `HistoryView`
    - Support selecting Runs, recurring categories, trend comparison, and a plot of prediction error over successive saved forecasts. Show the neural and baseline MAE, RMSE, units, and `n_scored` on the same Target_Runs, which method is lower per outcome (including when the baseline wins), the statement about limited predictable information, and the experimental neural label. Show walk-forward results separately from live evaluation. State the category forecast method next to the category chart.
    - _Requirements: 16.7, 14.16, 15.7, 15.8, 15.9, 15.10, 13.11, 12.5_
  - [x] 18.14 Implement responsive layouts for 1366×768 and 390×844
    - CSS grid with one column below 720 px, tables scrolling inside their container, minimum supported width 1280 for the laptop layout, readable fonts, and key operational figures near the top (DDR-6).
    - _Requirements: 18.1, 18.2, 16.2, 25.6_
  - [x] 18.15 Write component tests
    - Start disabled while an Active_Run exists, stale banner, frozen Plan read-only, "modeled assigned employee-hours" labels, variance wording, chart tables, "affected packages" versus "failed" wording, the unavailable forecast state, the small-sample notice, "no corrections scheduled", and the history count line.
    - _Requirements: 16.8, 16.9, 16.10, 16.12, 16.13, 13.8, 13.11, 28.3, 29.3, 12.5_
  - [x] 18.16 Write property test for playback invariance and counter fold
    - **Property 27: Playback invariance and counter fold**
    - Use a scripted fake server and fake wall clock. Cover speed changes, pause and resume, reconnects, resizes, and immediate finish (displayed time equals `T_finish`, counters equal Backend totals). `deriveScene` never exceeds the moving-package maximum while counters count all packages.
    - **Validates: Requirements 17.3, 17.6, 17.7, 17.8, 17.10, 17.11, 17.12, 17.13, 20.15, 27.6**

- [x] 19. Generated production history script
  - [x] 19.1 Implement `scripts/generate_production_history.py`
    - Drive the same service path as the interface for each Run: create a plan with both forecasts (T1), start (T2), immediate finish and completion (T3), with `origin='generated'`. Labels are "simulation run (generated)". The script uses the project interpreter and the project data directory.
    - _Requirements: 11.21, 12.11, 22.7, 10.4, 10.7_
  - [x] 19.2 Write the generated-history test
    - A generated Run that followed the forecast-before-execution workflow enters the History_Window, the displayed Comparable_Run count equals the number actually used (including fewer than the selected N), and its forecasts are scored in the evaluation.
    - _Requirements: 20.33, 11.21, 12.5, 12.11_

- [x] 20. End-to-end checks
  - [x] 20.1 Configure Playwright and write the viewport tests
    - Projects at 1366×768, 1920×1080, 390×844, and 768×1024. For each view assert `document.documentElement.scrollWidth <= innerWidth`, visible Start, pause, and finish controls, and capture screenshots for Owner review.
    - _Requirements: 18.1, 18.2, 25.6_
  - [x] 20.2 Write the offline font test and the `dist` check
    - Block every non-localhost request, load each view, and assert `document.fonts.check('16px Barlow')` and `document.fonts.check('16px "IBM Plex Mono"')`. A build check greps `dist` for `https://fonts.` and fails if found.
    - _Requirements: 16.3, 25.5_
  - [x] 20.3 Write playback end-to-end tests
    - Immediate finish totals equal Backend totals, reload during a run reconciles to the same totals, reduced-motion preference keeps all information and controls, and differing speeds, pause and resume, and reconnection produce identical completed totals.
    - _Requirements: 17.11, 17.13, 17.14, 18.3, 20.15, 27.6_
  - [x] 20.4 Write `scripts/verify_fresh_setup.ps1` for the documented Windows setup
    - Script the one-time setup (`python -m venv .venv`, install from the lock, `npm ci`, `npm run build`), then launch with `python app.py`, wait for the health check and the browser open, restart, and confirm history persists. The script exists now. Executing it on a clean user profile is a pending platform check.
    - _Requirements: 20.16, 19.5, 19.6, 19.9, 19.15_

- [x] 21. Checkpoint - Milestone 1 implementation complete
  - Run all backend and frontend test commands. If all pass, continue. If a failure cannot be fixed, stop and report.
  - _Requirements: 21.4_

- [ ] 22. Milestone 1 completion
  - [x] 22.1 Write `docs/milestone-1.md`
    - State the exact launch command, completed functionality (engine, live interface, persistence, Staffing_Analysis, forecasting, baseline comparison, charts, setup instructions, initial executable checks), verification results to date, steering and hooks created, and concrete outstanding issues. List the approved operating defaults PD-1 to PD-6 in use.
    - _Requirements: 21.4, 21.7, 21.10, 1.10_
  - [x] 22.2 Backend speed set and sample cadence (Clarification 21, DDR-17 items 1, 2, 4; DDR-9)
    - Extend `SPEEDS` in `services/clock.py` and the `PlaybackRequest` literal to 1, 2, 4, 8, 16, 60, 120, 250, 500. Set `SAMPLE_INTERVAL_SECONDS = 0.25`. Do not change the engine, realization, or summaries.
    - _Requirements: 30.1, 30.2, 30.18, 25.9_
  - [x] 22.3 Write property test for speed invariance of the published event sequence
    - **Property 33: Speed invariance of the published event sequence**
    - **Validates: Requirements 30.1, 30.2, 30.8, 30.9, 17.11, 20.15**
  - [x] 22.4 Frontend rate, speeds, toolbar, and Demo preset (DDR-17 items 1 to 4)
    - `BASE_RATE = TICKS_PER_SECOND`, render delay 0.25 s, `PlaybackSpeed` type, playback toolbar with Pause or Resume, Finish now, speed select, and "Demo (500x)"; Planning start requests speed 500. Update the interpolation tests (Property 30).
    - _Requirements: 30.1, 30.3, 30.4, 30.5, 30.6, 27.5_
  - [x] 22.5 Warehouse scene and Live Floor dashboard (DDR-17 items 5 to 7)
    - Speed-aware presentation windows and stride in `deriveScene`, warehouse canvas renderer, ghost layer, legend, status cards, category panel, progress bar. All values from the counter fold, snapshot, and events.
    - _Requirements: 30.10, 30.11, 30.12, 30.13, 30.17, 17.1, 17.2, 17.3, 17.4, 17.7, 17.8, 17.14, 18.3, 18.4_
  - [x] 22.6 Shared styling and labels for Planning, Results, and History (DDR-17 items 7, 8)
    - _Requirements: 30.14, 30.15, 30.16, 30.17_
  - [x] 22.7 End-to-end checks and screenshots
    - Toolbar visible without scrolling at the four DDR-6 viewports, a Demo-speed run with totals equal to `/summary` and replay matching, playback-path invariance at 500, the empty-history first-run test, and screenshots of Planning and an active Live Floor.
    - _Requirements: 30.5, 30.9, 18.1, 18.2, 20.15_
  - [ ] 22.8 Measure playback performance and update `docs/milestone-1.md`
    - _Requirements: 30.7, 30.19, 21.4_
  - [x] 22.9 Checkpoint: backend suite, tsc, vitest, build, Playwright main and first-run configurations
    - _Requirements: 20.15, 21.4_
  - [ ] 22.10 Workspace archive, fresh start, and restore (Clarification 22, DDR-18)
    - "services/workspace.py" with backup, verification, fresh initialization, restore, and rollback; "/api/workspace" routes; backend tests on temporary databases including forced failures and blocked switching.
    - _Requirements: 31.5, 31.6, 31.7, 31.8, 31.10_
  - [x] 22.11 Introduction, help dialog, logo, and Planning presentation
    - _Requirements: 31.1, 31.2, 31.3, 31.4, 31.9, 31.12_
  - [x] 22.12 Chart order and category separation; checks and screenshots for Clarification 22
    - _Requirements: 31.11, 18.1, 18.2_
  - [x] 22.13 Combined Warehouse page and How-to-use guide (Requirement 32, Clarification 23, DDR-19)
    - WarehouseView composed from the existing planning and Live Floor pieces, with derived states Idle, Planning, Ready, Running/Paused and Completed; routes /warehouse and /guide; /planning and /live redirect; nav Warehouse | Results | History | How to use; "Plan next shift" and "Start shift" with a speed select.
    - The Completed state is kept across a Guide round trip: it comes from the run that the planner context remembers, not from page-local state.
    - A workspace switch clears the query cache AND the planner context (drafts, remembered run, selected speed).
    - GuideView with its seven sections. WorkspaceControls moves out of the modal; the modal and the Planning intro are removed.
    - Updated component and Playwright tests.
    - Screenshots: idle, planning panel, running, guide.
    - _Requirements: 32.1–32.23, 31.5–31.9_

- [ ] 23. Checkpoint - Milestone 1 Owner review
  - Stop and wait for Owner review of Milestone 1 using the user_input tool. Apply Owner feedback before starting Milestone 2. This checkpoint blocks all Milestone 2 tasks (24.x).
  - _Requirements: 21.7, 21.8_

- [ ] 24. Milestone 2: verification
  - [ ] 24.1 Run the full verification plan and capture results
    - Run, with the project interpreter, `.venv\Scripts\python.exe -m pytest backend/tests -q` (hand-calculated fixtures first, then property and seeded tests), the lint tests, `npm --prefix frontend run test -- --run`, the Playwright suite, `scripts/validate_hooks.py`, and `scripts/verify_locks.py`. Capture exact commands, exit codes, per-suite test counts, and every failure.
    - _Requirements: 20.1, 20.17, 20.18, 21.5_
  - [ ] 24.2 Investigate and correct observed failures, then rerun affected checks
    - For each failure, record the cause, the correction, and the rerun result. Do not weaken fixtures or properties to pass. Raise any demonstrated conflict with the directive to the Owner with a proposed correction and its effect before changing approved scope.
    - _Requirements: 21.5, 21.9, 20.18_
  - [ ] 24.3 Write `docs/verification-report.md`
    - State exact commands, test counts, failures found, corrections made, reruns, and remaining limitations. Mark every check that has not been executed as "pending verification" (fresh Windows setup, browser open, hooks firing, port conflict, missing build, lock reproduction, offline fonts, viewports, as applicable).
    - _Requirements: 20.18, 20.19, 21.5_
  - [ ] 24.4 Execute the platform checks that can be run and record the rest as pending
    - Run the hook, lock, port-conflict (listener on 8765), missing-build (rename `frontend\dist`), and interpreter checks of the design's platform table where possible, and update the report. Record the observed working directory and payload behavior of Kiro command hooks, and apply the `cd /d` prefix to the hooks if needed.
    - _Requirements: 20.16, 20.19, 19.8, 19.9, 21.3, 25.4_
  - [ ] 24.5 Write `docs/milestone-2.md`
    - Give the exact launch command, completed functionality, verification results, and concrete outstanding issues.
    - _Requirements: 21.5, 21.7, 21.10_

- [ ] 25. Checkpoint - Milestone 2 Owner review
  - Stop and wait for Owner review of Milestone 2 using the user_input tool. Apply Owner feedback before starting Milestone 3. This checkpoint blocks all Milestone 3 tasks (26.x).
  - _Requirements: 21.7, 21.8_

- [ ] 26. Milestone 3: refinement and submission preparation
  - [ ] 26.1 Improve visual clarity, conveyor effects, navigation, and loading behavior
    - Refine the haunted conveyor effects, header, navigation between the four views, and loading and empty states. Keep reduced-motion behavior and chart tables. Do not change calculations.
    - _Requirements: 21.6, 16.2, 17.1, 17.14, 18.3_
  - [ ] 26.2 Improve responsiveness and report comprehension
    - Refine narrow-screen layout and the results view wording, labels, and ordering so variances, constraints, and forecast-versus-actual comparisons read clearly.
    - _Requirements: 21.6, 18.1, 18.2, 16.8, 16.11_
  - [ ] 26.3 Rerun the verified calculation tests to confirm they are preserved
    - Run the engine, persistence, forecaster, and frontend suites and the viewport and offline-font checks after the refinements. Update the verification report with the new counts.
    - _Requirements: 21.6, 20.18_
  - [ ] 26.4 Run the license check and record the result
    - Run `pip-licenses --format=markdown --with-urls` with the project interpreter, `npx license-checker --production --summary` in `frontend`, and review font and image asset licenses (Barlow and IBM Plex Mono: OFL-1.1). Write `docs/license-check.md` and `THIRD_PARTY_LICENSES.md`. Confirm that MIT is compatible, add the `LICENSE` file at the repository root as MIT (recommended, pending Owner approval), and flag any copyleft or unknown license for Owner review.
    - _Requirements: 22.1, 22.3, 25.7, 16.3_
  - [ ] 26.5 Write the README with exact Windows setup commands
    - Include the one-time setup (`python -m venv .venv`, `.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock.txt`, `cd frontend`, `npm ci`, `npm run build`), the launch command `python app.py` (port 8765), test commands, the supported runtimes and recorded versions, the replay environment, the statement that generated runs are produced by this simulator, and the approved operating defaults PD-1 to PD-6.
    - _Requirements: 19.6, 19.3, 19.7, 22.1, 22.7, 5.6, 1.10_
  - [ ] 26.6 Prepare the end-to-end demonstration data and submission documents
    - Use `scripts/generate_production_history.py` to produce archived forecasts and history for the demonstration. Write `docs/demo-script.md` (under three minutes showing the saved forecast, a live failure and interruption, variances, Staffing_Analysis, history, and both models' actual errors) and `docs/submission.md` (project description, category selection, Kiro usage limited to specs, steering, hooks, commits, and test results actually used, and the five judging criteria). Verify `.kiro` is tracked. Note that the Owner must recheck the submission form, the official rules, and the December 4, 2026, 2 p.m. Pacific deadline.
    - _Requirements: 21.6, 21.10, 22.2, 22.4, 22.5, 22.6, 22.7, 22.8, 22.9, 22.10_
  - [ ] 26.7 Write `docs/milestone-3.md`
    - Give the exact launch command, completed functionality, verification results, license result, and concrete outstanding issues.
    - _Requirements: 21.6, 21.7_

- [ ] 27. Final checkpoint - Milestone 3 Owner review
  - Stop and wait for Owner review and approval of the submission package using the user_input tool. This is the final task.
  - _Requirements: 21.7, 21.8, 22.8_

## Notes

- All planned correctness tests are required. Only task 1.4 (compatibility-report self-test) is marked `*` and may be skipped.
- Gates: task 2 blocks every task after it. Task 23 blocks all Milestone 2 tasks (24.x). Task 25 blocks all Milestone 3 tasks (26.x). Task 27 is final. The Task Dependency Graph encodes these gates by wave order.
- Hand-calculated fixtures F1 to F16 are written before the broad property tests of the same component. F7 durations are chosen by hand during task 7.5 and recorded with the derivation.
- Tasks that depend on PD-1 to PD-6 use approved operating defaults. PD-1 and PD-2 change only `ScenarioSpec` constants and labeled formulas.
- Platform checks that are not executed stay "pending verification" in the report (Requirement 20.19).
- This workflow only creates the plan. Start implementing by opening this file and choosing "Start task" next to a task.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["1.3"] },
    { "id": 3, "tasks": ["1.4", "3.1"] },
    { "id": 4, "tasks": ["3.2"] },
    { "id": 5, "tasks": ["3.3", "4.1", "4.2", "5.1"] },
    { "id": 6, "tasks": ["4.3", "5.2", "5.3", "5.4", "6.1"] },
    { "id": 7, "tasks": ["6.2", "6.3"] },
    { "id": 8, "tasks": ["6.4", "6.5", "6.6", "6.7", "7.1"] },
    { "id": 9, "tasks": ["7.2", "8.1"] },
    { "id": 10, "tasks": ["7.3", "7.4", "7.5", "7.6", "7.7", "7.8", "7.9", "8.2", "8.3", "8.4", "9.1"] },
    { "id": 11, "tasks": ["9.2", "9.3"] },
    { "id": 12, "tasks": ["11.1"] },
    { "id": 13, "tasks": ["11.2", "11.3"] },
    { "id": 14, "tasks": ["11.4", "11.5"] },
    { "id": 15, "tasks": ["11.6", "11.7", "12.1", "13.1"] },
    { "id": 16, "tasks": ["12.2", "12.3", "13.2", "13.3", "13.4"] },
    { "id": 17, "tasks": ["12.4", "12.5", "13.5", "13.6", "13.7"] },
    { "id": 18, "tasks": ["12.6", "12.7", "13.8", "13.9", "13.10", "13.11", "13.12", "13.13"] },
    { "id": 19, "tasks": ["12.8", "12.9", "12.10", "12.11", "13.14", "13.15"] },
    { "id": 20, "tasks": ["12.12", "12.13", "12.14", "12.15", "12.16", "12.17", "15.1"] },
    { "id": 21, "tasks": ["15.2", "15.3", "15.5", "16.1"] },
    { "id": 22, "tasks": ["15.4", "15.6", "16.2"] },
    { "id": 23, "tasks": ["15.7", "15.8", "18.1"] },
    { "id": 24, "tasks": ["18.2", "18.3", "18.4"] },
    { "id": 25, "tasks": ["18.5", "18.6", "18.8", "18.9"] },
    { "id": 26, "tasks": ["18.7", "18.10", "18.11", "18.12", "18.13"] },
    { "id": 27, "tasks": ["18.14", "18.15", "18.16", "19.1"] },
    { "id": 28, "tasks": ["19.2", "20.1", "20.4"] },
    { "id": 29, "tasks": ["20.2", "20.3"] },
    { "id": 30, "tasks": ["22.1"] },
    { "id": 31, "tasks": ["22.2", "22.4"] },
    { "id": 32, "tasks": ["22.3", "22.5", "22.6"] },
    { "id": 33, "tasks": ["22.7"] },
    { "id": 34, "tasks": ["22.8"] },
    { "id": 35, "tasks": ["22.9"] },
    { "id": 36, "tasks": ["22.10", "22.11"] },
    { "id": 37, "tasks": ["22.12", "22.13"] },
    { "id": 38, "tasks": ["23"] },
    { "id": 39, "tasks": ["24.1"] },
    { "id": 40, "tasks": ["24.2", "24.4"] },
    { "id": 41, "tasks": ["24.3"] },
    { "id": 42, "tasks": ["24.5"] },
    { "id": 43, "tasks": ["25"] },
    { "id": 44, "tasks": ["26.1", "26.4"] },
    { "id": 45, "tasks": ["26.2", "26.5"] },
    { "id": 46, "tasks": ["26.3"] },
    { "id": 47, "tasks": ["26.6"] },
    { "id": 48, "tasks": ["26.7"] },
    { "id": 49, "tasks": ["27"] }
  ]
}
```

# Design Document

## Overview

GhostShift is a local, single-user web application. A Python FastAPI backend hosts a deterministic discrete-event simulation of a 5,000-package packaging run, a forecaster (scikit-learn `MLPRegressor` plus a rolling-mean baseline), and a SQLite persistence layer. A React and TypeScript frontend, served by the same process, shows the plan, a haunted conveyor animation, results, and history.

This document is a design for **owner review before implementation**. It follows `requirements.md` (29 requirements, Clarifications 1 to 20) and `kiro_packaging_line_directive.md`.

**Revision note.** This revision applies Clarifications 13 to 20: tick-based units and named conversion helpers (Requirement 26), the correction-aware finish bound (Requirement 14.9 to 14.12, 14.17), buffered playback with snapshot reconciliation (Requirement 27), plan freeze (Requirement 28), zero-defect handling (Requirement 29), an early runtime compatibility check (Requirement 19.10 to 19.12), the routine choices of Clarification 19, and editorial consistency of the Design Decision Records (DDR).

### Status of choices

- Choices that depend on PD-1 through PD-6 are marked **[PROPOSED WORKING ASSUMPTION PD-n]**. They stay proposed until the Owner approves them (Clarification 1).
- Requirement 25 and Clarification 11 require each deferred technical topic to carry a concrete choice and a verification method. These are recorded in the section "Design Decision Records" (DDR-1 to DDR-19).
- Any fact I could not confirm during design is marked **pending verification during environment setup**, with the exact command that will verify it. No version number below is a claim of availability unless it says it was observed.

### Research summary

Research was limited to what shapes the design.

| Topic | Finding | Effect on design |
| --- | --- | --- |
| Kiro hooks | Current Kiro (IDE 1.0 and later) stores hooks as structured JSON in `.kiro/hooks/` (workspace) with `"version": "v1"` and a `hooks` array of `{name, trigger, matcher, action}`. Triggers are PascalCase (for example `PostFileSave`). The older `when/then` format is not used. Sources: [Kiro hooks documentation](https://kiro.dev/docs/hooks/), [empirical hook payload reference](https://awslabs.github.io/aidlc-workflows/reference/kiro-ide-hook-payload/). | DDR-4 uses the v1 schema. The working directory and stdin payload of command hooks are pending verification. |
| Local toolchain (observed on the Owner's machine) | `python --version` printed 3.14.6, `node --version` printed v25.6.0, `npm --version` printed 11.8.0, `git --version` printed 2.55.0. | Clarification 18: the installed Python 3.14.x and Node 25.x are the starting choice. Node 25 is an odd-numbered (non-LTS) line, and wheel availability for NumPy and scikit-learn on Python 3.14 is unconfirmed. DDR-1 therefore makes an isolated compatibility check the first setup task. Another runtime is proposed only if that check records a concrete failure. |
| Package versions | `pip index versions` and `npm view` returned no output in the design session (no network or tool limit). | All package versions are pending verification (DDR-1, DDR-2). |
| NumPy random streams | NumPy's policy does not guarantee that `Generator` streams are identical across NumPy versions. `SeedSequence.spawn` yields independent child streams. | Replay-from-seed is guaranteed only in the environment recorded by the compatibility check and lock file. The full Event_Realization is also persisted, so replay-from-realization is independent of the NumPy version (DDR-3). |
| SQLite durability | In WAL mode with `synchronous=NORMAL`, a committed transaction survives an application crash but the last commits can be lost after an operating-system crash or power loss. | The recovery point after such an event can be earlier than a position the browser already displayed. The Frontend must roll back to the authoritative snapshot (DDR-13). |
| `MLPRegressor` | Supports multi-output regression, `solver="lbfgs"`, and emits `ConvergenceWarning` when `max_iter` is reached. | The five outcomes are fitted by one multi-output model. Warnings are captured and stored (Requirement 13.9). |
| SQLite | WAL mode gives readers a consistent snapshot. Partial unique indexes can enforce "at most one" row matching a predicate. `BEGIN IMMEDIATE` serializes writers. | One Active_Run is enforced by a partial unique index. Start and stale-check run inside one `BEGIN IMMEDIATE` transaction. |

### Key design decisions

1. **Integer time.** All simulated time is an integer number of *ticks*, with 10 ticks per second. No floating point is used in the engine. Every conversion to seconds, minutes, or employee-hours goes through the named helpers in `ghostshift.engine.units` (Decision D1, DDR-8).
2. **Pure engine.** The Simulation_Engine is a pure function from `(ScenarioSpec, Realization)` to a complete, immutable timeline. Playback only reveals a prefix of that timeline (Decision D2).
3. **Realization stored in full.** The Event_Realization is persisted at Run start, so pause, recovery, replay, and what-if never draw random numbers (Decision D3).
4. **Database enforces invariants.** One Active_Run, exactly-one completion record, and archive immutability are enforced by constraints and triggers, not only by application code (Decision D4).
5. **Forecasts before realization.** A Plan, both forecasts, and a `planned` Run commit in one transaction. The Realization is generated only in the later start transaction (Decision D5).
6. **Plan freeze.** Target edits are accepted only while the Run is `planned`. The start transaction freezes targets, basis, forecasts, and audit history, and the database rejects later edits (Decision D6, DDR-14).
7. **Committed-position playback.** Events reach the browser only through a committed clock position and event cursor. The browser displays time slightly behind the latest committed sample and reconciles against an authoritative snapshot after any reconnect or recovery (Decision D7, DDR-13).

## Architecture

### System context

```mermaid
flowchart LR
    subgraph Browser
        FE[Frontend<br/>React + TypeScript]
    end
    subgraph Process["python app.py (single process, single uvicorn worker)"]
        API[Backend API<br/>FastAPI routers]
        RC[RunClock<br/>asyncio task]
        SVC[Application services<br/>PlanService, RunService,<br/>StaffingService, EvaluationService]
        ENG[Simulation_Engine<br/>pure functions]
        FC[Forecaster<br/>scikit-learn + NumPy]
        PL[Persistence_Layer<br/>SQLite repositories]
    end
    DB[(ghostshift.sqlite3<br/>data directory)]
    FE <-->|HTTP JSON + SSE| API
    API --> SVC
    RC --> SVC
    SVC --> ENG
    SVC --> FC
    SVC --> PL
    PL --> DB
```

### Component boundaries

| Component | Owns | Must not |
| --- | --- | --- |
| Simulation_Engine (`ghostshift.engine`) | Realization drawing, discrete-event scheduling, snapshots, metrics, staffing analysis, and the single unit-conversion module `ghostshift.engine.units` | Touch SQLite, the network, wall-clock time, or global random state |
| Forecaster (`ghostshift.forecast`) | Training-set construction, scaling, MLP fit, baseline, bounds, category shares, evaluation arithmetic | Read the Root_Seed, read any Run that is not completed, or write to the database |
| Persistence_Layer (`ghostshift.persistence`) | Schema, migrations, repositories, transactions, immutability triggers, comparable-history queries | Contain simulation or forecasting formulas |
| Application services (`ghostshift.services`) | Orchestration and transaction boundaries: plan creation, start, pause, resume, cancel, completion, recovery, staffing, replay | Expose scenario overrides to the API |
| Backend API (`ghostshift.api`) | HTTP schemas, error mapping, SSE, static file hosting | Import `ghostshift.engine.testkit` (checked by test) |
| RunClock (`ghostshift.services.clock`) | Advances the simulated clock for the single Active_Run, commits progress | Change outcomes. It only moves a cursor over a stored timeline |
| Frontend (`frontend/src`) | Rendering, playback controls, buffered interpolation of displayed time, reconciliation with the Backend snapshot, animation from revealed events, presentation formatting of tick values (`units.ts`) | Compute operational results other than counting revealed events |

### Source layout

```text
app.py                         # Launcher (Requirement 19)
backend/ghostshift/
  engine/      units.py config.py realization.py simulate.py snapshot.py metrics.py staffing.py testkit.py
  forecast/    features.py scaler.py neural.py baseline.py bounds.py categories.py evaluate.py
  persistence/ schema/0001_initial.sql  migrate.py repositories/*.py
  services/    plans.py runs.py clock.py recovery.py staffing.py replay.py evaluation.py playback.py
  api/         main.py routers/*.py schemas.py errors.py
backend/tests/ engine/ forecast/ persistence/ services/ api/ lint/ fixtures/
frontend/src/  views/ components/ state/ api/ animation/ styles/ units.ts
frontend/tests/ e2e/
scripts/       check_compat.py verify_locks.py validate_hooks.py generate_production_history.py
docs/          compatibility-report.md VERSIONS.md
.venv/         project interpreter (ignored by git)
.kiro/         specs/ steering/ hooks/
LICENSE  THIRD_PARTY_LICENSES.md
```

### Concurrency model

- One uvicorn worker, one process. All simulation state lives in the database, so a restart loses nothing except uncommitted clock progress.
- SQLite runs in WAL mode with `PRAGMA foreign_keys=ON`, `PRAGMA synchronous=NORMAL`, and `busy_timeout=5000` on every connection. Every write transaction starts with `BEGIN IMMEDIATE`, which serializes writers across browser tabs. With `synchronous=NORMAL`, an application crash loses nothing that was committed, but an operating-system crash or power loss can lose the last commits. The design therefore never assumes that a recovery point is at or after the position a browser displayed (DDR-13).
- At most one `RunClock` task exists, for the Active_Run. It is created on start or resume and cancelled on pause, cancel, or completion.

### Run state machine

```mermaid
stateDiagram-v2
    [*] --> planned: plan committed
    planned --> running: start (atomic stale check)
    planned --> cancelled: cancel or superseded by forecast refresh
    running --> paused: pause, or crash recovery
    running --> completed: clock reaches T_finish, or immediate finish
    running --> cancelled: cancel
    running --> failed: technical error
    paused --> running: resume
    paused --> cancelled: cancel
    paused --> failed: technical error
    completed --> [*]
    cancelled --> [*]
    failed --> [*]
```

`running` and `paused` form the Active_Run slot. `planned` does not occupy the slot. Plan target edits are legal only in `planned` (DDR-14).

### Planning, start, and playback sequence

```mermaid
sequenceDiagram
    participant U as Planner (Frontend)
    participant A as Backend API
    participant F as Forecaster
    participant P as Persistence
    participant E as Engine
    U->>A: POST /api/plans {window_length, basis}
    A->>P: read snapshot of eligible history (read transaction)
    A->>F: train neural, compute baseline, bounds
    A->>P: T1 BEGIN IMMEDIATE: insert plan, forecasts, forecast values, run(state=planned) COMMIT
    A-->>U: plan + fingerprint
    U->>A: POST /api/plans/{id}/changes (allowed only while planned)
    U->>A: POST /api/runs/{id}/start
    A->>P: T2 BEGIN IMMEDIATE
    A->>P: check state is planned, no Active_Run, then recompute and compare Forecast_Fingerprint
    A->>E: draw Realization from fresh Root_Seed, simulate full timeline
    A->>P: insert realization, packages, events; freeze plan; planned -> running; COMMIT
    loop RunClock
        A->>P: commit clock position and event cursor as one sample (interval DDR-9)
        A-->>U: after the commit: events up to the cursor, then the sample (SSE, DDR-13)
        U->>U: display time slightly behind the latest sample, interpolated (DDR-13)
    end
    A->>P: T3 BEGIN IMMEDIATE: summary, staffing analysis, running -> completed COMMIT
```

## Components and Interfaces

### Simulation_Engine

#### Time representation (Requirement 23.11, DDR-8)

- `TICKS_PER_SECOND = 10`. Every time, duration, and work amount is a Python `int` count of ticks.
- The nominal package interval is 24,000 s / 5,000 = 4.8 s = **48 ticks**. The Ideal_Line_Duration is `package_count * interval = 240,000 ticks = 24,000 s = 400 min` **[PROPOSED WORKING ASSUMPTION PD-2]**.
- A slowdown at speed factor 1/2 delivers one *work tick* per two wall ticks. Slowdown durations are whole seconds, so they are multiples of 10 ticks, so the work delivered, `D / 2`, is an integer. `ScenarioSpec` validation rejects any speed factor `n/d` for which `duration_ticks * n % d != 0` for a sampled duration. The default factor 1/2 always passes.
- Correction durations of 120 to 300 s become 1,200 to 3,000 ticks. Shift length is 288,000 ticks (28,800 s, 480 min, 8 h).
- Ratios (availability, efficiency, utilization) are computed as `fractions.Fraction` and converted to a decimal only for display and for the stored `REAL` copy. The exact numerator and denominator are kept in the summary JSON.
- Conversion to seconds, minutes, and employee-hours happens only through the helpers of `ghostshift.engine.units` (and their presentation twins in `frontend/src/units.ts`), as required by Requirements 7.8 and 26.

#### Units module `ghostshift.engine.units` (Requirement 26, DDR-8)

| Name | Definition | Meaning |
| --- | --- | --- |
| `TICKS_PER_SECOND` | `10` | Engine resolution |
| `TICKS_PER_MINUTE` | `600` | Derived: `60 * TICKS_PER_SECOND` |
| `TICKS_PER_HOUR` | `36_000` | Derived: `3600 * TICKS_PER_SECOND`. One employee-hour is one employee assigned for 36,000 ticks |
| `SHIFT_TICKS` | `288_000` | Eight hours (28,800 s, 480 min) |
| `SHIFT_SECONDS` | `28_800` | Eight hours in seconds, for display only |
| `IDEAL_LINE_TICKS` | `240_000` | 400 min **[PROPOSED WORKING ASSUMPTION PD-2]** |
| `ticks_to_seconds(t)` | `Fraction(t, 10)` | Exact seconds |
| `ticks_to_minutes(t)` | `Fraction(t, 600)` | Exact minutes. Used for every forecast quantity |
| `ticks_to_employee_hours(t)` | `Fraction(t, 36_000)` | Exact employee-hours. Used for every labor quantity |
| `seconds_to_ticks(s)` | `s * 10`, requires an integer result | Sampled durations, which are whole seconds |
| `minutes_to_ticks(m)` | `m * 600`, requires an integer result | Test fixtures and the playback base rate |
| `ticks_to_minutes_float(t)` | `float(ticks_to_minutes(t))` | The only float boundary. Used when the Forecaster builds `HistorySummary` |

No module other than `units.py` contains the literals 3600, 36000, 36_000, 28800, 28_800, 288000, 288_000, 240000, or 240_000, and no module other than `units.py` multiplies or divides by the literal 60, 600, or 10 to convert units. A lint-style test enforces this (DDR-8, Property 28). Where other modules need a threshold (for example the shift end), they import `SHIFT_TICKS` or `IDEAL_LINE_TICKS`.

Worked conversions, used as examples everywhere in this document: 600 ticks = 1 minute; 36,000 ticks = 1 employee-hour; 288,000 ticks = 8 hours = 480 minutes = 28,800 s; a 400-minute line run is 240,000 ticks; two Line_Operators assigned for 240,000 ticks are `2 * 240,000 / 36,000 = 13.333333` modeled assigned employee-hours (Requirement 26.6).

#### Scenario and Realization types

```python
@dataclass(frozen=True)
class ScenarioSpec:                 # standard scenario = NORMAL_SCENARIO
    package_count: int = 5000
    line_interval_ticks: int = 48   # PD-2 (IDEAL_LINE_TICKS // package_count)
    line_operators: int = 2         # PD-1
    correction_workers: int = 1     # PD-1
    shift_ticks: int = units.SHIFT_TICKS
    slowdown_speed: Fraction = Fraction(1, 2)

@dataclass(frozen=True)
class InterruptionSpec:
    event_id: int                   # 1..k in ascending checkpoint order
    checkpoint_package: int         # 1000, 2000, 3000, 4000
    kind: Literal["conveyor_jam","scanner_outage","equipment_stoppage","production_slowdown"]
    duration_ticks: int             # seconds_to_ticks(sampled whole seconds)

@dataclass(frozen=True)
class DefectSpec:
    package_id: int
    category: int                   # 1..8
    duration_ticks: int             # 1200..3000 in production

@dataclass(frozen=True)
class Realization:                  # the Event_Realization
    defects: tuple[DefectSpec, ...] # sorted by package_id
    interruptions: tuple[InterruptionSpec, ...]
```

#### Random stream derivation (Requirement 5.1, 5.2, DDR-3)

```python
root = np.random.SeedSequence(root_seed)             # root_seed: 128-bit int from secrets
s_defect, s_cat, s_dur, s_equip = root.spawn(4)
rng_defect = np.random.Generator(np.random.PCG64(s_defect))   # same for the others
```

Draw order, fixed so that stream consumption never depends on outcomes:

1. `rng_defect`: `n = integers(100, 201)`, then `ids = sorted(choice(5000, size=n, replace=False) + 1)`.
2. `rng_cat`: `integers(1, 9, size=n)`, assigned to `ids` in ascending order.
3. `rng_dur`: `integers(120, 301, size=n)` seconds, assigned in ascending order, then converted with `seconds_to_ticks`.
4. `rng_equip`: for each checkpoint 1 to 4, exactly three draws: `occurs = integers(0, 2)`, `kind_index = integers(0, 4)`, `duration = integers(lo[kind], hi[kind] + 1)`. All three are drawn even when `occurs == 0`. Event IDs are then assigned 1..k to triggered checkpoints in ascending checkpoint order (Requirement 23.9).

The model seed of the Forecaster is a separate constant and is not derived from the Root_Seed (Requirement 5.5).

#### Discrete-event algorithm (Requirements 4, 6, 7, 23)

State: `t`, `line` (`mode` in `running | slowdown | stopped`, `next_package`, `work_done`, `target_work`), `queue` (FIFO deque of `(arrival_tick, package_id)`), `workers[1..r]` (`busy_until` or `None`), `accepted`, `interruption_cursor`.

Line release timing uses a *work ledger*. Package `k` is released when cumulative line work reaches `48 * k`. At speed 1 a work tick takes 1 wall tick. At speed 1/2 it takes 2 wall ticks. The wall time of the next release is therefore `t + (target - work)` or `t + 2 * (target - work)`, an exact integer. A full stop sets no next release. After a full stop ends at `e`, work is unchanged, so the next release is `e + 48` (the interruption began at a release instant, so no partial progress exists).

Next instant `t*` is the minimum of: the next scheduled release (if the line is not stopped), the earliest `busy_until`, and the end of the active interruption. All events at `t*` are then processed in four phases:

| Phase | Action | Tie-break |
| --- | --- | --- |
| (a) | Complete corrections finishing at `t*`: return package to accepted. Then end interruptions ending at `t*` (stop recovery or slowdown end). | Corrections by ascending worker ID. Then recoveries by ascending Interruption event ID (23.2, 23.3) |
| (b) | Process line releases due at `t*`. Each released package reaches Inspection at the same instant: unaffected goes to accepted, affected is appended to the queue with arrival `t*`. | Ascending Package ID (23.4) |
| (c) | Begin interruptions triggered by a package released in (b). Event ID order. A stop sets `mode=stopped`. A slowdown sets `mode=slowdown` and reschedules the next release. | Ascending event ID (23.6) |
| (d) | While the queue is non-empty and a worker is idle: pop the queue head, assign it to the lowest idle worker ID, set `start = t*`, `finish = t* + duration`. | FIFO, arrival ties by ascending Package ID. Lowest worker ID (23.7, 23.8) |

Phase (a) before (b) means a slowdown that ends at the same instant as a due release completes first, then the release is processed (23.5). Phase (d) last means a worker freed in (a) takes a package queued in (b) at the same instant, with no gap (7.5).

After phase (d) the engine records an `InstantSnapshot` of the four package counts. Counts are observed only at instant boundaries, so the sum-to-5,000 invariant is evaluated on completed instants.

```python
def simulate(spec: ScenarioSpec, real: Realization) -> Timeline: ...
def snapshot(tl: Timeline, t_ticks: int) -> Snapshot: ...      # state after all events at <= t
def metrics(tl: Timeline, spec: ScenarioSpec) -> RunMetrics: ...
```

`simulate` has no side effects and uses only integers, so the same input gives the same `Timeline` in any mode (23.10). `Timeline` holds, for each package, its release tick, category, duration, worker, start, and finish; the ordered event list; and the interruption records with start, end, and delay.

**Zero-defect and empty-schedule handling (Requirement 29).** Production draws always have 100 to 200 Affected_Packages. A Realization with zero defects and no interruptions exists only as a Test_Configuration built by `testkit.build_fixture`. The engine handles it without special cases that could hide errors:

- With no Affected_Package, the queue never receives an entry and phase (d) is a no-op. `correction_schedule([], [], r)` returns an empty list.
- `T_finish = max(T_line, max((a.finish for a in assignments), default=0))`. The `default=0` argument means `max()` is never called on an empty sequence. For a zero-defect, interruption-free fixture, `T_finish == T_line == 240,000` ticks, and `L == 0`, so correction effort is zero.
- Every ratio whose divisor is `L` or `r * T_finish` goes through `safe_ratio(numerator, denominator)`, which returns `Fraction(0)` plus the flag `empty_schedule=True` when `L == 0`. No division by zero is attempted (Requirement 29.4). Correction utilization is then 0, stored with `utilization_label = "no corrections scheduled"` and shown with that label by the Frontend (Requirement 29.3).
- The `late_arrival` check iterates over zero packages and finds none.

#### Worked slowdown example (Requirement 6.9, 20.6)

Production_Slowdown of 600 s begins when package 2,000 is released at tick `T0`. `D = 6,000` ticks. Work delivered during the slowdown is `D / 2 = 3,000` work ticks `= 62 * 48 + 24`. So 62 packages are released during the slowdown, at `T0 + 96k` for `k = 1..62`. At the slowdown end `T0 + 6,000`, the 63rd package has 24 of 48 work ticks done. It is released at `T0 + 6,000 + 24`. Total line delay `= 6,000 - 3,000 = 3,000` ticks `= 300 s` = Equivalent_Slowdown_Loss (600 s × (1 − 1/2)).

#### Metrics (Requirement 8)

All inputs are integer ticks. `L` = sum of Correction_Durations in ticks. `r` = worker count. `H(x)` means `units.ticks_to_employee_hours(x)`, that is `x / 36,000`, and `SHIFT_TICKS = 288,000`. Every formula is written with `units` helpers and constants, never with inline literals.

| Metric | Formula |
| --- | --- |
| Correction effort (employee-hours) | `H(L)` = `L / 36,000` |
| Modeled assigned line labor (employee-hours) | `H(2 * T_line)` = `2 * T_line / 36,000` **[PD-1]** |
| Modeled assigned correction labor (employee-hours) | `H(r * T_finish)` = `r * T_finish / 36,000` |
| Modeled assigned correction idle (employee-hours) | `H(r * T_finish - L)` = `(r * T_finish - L) / 36,000` |
| Elapsed overtime (hours) | `H(max(T_finish - 288,000, 0))` |
| Employee overtime (employee-hours) | `H(2 * max(T_line - 288,000, 0) + r * max(T_finish - 288,000, 0))` **[PD-1]** |
| Shift throughput (packages per hour) | `accepted(288,000) / 8`. `accepted(288,000)` is read from the snapshot after all events at the instant 288,000 ticks, so an acceptance at exactly 288,000 ticks is counted (inclusive shift end, Requirement 8.7) |
| Line availability | `(T_line - full_stop_ticks) / T_line` |
| Line schedule efficiency | `IDEAL_LINE_TICKS / T_line` = `240,000 / T_line` **[PD-2]** |
| Correction utilization | `safe_ratio(L, r * T_finish)`. Equals 0 with label "no corrections scheduled" when `L == 0` (Requirement 29.3) |
| Queue peak | maximum queue length over instant snapshots |

Labor values are labeled "modeled assigned employee-hours". They are not payroll values (Requirement 1.9, 8.12). Forecast-domain quantities (E, F, S, C in the Forecaster) use `ticks_to_minutes` (`/ 600`), not employee-hours.

#### Staffing analysis (Requirement 9)

```python
def staffing_analysis(tl: Timeline, spec: ScenarioSpec) -> StaffingResult: ...
def correction_schedule(arrivals, durations, r) -> list[Assignment]: ...   # FIFO, lowest worker ID
```

All comparisons use ticks and `SHIFT_TICKS = 288,000`.

1. **Line-overrun check.** If `T_line > SHIFT_TICKS`, return `constraint="line_overrun"` with `T_line`. No staff count is presented as sufficient.
2. **Late-arrival check.** For every Affected_Package, if `arrival + duration > SHIFT_TICKS`, add it to `late_packages`. If any exist, return `constraint="late_arrival"` listing them (the first is identified in the display). A package with `arrival + duration == SHIFT_TICKS` is not late (inclusive shift end).
3. Otherwise run `correction_schedule` for `r` in `range(1, max(n_defects, 1) + 1)` over the original arrivals and durations (Realization reused, no random draw). Report the smallest `r` with `T_finish(r) <= SHIFT_TICKS`. Additional employees `= r_min - 1` **[PD-4]**. Linear search is used: `n <= 200`, so cost is trivial and no monotonicity assumption is needed for correctness. A test separately checks that `T_finish(r)` is non-increasing in `r`.
4. **Zero defects (Requirement 29.2).** When `n_defects == 0`, the search range is `range(1, 2)`, so the baseline correction worker `r = 1` is evaluated. The empty schedule gives `T_finish(1) = T_line <= SHIFT_TICKS`, so `r_min = 1` and additional employees `= 0`. The search never calls `min()` on an empty sequence, because the range always contains at least `r = 1`, and utilization uses `safe_ratio` (see "Zero-defect and empty-schedule handling").
5. Report total workforce `2 + r_min`, completion, modeled assigned employee-hours, and utilization for `r_min` (or "no corrections scheduled" when `L == 0`). Also report `ceil(L / SHIFT_TICKS)` with `L` in ticks, labeled as a capacity reference only. For `L == 0` the reference is 0.

The aggregate bound can mislead. Fixture F8 (hand-calculated, see Testing Strategy) uses a Test_Configuration with a line interval of 56 ticks, so packages 4,998, 4,999, and 5,000 are released at ticks 279,888, 279,944, and 280,000. Each needs 3,000 ticks. `L = 9,000` ticks, so `ceil(9,000 / 288,000) = 1`. With `r = 1` the third correction ends at tick 288,888, past the shift. With `r = 2` the last correction ends at tick 285,888, so the answer is 2.

#### Test_Configuration interface (Requirement 9.15, 20.8, 20.9, DDR-10)

Test_Configurations are built only in `ghostshift.engine.testkit`:

```python
def build_fixture(spec: ScenarioSpec, defects: list[DefectSpec],
                  interruptions: list[InterruptionSpec]) -> tuple[ScenarioSpec, Realization]
```

- `build_fixture` skips the production range checks (for example, a 3-hour stop, a zero-defect Realization, a correction duration outside 1,200 to 3,000 ticks, or `line_interval_ticks` large enough to push `T_line` past the shift). It still checks structural validity (unique IDs, IDs within `package_count`, non-overlapping interruptions). `build_fixture(spec, [], [])` is the zero-defect, interruption-free fixture. Zero-defect is therefore a Test_Configuration only. `draw_realization` always yields 100 to 200 defects.
- Production code builds a Realization only through `draw_realization(root_seed)`, which uses `NORMAL_SCENARIO`.
- Fixtures call `simulate` and `staffing_analysis` directly, in memory. They are never written to the database as Runs.
- Keeping them out of the Frontend: (1) API request models use `extra="forbid"` and have no scenario field; (2) `RunService.create_planned_run` asserts `spec == NORMAL_SCENARIO`; (3) an AST test fails if any module under `ghostshift.api` or `ghostshift.services` imports `ghostshift.engine.testkit`.

### Forecaster

#### Inputs and features (Requirement 13)

For a Plan, `PlanService` passes the Forecaster an ordered list of `HistorySummary` objects for the eligible Comparable_Runs (oldest first, at most `window_length`). Each holds exactly: Affected_Package count `n`, correction effort in minutes `E = ticks_to_minutes_float(L)` (`L / 600`), full-stop minutes `F = ticks_to_minutes_float(full_stop_ticks)`, Equivalent_Slowdown_Loss minutes `S = ticks_to_minutes_float(slowdown_loss_ticks)`, complete-run finish minutes `C = ticks_to_minutes_float(T_finish)`, and category totals. These four conversions are the only place where history ticks become forecast minutes. No Root_Seed, no event data, and no future Run is passed. A history Run's `E` is the sum of its correction durations, so it is independent of `r`. The `r` of the target is read from the configuration of the Plan (see "Bounds").

- Outcome vector `y = [n, E, F, S, C]`.
- Input vector `x = [n, E, F + S]` (defect count, correction effort minutes, total equivalent delay minutes).
- Training examples: for consecutive runs `(i, i+1)`, `X = x_i`, `Y = y_{i+1}`. A window of `m` runs gives `m - 1` examples.
- Forecast input: `x` of the most recent run in the window.

#### Neural_Forecast (Requirement 13.1, 13.2) **[PROPOSED WORKING ASSUMPTION PD-5]**

```python
MODEL_SEED = 20240601      # fixed constant, independent of any Root_Seed
MLPRegressor(hidden_layer_sizes=(4,), activation="tanh", solver="lbfgs",
             alpha=1.0, max_iter=2000, early_stopping=False, random_state=MODEL_SEED)
```

1. Fit a `StandardScaler` on `X_train` and another on `Y_train`, using only the current window's examples (13.3).
2. Fit the model on scaled data inside `warnings.catch_warnings(record=True)`. Store every warning text. A `ConvergenceWarning` is displayed, not suppressed (13.9).
3. Predict from the scaled forecast input, inverse-transform to get the raw prediction vector.
4. If fewer than 5 eligible Comparable_Runs exist, return `status="unavailable", reason="insufficient_history", eligible=m` (13.8). If fitting raises, return `status="unavailable", reason=<exception text>`.
5. No silent fallback is used. If an implementation ever substitutes a different predictor, it must set `fallback_identity` to the actual predictor name (13.10). The default design never does.

#### Baseline_Forecast (Requirement 14.1)

Arithmetic mean of each of the five outcomes over all `m` runs of the History_Window. It is available from one eligible run (`m >= 1`). With zero eligible runs it is unavailable.

#### Bounds (Requirements 14.2 to 14.13, 14.15, 14.17)

One function `apply_bounds(raw, config, r) -> (adjusted, adjustments)` serves both methods. `r` is the configured correction worker count of the target run, read from `config_snapshot.config_json.correction_workers` of the Plan being forecast. Steps run in this order, and each change appends `{outcome, rule, before, after}`. All quantities are in minutes (forecast domain):

1. `n` clipped to `[100, 200]`.
2. `E` clipped to `[2n, 5n]` (with the adjusted `n`).
3. `F` and `S` clipped to `>= 0`.
4. If `F + S > 60` (default interruption configuration **[PD-3]**), scale both by `60 / (F + S)`.
5. `predicted_line_finish = ticks_to_minutes(IDEAL_LINE_TICKS) + F + S = 400 + F + S` **[PD-2]**.
6. `minimum_finish = max(predicted_line_finish, E / r)` and `maximum_finish = predicted_line_finish + E`. `C` is clipped to `[minimum_finish, maximum_finish]` (Requirement 14.9). If `C` changes, the adjustment record names the violated side ("below minimum_finish = max(line finish, E / r)" or "above maximum_finish = line finish + E") and stores the raw value, so raw `C` is preserved in `forecast_value.raw_value` (14.12).

Since `r >= 1`, `E / r <= E`, so `minimum_finish <= maximum_finish` always holds and the interval is never empty. The step is applied by the same function to the Neural_Forecast and the Baseline_Forecast (14.10). The interface and the Methodology_Panel state the minimum and maximum values used, and explain that the maximum is conservative when `r > 1`, because several workers can overlap corrections with the line (14.11).

Values stay as floats (fractional expectations), and only the display rounds (14.15).

**How matching Staffing_Configuration defines comparable history.** `config_snapshot.comparable_key` includes the Line_Operator count and the Correction_Worker count (Requirement 12.6, 12.7). A Run with a different `r` has a different `comparable_key` and is not selected. Consequently every Run in a History_Window shares the target's `r`. The finish times `C` that the models learn from therefore come from the same staffing, and the `E / r` term in the bound uses the same `r` that produced the history.

**Fixture (Requirement 14.17).** `r = 1`, `n = 150`, `E = 600` minutes, `F = S = 0`, raw `C = 400` minutes. Then `predicted_line_finish = 400`, `minimum_finish = max(400, 600 / 1) = 600`, `maximum_finish = 400 + 600 = 1,000`. The adjusted `C` is 600 minutes (at least 600). The record keeps raw 400 and the reason. The same result holds for both methods.

#### Category forecast (Requirement 14.14)

`share_c = sum over window of category c / sum over window of all categories`. `forecast_c = adjusted_n * share_c`. The shares sum to 1, so forecasts sum to `adjusted_n`.

#### Evaluation (Requirement 15)

- **Live evaluation.** A Target_Run is *scored* only if the Run is `completed`, and both a neural forecast and a baseline forecast exist with `status="available"` for its Plan, and both were committed before the Run's realization was created (structurally guaranteed by the T1 and T2 ordering, and re-checked by comparing sequence numbers).
- For each outcome and method, over the **same** set of scored Target_Run IDs: signed error `actual - adjusted`, absolute error, `MAE = mean(|e|)`, `RMSE = sqrt(mean(e^2))`, with units (count, minutes) and `n_scored`. Actual minutes are `ticks_to_minutes_float(actual_ticks)`.
- **Bounded predictions are primary (Requirements 14.13, 15.6).** `GET /api/evaluation` defaults to `basis=bounded` and uses `adjusted_value`. The raw predictions stay stored and viewable: `basis=raw` returns the same table computed from `raw_value`, and the results view has a secondary "Show raw predictions" toggle. The raw table is labeled "before bounds, not the primary evaluation".
- The report shows which method has the lower error per outcome, including when the baseline wins (15.9). Nothing in code or tests requires the neural model to win (15.11).
- **Walk-forward check.** `walk_forward(history)` retrains at each step on only earlier runs and scores the next run. Its results are computed on demand and are never written to `forecast`. The API path and UI label are separate (15.8).
- The UI states that independent random outcomes carry little predictable signal and that the neural evaluation is experimental (13.11, 15.10).

### Persistence_Layer

Repositories: `ConfigRepo`, `PlanRepo`, `ForecastRepo`, `RunRepo`, `TimelineRepo`, `SummaryRepo`, `AnalysisRepo`. Each takes a connection supplied by a `unit_of_work()` context manager. `unit_of_work(write=True)` issues `BEGIN IMMEDIATE`, commits on success, and rolls back on any exception. Repositories never commit.

Schema details are in "Data Models". Migrations are numbered SQL files applied in order inside a transaction, recorded in `schema_migration`, and mirrored in `PRAGMA user_version`.

### Application services

| Service | Operation | Transaction boundary |
| --- | --- | --- |
| `PlanService.create_plan` | Read history snapshot (read transaction). Train. Commit plan, forecasts, values, `planned` run. Cancel any older `planned` run for the same configuration as superseded (`planned -> cancelled`). | T1, one write transaction |
| `PlanService.edit_targets` | Append target or basis changes while the Run is `planned`. Reject with `PLAN_FROZEN` otherwise | One `BEGIN IMMEDIATE` transaction that reads the run state first (DDR-14) |
| `PlanService.refresh` | Create a new Plan against the current fingerprint, supersede the older `planned` Run, keep the older forecasts in the archive | T1 |
| `RunService.start` | Verify state is `planned`, no Active_Run, fingerprint equal. Draw and simulate. Insert realization, packages, events, freeze the plan, set `running`. | T2, one `BEGIN IMMEDIATE` transaction |
| `RunClock` | Advance the clock, then commit `clock_ticks`, `event_cursor`, and `sample_id` as one sample every progress interval. Publish only after the commit | Short write per commit |
| `PlaybackService` | Build the Playback_Snapshot, serve events after a cursor, and answer SSE resumption (DDR-13) | Read transaction |
| `RunService.pause/resume/cancel` | State change plus clock position | One transaction each |
| `RunService.complete` | Compute summary and staffing analysis from the stored timeline, insert summary, `running -> completed` | T3, one transaction |
| `RecoveryService.recover_on_startup` | `running -> paused`, or `failed` if inconsistent | One transaction per Run |
| `StaffingService`, `ReplayService` | Recompute from stored Realization, store labeled derived results | One transaction each |
| `EvaluationService` | Read-only joins | Read transaction |

### Start procedure (Requirements 10.12 to 10.15, 11.13, 11.14)

```text
RunService.start(run_id):
  BEGIN IMMEDIATE
  run = select run where id = run_id
  if run.state in ('running','paused','completed'): -> 409 ALREADY_STARTED, create nothing
  if run.state in ('cancelled','failed'):            -> 409 ILLEGAL_TRANSITION, create nothing
  -- from here on run.state == 'planned'
  if exists run where state in ('running','paused'): -> 409 ACTIVE_RUN_EXISTS (report it)
  current = fingerprint(current config, plan.window_length, eligible_history_ids(plan.window_length))
  if current != plan.forecast_fingerprint:  -> 409 STALE_FORECAST, create nothing
  root_seed = secrets.randbits(128)
  real = draw_realization(root_seed); tl = simulate(NORMAL_SCENARIO, real)
  insert realization_hash, package rows, run_event rows, correction data
  UPDATE plan SET frozen_seq = next ledger value WHERE id = run.plan_id   -- freeze (DDR-14)
  UPDATE run SET state='running', started_at=..., root_seed=... WHERE id=? AND state='planned'
  COMMIT
```

Because a second request waits on `BEGIN IMMEDIATE`, it sees the committed state of the first. A repeated or second-tab start therefore finds that the Run is no longer in the `planned` state (it is already `running`, `paused`, or `completed`) and is rejected with `ALREADY_STARTED`. The fingerprint comparison is a separate precondition. It is evaluated only while the Run is `planned`, and a mismatch produces `STALE_FORECAST`. The partial unique index is a second line of defense: a concurrent bug cannot create two Active_Runs.

`Forecast_Fingerprint = sha256(canonical_json({config_fingerprint, window_length, history_run_ids}))`, where `history_run_ids` is the ordered list (oldest first) of eligible Comparable_Run IDs that the Forecaster used. Changing the configuration, the window length, or the eligible IDs changes the digest. Planner edits of target values do not (they are recorded separately in `plan_change`).

**When forecasts refresh.** `stale` is a derived flag: `GET /api/plans/{id}` recomputes the current fingerprint and compares it with the saved one, so no write is needed to mark staleness (a write inside a rejected start transaction would be rolled back anyway). The fingerprint changes when the configuration changes, when the Planner selects a different window length, or when the eligible ID list changes. Completing any Comparable_Run, whether interactive or generated, adds a new ID to the end of the eligible list (and drops the oldest ID when the window is full). That changes the ordered `history_run_ids`, so every older `planned` Plan becomes stale. The Frontend then shows the stale banner and offers "Refresh forecast", which calls `POST /api/plans/{id}/refresh`. Refresh trains and saves new forecasts in a new T1 transaction, supersedes the older planned Run (`planned -> cancelled`), and leaves the older forecasts in the archive (Requirement 10.16, 10.17). A Run can only be started from a Plan whose fingerprint equals the current one.

### Backend API

JSON over HTTP under `/api`. Error body: `{"code": "...", "message": "...", "details": {...}}`. All request models forbid extra fields.

| Method and path | Purpose | Notes |
| --- | --- | --- |
| `GET /api/config` | Standard scenario, distributions text for Methodology_Panel, engine version | Read only. No volume or range inputs (1.11) |
| `GET /api/history?window=N` | Eligible Comparable_Run summaries, the actual count used, and the selected N | N in 5..20. The response includes `used_count` so the UI shows "using m of N" (12.5) |
| `POST /api/plans` | Body `{window_length, basis}`. Creates Plan, forecasts, `planned` Run | 201 |
| `POST /api/plans/{id}/changes` | Append Planner changes to target values or basis. Allowed only while the Run is `planned` | Append only. 409 `PLAN_FROZEN` once the Run has started (28.3) |
| `POST /api/plans/{id}/refresh` | New Plan and forecasts against the current fingerprint. Supersedes the older planned Run | 201. Older forecasts stay archived (10.17) |
| `GET /api/plans/{id}` | Plan, forecasts, availability, derived `stale` flag, `frozen` flag | |
| `POST /api/runs/{id}/start` | Start procedure | 409 codes: `ACTIVE_RUN_EXISTS`, `STALE_FORECAST`, `ALREADY_STARTED`, `ILLEGAL_TRANSITION` |
| `POST /api/runs/{id}/pause`, `/resume`, `/cancel` | State transitions | 409 `ILLEGAL_TRANSITION` |
| `POST /api/runs/{id}/playback` | Body `{speed}`. Speed is a presentation setting | Does not change results. Takes effect at the next sample |
| `POST /api/runs/{id}/finish` | Immediate finish: in one transaction, commit `clock_ticks = T_finish` and the final `event_cursor`, then complete (T3) | Same timeline |
| `GET /api/runs/active` | Active_Run or null | Drives the disabled Start control (16.13) |
| `GET /api/runs/{id}` | State and the Playback_Snapshot (below) | Never includes unrevealed values |
| `GET /api/runs/{id}/snapshot` | Authoritative Playback_Snapshot at the committed position | Used by every reconnect and recovery (27.2) |
| `GET /api/runs/{id}/events?after=seq` | Revealed events with `seq > after` and `seq <= event_cursor` (so `time <= clock`) | Stateless cursor for reconnection and gap repair |
| `GET /api/runs/{id}/stream` | SSE: `snapshot`, `reset`, `event`, and `sample` messages | `Last-Event-ID` semantics below |
| `GET /api/runs/{id}/summary` | Final summary, plan comparison (`plan_comparison.variance` is computed at read time as actual minus target) | 409 `RUN_NOT_COMPLETED` before completion |
| `GET /api/runs/{id}/staffing` | Staffing_Analysis (computed at completion) | |
| `POST /api/runs/{id}/replay` | Replay from stored Realization, compare to summary | Stored in `whatif_result` with `kind='replay'`, labeled "not part of production history" |
| `GET /api/runs` | Run list with state and origin | |
| `GET /api/evaluation?basis=bounded\|raw` | Live saved-forecast evaluation. Default `bounded` (primary). `raw` shows the pre-bound predictions | Both retain the shared Target_Run IDs |
| `GET /api/evaluation/walk-forward` | Retrospective evaluation | Separate path |

**Reveal rule (11.16, 11.17, 27.1).** Every handler that returns timeline data reads the committed `clock_ticks` and `event_cursor` of the Run and returns only events with `seq <= event_cursor`, which are exactly the events with `time_ticks <= clock_ticks`. Future events, defect identities of unreached packages, interruption schedules, and `T_finish` are not returned until the committed clock passes them. Summary endpoints require `completed`. The RunClock publishes (SSE) only after the sample's transaction has committed.

**Playback_Snapshot payload** (`GET /api/runs/{id}/snapshot`, also embedded in `GET /api/runs/{id}`, in the SSE `snapshot` and `reset` messages):

```json
{
  "run_id": "…", "state": "running",
  "epoch": 1,               "sample_id": 42,
  "clock_ticks": 123600,    "event_cursor": 2310,
  "speed": 4,
  "counters": {
    "awaiting_inspection": 2601, "accepted": 2395, "queued": 3, "in_service": 1,
    "processed": 2399, "defects_detected": 56, "corrections_completed": 52,
    "interruptions_started": 1,
    "by_category": {"1": 7, "2": 6, "3": 8, "4": 5, "5": 9, "6": 7, "7": 6, "8": 8}
  },
  "line": {"mode": "running", "interruption_event_id": null},
  "queue": [1204, 1219, 1244],
  "workers": [{"worker_id": 1, "package_id": 1190, "start_ticks": 122000, "duration_ticks": 2400}],
  "recent_events": [ { "seq": 2300, "time_ticks": 123000, "phase": "…", "kind": "release_inspect", "package_id": 2399, "worker_id": null, "interruption_event_id": null, "category": null } ]
}
```

`counters` always sums `awaiting_inspection + accepted + queued + in_service = 5000`. `recent_events` holds the last 400 revealed events (enough to rebuild the scene of at most about 60 moving packages), each with `seq <= event_cursor`. Each event has the same shape as in the Events payload, and `category` is set only on `defect_detected` events. `epoch` is `run.recovery_epoch`, which increases whenever recovery moves the Run back to a committed position. `sample_id` increases by one at every committed sample within an epoch. A `correction_start` event carries the duration of the correction it starts (revealed at its start time, not earlier).

**Events payload** (`GET /api/runs/{id}/events?after=S&limit=500`): `{ "epoch", "sample_id", "clock_ticks", "event_cursor", "events": [ {seq, time_ticks, phase, kind, package_id?, worker_id?, interruption_event_id?, category, payload?} ], "has_more" }`. `category` is the package's Error_Category (1 to 8) on `defect_detected` events and `null` on every other kind, so the client can fold `by_category` and colour the ghost effect without a lookup. Events are in ascending `seq`, all with `seq > S` and `seq <= event_cursor`. If `S > event_cursor`, the response is 409 `CURSOR_AHEAD` with the current snapshot, which tells the client that the server is behind it.

A planned Run has no Realization, so `GET /api/runs/{id}/snapshot` returns `null`, `GET /api/runs/{id}` has `snapshot: null`, `events` returns `{epoch, sample_id, clock_ticks: 0, event_cursor: 0, events: [], has_more: false}`, and `after > 0` returns 409 `CURSOR_AHEAD` with `details.snapshot: null`. Otherwise `CURSOR_AHEAD` `details.snapshot` uses exactly the Playback_Snapshot shape above. All public emissions go through one adapter (`ghostshift.api.snapshot_view.public_snapshot`).

**SSE message types and `Last-Event-ID` semantics** (`GET /api/runs/{id}/stream`). Each message has an `id:` field of the form `<epoch>:<event_cursor>`:

| Message | Data | When |
| --- | --- | --- |
| `snapshot` | Playback_Snapshot | First message of a connection that has no `Last-Event-ID` |
| `reset` | Playback_Snapshot | First message of a connection when the `Last-Event-ID` epoch differs from the current epoch, or its cursor is greater than the current `event_cursor` (the server is behind the client), or the cursor is older than the retained window |
| `event` | One revealed event | After each committed sample, once per event with `seq` above the previous cursor, in order |
| `sample` | `{epoch, sample_id, clock_ticks, event_cursor, state, speed}` | After the `event` messages of the same committed sample |

On reconnect the browser's `EventSource` sends `Last-Event-ID: <epoch>:<seq>`. If the epoch matches and `seq <= event_cursor`, the server resends every `event` with `seq` above that value up to the current cursor and then continues live. Resending is safe because the client discards any event with `seq <=` its own last sequence number (DDR-13). Messages are never sent for events beyond the committed cursor. The retained window is the snapshot's recent-event window (`SNAPSHOT_EVENT_LIMIT` = 400 events): a cursor more than 400 below the current one yields `reset`. A malformed `Last-Event-ID` is treated as absent. A planned Run streams one `snapshot` message with `data: null` and `id: <epoch>:0`, then the stream closes. A terminal Run (completed, cancelled, failed) streams one `snapshot` and closes, whatever `Last-Event-ID` was sent. The server publishes only after the sample transaction commits, and also polls the committed row (default every 5 s) to pick up pause, finish, and speed changes made outside the clock.

### Frontend

Stack **[PROPOSED WORKING ASSUMPTION PD-6]**: React and TypeScript, Vite build, React Router, TanStack Query for server state, Recharts for charts (all versions pending verification, DDR-2).

```text
src/views/        PlanningView, LiveFloorView, ResultsView, HistoryView
src/components/   ConveyorCanvas, GhostLayer, Accumulator, StatusBar, PlaybackControls,
                  ChartWithTable, MethodologyPanel, StalenessBanner, StaffingCard
src/state/        eventLog.ts (revealed events keyed by seq, duplicate filter), samples.ts (committed samples),
                  interpolation.ts (pure: samples, wallNow -> displayed ticks), reconcile.ts (snapshot reconciliation),
                  clock.ts, countersFold.ts
src/animation/    deriveScene.ts (pure: events, simTime -> scene), renderer.ts
src/units.ts      presentation conversions of tick values (ticksToSeconds, ticksToMinutes, formatDuration)
```

- **Units.** `units.ts` mirrors the backend constants (`TICKS_PER_SECOND = 10`, `SHIFT_TICKS = 288_000`) and converts tick values (simulated time, durations) for display only. Employee-hours and other labor figures arrive from the Backend as decimals and are only formatted (for example 13.33 for display, 13.333333 in the table view). A shared golden-vector test (see Testing Strategy) checks that `units.ts` agrees with `ghostshift.engine.units`. Inline conversion literals are forbidden outside `units.ts` (lint test, Property 28).
- **Clock and events.** The Frontend holds the revealed events keyed by `(epoch, seq)` and the list of received committed samples. Events with `seq <=` the last stored `seq` of the same epoch are ignored. Displayed simulated time is computed by buffered interpolation (below), never from a local free-running timer.
- **Buffered interpolation** (DDR-13). The client displays time one *render delay* behind the newest committed sample, so a next sample is normally available to interpolate toward. With `D` = one sample interval (250 wall-milliseconds, DDR-9) and `q = wallNow - D`: find the committed samples `prev` (the latest with arrival wall time `w_prev <= q`) and `next` (the following sample). Displayed ticks `d = min(next.clock_ticks, prev.clock_ticks + rate(prev) * (q - w_prev))`, where `q - w_prev` is in wall-seconds, `rate(prev) = prev.speed * BASE_RATE` is in ticks per wall-second, and `BASE_RATE = TICKS_PER_SECOND` (speed 1 is real time, the same rate as the RunClock, DDR-17). If no `next` exists yet, `d = min(latest.clock_ticks, prev.clock_ticks + rate(prev) * (q - w_prev))`. In every case `d <= latest.clock_ticks`, and `d` never decreases within an epoch. Events with `time_ticks > d` are not counted or drawn, and events with `time_ticks > latest.clock_ticks` are never held at all.
- **Pause and resume.** While `state = paused` the displayed time is the committed pause position and does not change: if `d` is behind that position when the paused sample arrives, it advances to the pause position (at most the render delay's worth of simulated time, over at most 250 ms, or immediately under reduced motion) and then holds. Resume first commits a sample at the unchanged position, so the display stays held until a later sample provides a `next`.
- **Immediate finish.** The Frontend calls `/finish`, which commits `clock_ticks = T_finish` and the final cursor. The client then fetches the snapshot and the events after its cursor, sets displayed time to `T_finish`, and renders the final scene and summary.
- **Reconciliation** (DDR-13). On SSE reconnect, page reload, `reset` message, or sequence gap, the client fetches `GET /snapshot` and reconciles (see "Reconciliation algorithm" under DDR-13). It rolls back to the snapshot whenever the snapshot is earlier than what it holds, so counters are not required to be monotonic across a recovery.
- **Counters.** `countersFold` is `snapshot.counters` plus the count of revealed events with `seq > snapshot.event_cursor` and `time_ticks <= displayed time` (counting only, no operational formulas). A test asserts the fold equals the Backend snapshot at the same clock (17.8, 17.10). Final Run figures always come from the Backend summary.
- **Animation.** `deriveScene` is a pure function from `(events, simTime)` to a scene description of at most about 60 moving packages (17.7). A `<canvas>` renderer draws it with `requestAnimationFrame`. A ghost effect starts at a `defect_detected` event, colored and shaped by Error_Category. Frame rate and resizing only change rendering and never change counters.
- **Playback controls.** Pause calls the pause endpoint, which commits the pause position. The animation and the displayed clock then hold at that committed position, so they stop together (17.12). Speed changes call `/playback` and take effect at the next committed sample. Immediate finish is described above (17.13).
- **Reduced motion.** `prefers-reduced-motion` switches to step updates without movement. Every counter, status text, and control stays (17.14, 18.3).
- **Charts.** `ChartWithTable` renders a chart and a toggleable table of the same data (16.10). Status is never conveyed by color alone (18.4).
- **Wording.** "Affected packages" for defects. "Failed" appears only for Run_State (16.12). Positive variances read "+N additional minutes" or "+N additional affected packages" (16.8).
- **Staleness.** `StalenessBanner` disables Start and offers "Refresh forecast" when the API reports `stale`. The Start control is disabled and shows Active_Run status while one exists (16.13).
- **Plan freeze.** Target and basis inputs are editable only while the Plan's Run is `planned`. When the API reports `frozen`, inputs are read-only and show the original targets used for planned-versus-actual comparison. A `PLAN_FROZEN` response (for example from a second tab) shows a message and reloads the frozen Plan.
- **History count.** The planning view shows "Using m of N comparable runs" with `used_count` from `/api/history`. Generated runs appear in the list labeled "simulation run (generated)".
- **Empty schedule.** A correction utilization of 0 with `empty_schedule = true` is displayed as "0% (no corrections scheduled)".
- **Raw predictions.** The results view shows bounded predictions as primary. A secondary toggle shows raw predictions and raw-prediction errors, labeled "before bounds".

## Data Models

### Identifiers, versions, timestamps

- Primary keys are `TEXT` UUIDv7-style sortable IDs generated by the application (stable, never reused). `INTEGER` keys are used only for per-run child rows `(run_id, n)`.
- Every top-level table has `schema_version INTEGER NOT NULL`, the version of the table's row format. `PRAGMA user_version` holds the database schema version.
- `created_at` is UTC ISO-8601 text for display. Ordering uses integer sequence columns (`commit_seq`, `completion_seq`) from a single `ledger` counter, so ordering never depends on clock resolution.
- **Unit naming rule.** Engine-domain time columns hold integer ticks and end in `_ticks` (for example `clock_ticks`, `t_line_ticks`, `correction_work_ticks`, `full_stop_ticks`, `slowdown_loss_ticks`). Forecast-domain columns and JSON keys hold minutes (`REAL`) and end in `_min` (`correction_effort_min`, `full_stop_min`, `slowdown_loss_min`, `finish_min`). Counts have no suffix. No column holds seconds or hours. Employee-hours are derived at read time with `ticks_to_employee_hours` and stored only as exact fractions inside `metrics_json` (numerator and denominator in ticks-based units).

### Tables

```sql
PRAGMA foreign_keys = ON;  PRAGMA journal_mode = WAL;

CREATE TABLE schema_migration (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);

CREATE TABLE ledger (n INTEGER PRIMARY KEY AUTOINCREMENT);   -- source of commit_seq values

CREATE TABLE config_snapshot (
  id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL,
  config_fingerprint TEXT NOT NULL,         -- sha256 of full config JSON
  comparable_key TEXT NOT NULL,             -- sha256 of {volume, line speed, staffing, distributions,
                                            --   interruption config, engine major}
  config_json TEXT NOT NULL, engine_version TEXT NOT NULL, created_at TEXT NOT NULL,
  UNIQUE (config_fingerprint));

CREATE TABLE plan (
  id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL,
  config_id TEXT NOT NULL REFERENCES config_snapshot(id),
  window_length INTEGER NOT NULL CHECK (window_length BETWEEN 5 AND 20),
  eligible_count INTEGER NOT NULL,
  history_run_ids_json TEXT NOT NULL,       -- ordered, oldest first
  forecast_fingerprint TEXT NOT NULL,
  basis TEXT NOT NULL CHECK (basis IN ('neural','baseline','entered')),   -- editable only while planned
  target_values_json TEXT NOT NULL,         -- keys use _min suffixes. Editable only while planned
  initial_basis TEXT NOT NULL,              -- as created, never changes
  initial_target_values_json TEXT NOT NULL, -- as created, never changes
  frozen_seq INTEGER,                       -- set in the start transaction (T2). NULL while planned
  commit_seq INTEGER NOT NULL, created_at TEXT NOT NULL);

CREATE TABLE plan_change (                  -- append-only audit of edits made while planned
  id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES plan(id),
  change_seq INTEGER NOT NULL,              -- from ledger
  changed_at TEXT NOT NULL, field TEXT NOT NULL, old_value TEXT, new_value TEXT);

CREATE TABLE forecast (                      -- Forecast_Archive header, immutable
  id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL,
  plan_id TEXT NOT NULL REFERENCES plan(id),
  method TEXT NOT NULL CHECK (method IN ('neural','baseline')),
  status TEXT NOT NULL CHECK (status IN ('available','unavailable')),
  unavailable_reason TEXT, fallback_identity TEXT, warnings_json TEXT,
  model_params_json TEXT, scaling_json TEXT, training_run_ids_json TEXT,
  library_versions_json TEXT, training_example_count INTEGER,
  commit_seq INTEGER NOT NULL, created_at TEXT NOT NULL,
  UNIQUE (plan_id, method));

CREATE TABLE forecast_value (               -- immutable
  forecast_id TEXT NOT NULL REFERENCES forecast(id),
  outcome TEXT NOT NULL CHECK (outcome IN
    ('defect_count','correction_effort_min','full_stop_min','slowdown_loss_min','finish_min')),
  raw_value REAL NOT NULL, adjusted_value REAL NOT NULL,   -- minutes or count, per outcome name
  unit TEXT NOT NULL CHECK (unit IN ('count','minutes')),
  adjustments_json TEXT NOT NULL,
  PRIMARY KEY (forecast_id, outcome));

CREATE TABLE forecast_category (            -- immutable
  forecast_id TEXT NOT NULL REFERENCES forecast(id),
  category INTEGER NOT NULL CHECK (category BETWEEN 1 AND 8),
  share REAL NOT NULL, expected_count REAL NOT NULL,
  PRIMARY KEY (forecast_id, category));

CREATE TABLE run (
  id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL,
  plan_id TEXT NOT NULL UNIQUE REFERENCES plan(id),
  config_id TEXT NOT NULL REFERENCES config_snapshot(id),
  kind TEXT NOT NULL DEFAULT 'production' CHECK (kind = 'production'),
  origin TEXT NOT NULL DEFAULT 'interactive' CHECK (origin IN ('interactive','generated')),
  state TEXT NOT NULL CHECK (state IN
    ('planned','running','paused','completed','cancelled','failed')),
  failure_reason TEXT,
  root_seed TEXT,                           -- decimal string of 128-bit int; NULL until start
  rng_details_json TEXT,                    -- {bit_generator:"PCG64", numpy:"x.y.z", spawn_order:[...]}
  engine_version TEXT NOT NULL,
  realization_hash TEXT,                    -- sha256 of canonical realization JSON
  clock_ticks INTEGER NOT NULL DEFAULT 0,
  event_cursor INTEGER NOT NULL DEFAULT 0,  -- highest seq with time_ticks <= clock_ticks, committed with it
  sample_id INTEGER NOT NULL DEFAULT 0,     -- +1 at every committed sample within an epoch
  recovery_epoch INTEGER NOT NULL DEFAULT 0,-- +1 each time recovery restores a committed position
  playback_speed INTEGER NOT NULL DEFAULT 1,
  started_seq INTEGER, started_at TEXT,
  completion_seq INTEGER UNIQUE, completed_at TEXT, ended_at TEXT,
  created_at TEXT NOT NULL);

-- At most one Active_Run (running or paused):
CREATE UNIQUE INDEX one_active_run ON run((1)) WHERE state IN ('running','paused');

CREATE TABLE package (                      -- realization + schedule, immutable after start
  run_id TEXT NOT NULL REFERENCES run(id), package_id INTEGER NOT NULL CHECK (package_id BETWEEN 1 AND 5000),
  release_ticks INTEGER NOT NULL,
  category INTEGER CHECK (category BETWEEN 1 AND 8),
  duration_ticks INTEGER CHECK (duration_ticks BETWEEN 1200 AND 3000),
  worker_id INTEGER, start_ticks INTEGER, finish_ticks INTEGER,
  PRIMARY KEY (run_id, package_id),
  CHECK ((category IS NULL) = (duration_ticks IS NULL)));

CREATE TABLE interruption (
  run_id TEXT NOT NULL REFERENCES run(id), event_id INTEGER NOT NULL,
  checkpoint_package INTEGER NOT NULL CHECK (checkpoint_package IN (1000,2000,3000,4000)),
  kind TEXT NOT NULL CHECK (kind IN ('conveyor_jam','scanner_outage','equipment_stoppage','production_slowdown')),
  duration_ticks INTEGER NOT NULL, start_ticks INTEGER NOT NULL, end_ticks INTEGER NOT NULL,
  delay_ticks INTEGER NOT NULL,             -- full stop: duration; slowdown: duration/2
  PRIMARY KEY (run_id, event_id));

CREATE TABLE run_event (                    -- ordered timeline, served only when time_ticks <= clock
  run_id TEXT NOT NULL REFERENCES run(id), seq INTEGER NOT NULL,
  time_ticks INTEGER NOT NULL, phase TEXT NOT NULL CHECK (phase IN ('a','b','c','d')),
  kind TEXT NOT NULL CHECK (kind IN
    ('release_inspect','defect_detected','correction_start','correction_end',
     'interruption_start','interruption_end')),
  package_id INTEGER, worker_id INTEGER, interruption_event_id INTEGER, payload_json TEXT,
  PRIMARY KEY (run_id, seq));
CREATE INDEX run_event_time ON run_event(run_id, time_ticks);

CREATE TABLE run_summary (                  -- exactly one per completed Run
  run_id TEXT PRIMARY KEY REFERENCES run(id),
  schema_version INTEGER NOT NULL,
  t_line_ticks INTEGER NOT NULL, t_finish_ticks INTEGER NOT NULL, correction_work_ticks INTEGER NOT NULL,
  defect_count INTEGER NOT NULL, category_totals_json TEXT NOT NULL,
  full_stop_ticks INTEGER NOT NULL, slowdown_loss_ticks INTEGER NOT NULL, interruption_count INTEGER NOT NULL,
  queue_peak INTEGER NOT NULL,
  accepted_at_shift_end INTEGER NOT NULL,   -- accepted at tick 288,000, inclusive
  empty_schedule INTEGER NOT NULL DEFAULT 0 CHECK (empty_schedule IN (0,1)),  -- 1 when L = 0
  metrics_json TEXT NOT NULL,               -- exact fractions and all Requirement 8 measures
  created_at TEXT NOT NULL);

CREATE TABLE staffing_analysis (            -- derived, one per completed Run
  run_id TEXT PRIMARY KEY REFERENCES run(id),
  constraint_kind TEXT CHECK (constraint_kind IN ('line_overrun','late_arrival')),
  late_packages_json TEXT, min_workers INTEGER, additional_employees INTEGER,
  capacity_reference INTEGER NOT NULL,      -- ceil(L_ticks / SHIFT_TICKS). 0 when L = 0
  result_json TEXT NOT NULL);

CREATE TABLE whatif_result (                -- NOT a Run; never read by Forecaster
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES run(id),
  kind TEXT NOT NULL CHECK (kind IN ('what_if','replay')),
  workers INTEGER, matches_original INTEGER, result_json TEXT NOT NULL, created_at TEXT NOT NULL);
```

### Constraints, triggers, and transactions

- `CHECK (kind = 'production')` on `run`, plus the absence of Replay and What_If rows from `run` and `run_summary`, makes it impossible for them to enter history (24.3). Only `whatif_result` stores them, linked by FK (24.2).
- `BEFORE UPDATE` and `BEFORE DELETE` triggers `RAISE(ABORT)` on `forecast`, `forecast_value`, `forecast_category`, `package`, `interruption`, `run_event`, and `run_summary`, and on `run` when changing `root_seed`, `realization_hash`, or `plan_id` after they are set. This protects archived predictions and the Event_Realization (15.2, 11.6).
- A trigger on `run` rejects any `state` change not in the allowed transition table (11.2, 11.3, 11.5), so the table is enforced in the database as well as in `RunService`.
- A trigger rejects `UPDATE run SET state='completed'` unless a `run_summary` row exists, and an insert into `run_summary` for a Run not in `running` (11.14, 11.20).
- **Plan freeze triggers (Requirement 28, DDR-14).**
  - `plan_freeze_insert_change`: `BEFORE INSERT ON plan_change` raises `ABORT 'PLAN_FROZEN'` unless the Run of the plan has `state = 'planned'`.
  - `plan_freeze_update`: `BEFORE UPDATE ON plan` raises `ABORT 'PLAN_FROZEN'` when the Run of the plan is not `planned`, or when `frozen_seq` is already set. A second trigger raises `ABORT` for any update of `config_id`, `window_length`, `eligible_count`, `history_run_ids_json`, `forecast_fingerprint`, `initial_basis`, `initial_target_values_json`, or `commit_seq`, in every state.
  - `plan_change_append_only`: `BEFORE UPDATE` and `BEFORE DELETE` on `plan_change` always raise `ABORT`.
  - `plan_frozen_at_start`: `BEFORE UPDATE OF state ON run WHEN OLD.state='planned' AND NEW.state='running'` raises `ABORT` unless the plan's `frozen_seq` is not null, so a Run cannot start without freezing its plan.
- `CHECK (origin IN ('interactive','generated'))` labels generated Runs. Both origins are eligible for history when they are completed production Runs of the same `comparable_key` (Requirement 11.21, 12.11).
- Comparable history query (single SQL statement, used for both display and the fingerprint):

```sql
SELECT r.id FROM run r
JOIN config_snapshot c ON c.id = r.config_id
JOIN run_summary s ON s.run_id = r.id
WHERE r.state = 'completed' AND c.comparable_key = :key
ORDER BY r.completion_seq DESC LIMIT :n;     -- then reversed to oldest-first
```

- Atomic write sets: T1 (plan, forecasts, planned run), T2 (start), T3 (completion), pause, cancel, recovery. No transaction spans a clock tick wait.

### Run lifecycle details

- **Progress commit interval (DDR-9).** The RunClock writes `clock_ticks`, `event_cursor`, and `sample_id` in one transaction, at most once per 1 wall-second while running, and at every state transition. `event_cursor` is computed in the same transaction as the highest `seq` with `time_ticks <= clock_ticks`. Events are published to browsers only after that transaction commits. After an application crash the Run is `paused` at the last committed `clock_ticks`. At most about 1 wall-second of progress is lost. Because the timeline is stored, resuming reveals the same events.
- **Crash recovery.** On startup, for each Run with `state='running'`: verify that `realization_hash` equals the hash recomputed from `package` and `interruption`, that 5,000 `package` rows exist, and that the event count is consistent. If so, set `paused` (keeping `clock_ticks`) and increment `recovery_epoch`. If not, set `failed` with `failure_reason` (11.10, 11.11). The epoch increment tells every connected or reconnecting browser that the committed position may be earlier than one it displayed (DDR-13).
- **Cancel.** One transaction sets `cancelled`, stores `clock_ticks`, and leaves Realization rows untouched (11.8). No transition leaves `cancelled` (11.9).
- **Idempotent completion.** `run_summary.run_id` is the primary key, and `completion_seq` is `UNIQUE`. A repeated completion call finds `state='completed'` and returns the stored summary without writing (11.14).
- **Generated production runs.** `scripts/generate_production_history.py` drives the same service path as the interface for each Run: create a plan with both forecasts (T1), start (T2), immediate finish and completion (T3). It sets `origin='generated'`. Because each Run has a plan and forecasts committed before its Realization exists, a generated Run is a completed production Run, is eligible for the History_Window when its `comparable_key` matches, and is scored in the evaluation. The UI labels such Runs "simulation run (generated)" and the repository documents them as generated by this simulator (11.21, 12.11, 22.7). No wording in the application calls them demonstration data or excludes them from comparison.

### Derived views

`v_forecast_error(run_id, method, outcome, predicted_bounded, predicted_raw, actual, signed_error_bounded, abs_error_bounded, signed_error_raw, abs_error_raw)` joins `forecast_value` to `run_summary` for completed Runs whose `forecast.commit_seq < run.started_seq`. Actuals are `ticks_to_minutes` of the `_ticks` columns for minute outcomes. `EvaluationService` reads this view, restricts to Runs having both methods available, and uses the bounded columns for the primary evaluation (14.13, 15.6) and the raw columns for the secondary view.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

**Reflection.** The prework produced about 75 testable criteria (the revision added the criteria of Requirements 26 to 29, 14.9 to 14.17, and 20.28 to 20.34). Criteria that share one invariant were merged: the package-state criteria (4.1 to 4.11, 2.1) became Property 1; the three labor-formula criteria groups (8.1 to 8.11, 8.13) became Property 8; the stale-forecast criteria (10.12 to 10.14) became Property 15; the history-selection criteria (12.2 to 12.9, 15.12, 11.15) became Property 17. The reconnect, duplicate-event, and recovery criteria of Requirement 27 were merged into Property 31, and the interpolation criteria into Property 30. The zero-defect criteria of Requirement 29 became Property 32. Criteria that are statistical (uniformity of the 1/8 and 1/4 probabilities) or about wording and layout are covered by example tests, not properties. The environment compatibility check (Requirement 19.10 to 19.12, 20.34), port, build, and launch criteria are integration or smoke checks, not properties. Each property below is implemented by one property-based test.

### Property 1: Package conservation and state exclusivity

*For any* valid Realization and *for any* instant boundary of the simulation, every Package ID from 1 to 5,000 is in exactly one of awaiting Inspection, accepted, queued for correction, or in correction service. The four counts sum to 5,000. The processed count equals the number of Packages with release tick at or before the instant. The detected-defect count equals the number of Affected_Packages released by then. At completion, processed and accepted both equal 5,000 and the queue is empty.

**Validates: Requirements 2.1, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 20.2**

### Property 2: Realization ranges and category accounting

*For any* Root_Seed, the drawn Realization has 100 to 200 Affected_Packages with distinct IDs in 1 to 5,000, exactly one category from 1 to 8 per Affected_Package, category totals that sum to the Affected_Package count, and every correction duration between 1,200 and 3,000 ticks (120 to 300 s). Every correction interval in the simulated timeline has length equal to its package's stored duration.

**Validates: Requirements 1.4, 1.5, 1.6, 2.2, 2.3, 2.4, 2.6, 2.7, 3.9, 20.3, 20.4**

### Property 3: Interruption realization structure

*For any* Root_Seed, the Realization has event IDs assigned 1 to k in ascending checkpoint order over the triggered checkpoints from {1,000, 2,000, 3,000, 4,000}. Each duration lies within the range of its type (jam 300 to 720 s, scanner 180 to 480 s, stoppage 480 to 900 s, slowdown 600 to 1,200 s). Interruption counts are held apart from the Affected_Package count.

**Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.13, 6.14, 23.9**

### Property 4: Stream independence

*For any* Root_Seed, the equipment sub-realization is identical whether it is drawn alone or together with the defect, category, and duration streams, and the defect sub-realization does not change when the equipment stream is consumed first.

**Validates: Requirements 5.1**

### Property 5: Replay determinism

*For any* Root_Seed, drawing the Realization and simulating twice in the pinned environment produces identical Realizations, identical event logs, and identical summaries. *For any* persisted Run, replaying from the stored Realization alone reproduces the stored summary and event log, with no random value drawn.

**Validates: Requirements 5.3, 24.1, 20.10**

### Property 6: Line timing identity and interruption behavior

*For any* default-range Realization with no Test_Configuration overrides, `T_line = 240,000 ticks + total Full_Stop ticks + Equivalent_Slowdown_Loss ticks` (400 minutes plus the delays). No release falls strictly inside a Full_Stop interval. Each interruption starts at the release tick of its checkpoint Package. During a Production_Slowdown, consecutive releases are 96 ticks apart while the slowdown covers the full interval, and the total delay of a slowdown equals half its duration. Release ticks are strictly increasing, and all values are integers.

**Validates: Requirements 6.7, 6.8, 6.9, 6.10, 6.15, 6.16, 6.17, 20.6, 23.11**

### Property 7: FIFO assignment and worker concurrency

*For any* Realization (including Test_Configurations with zero Affected_Packages) and *for any* worker count `r` from 1 to `max(Affected_Package count, 1)`, corrections start in queue order (arrival, then Package ID). Each Package is assigned the lowest-ID idle worker. No worker has overlapping intervals. Each start equals the later of the Package's arrival and the worker's availability, each finish equals start plus duration, and `T_finish` equals the later of the final release and the last finish (the final release alone when no corrections exist). No worker is idle while the queue is non-empty (work-conserving). The result equals an independent reference implementation of the schedule.

**Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 6.11, 20.5, 23.7, 23.8**

### Property 8: Labor and performance metric reconciliation

*For any* Realization and *for any* `r`, every measure of Requirement 8 equals an independent reconciliation computed by summing per-worker assigned and busy intervals and counting accepted Packages up to and including tick 288,000 (not by using the production formulas). Labor values are reconciled in employee-hours as interval ticks divided by 36,000. Idle time equals assigned time minus `L`, and utilization lies in the interval 0 to 1 (or is 0 with the empty-schedule flag when `L = 0`).

**Validates: Requirements 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11, 8.13, 20.7, 20.32**

### Property 9: Same-instant ordering is deterministic and mode-independent

*For any* Realization (including Test_Configurations that force simultaneous events), the event log is sorted by `(time, phase, tie-break key)` with phases (a) to (d) as defined. Running the engine to completion, and stopping at an arbitrary instant, serializing the state, and resuming, produce identical event logs and totals.

**Validates: Requirements 23.1, 23.2, 23.3, 23.4, 23.5, 23.6, 23.7, 23.8, 23.10, 6.18, 11.12, 20.25**

### Property 10: Staffing minimality, feasibility, and monotonicity

*For any* Test_Configuration or normal Realization, `T_finish(r)` is non-increasing in `r`. The analysis reports `line_overrun` if and only if `T_line > 288,000` ticks. Otherwise it reports `late_arrival` if and only if some Affected_Package has `arrival + duration > 288,000` ticks (a sum equal to 288,000 is not late), and lists every such package. If neither constraint holds, the reported `r_min` satisfies `T_finish(r_min) <= 288,000`, and `T_finish(r_min - 1) > 288,000` when `r_min > 1`. Additional employees equal `r_min - 1`. No sufficient staff count is reported when a constraint applies. The capacity reference equals `ceil(L / 288,000)` with `L` in ticks, and is reported as not the staffing result.

**Validates: Requirements 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.15, 20.8, 20.9**

### Property 11: What-if and replay reuse the original realization

*For any* completed Run and *for any* `r`, the what-if schedule uses exactly the stored arrivals, categories, durations, and interruptions. A tripwire that fails on any random-number call does not fire. The Run's own `r = 1` what-if result equals its stored summary.

**Validates: Requirements 5.4, 24.1, 20.11**

### Property 12: Replay and what-if isolation from production history

*For any* database state and *for any* sequence of replay and what-if operations, the `run`, `run_summary`, `plan`, `forecast`, and `forecast_value` tables are unchanged. The eligible History_Window, training data, and evaluation set are identical before and after.

**Validates: Requirements 12.9, 24.2, 24.3, 24.4, 24.5, 20.26**

### Property 13: Run state machine

*For any* sequence of operations (plan, start, pause, resume, cancel, complete, fail, recover), the resulting state sequence uses only the allowed transitions. Terminal states never change. Every disallowed request is rejected and leaves the state unchanged. A paused Run remains in the Active_Run slot, and at most one Run is ever `running` or `paused`.

**Validates: Requirements 11.1, 11.2, 11.3, 11.4, 11.5, 11.9, 10.15, 20.20, 20.21**

### Property 14: Idempotent start and completion

*For any* number of repeated or concurrent (second-tab) start requests for the same planned Run, exactly one Run reaches `running`, and no other Run is created. *For any* number of repeated completion requests, exactly one `run_summary` row and one `completion_seq` exist.

**Validates: Requirements 11.13, 11.14, 10.13**

### Property 15: Stale forecast rejection at start

*For any* change to the configuration fingerprint, the selected History_Window length, or the ordered eligible history Run IDs made between plan commit and start, a start request on the still-`planned` Run is rejected with `STALE_FORECAST`, no realization rows exist, and the Run stays `planned`. This includes the completion of any Comparable_Run, interactive or generated. *For any* start where all three are unchanged, the start succeeds. A start request on a Run that is no longer `planned` is rejected with `ALREADY_STARTED` before the fingerprint is examined. Edits of Planner target values do not change the fingerprint.

**Validates: Requirements 10.12, 10.13, 10.14, 10.16, 11.13, 20.24**

### Property 16: Forecast commit precedes realization

*For any* Run that has realization rows, a Plan and both forecast records (available or with an unavailable reason) exist for it with `commit_seq` smaller than the Run's `started_seq`. *For any* injected failure during plan creation or completion, either all rows of that transaction exist or none do.

**Validates: Requirements 10.4, 10.5, 10.6, 10.7, 10.9, 10.10, 11.20, 20.13**

### Property 17: Comparable history selection

*For any* set of Runs with mixed states, configurations, engine major versions, staffing, and origins, the selected History_Window is exactly the latest `min(N, M)` completed Comparable_Runs, ordered by completion, where `M` is the number of eligible Runs. Running, paused, planned, cancelled, and failed Runs, replays, and what-ifs are excluded, and a Run is not eligible before its completion commit.

**Validates: Requirements 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 11.15, 15.12**

### Property 18: Training set and scaling use only the window

*For any* list of `m >= 2` Comparable_Run summaries, the Forecaster builds exactly `m - 1` examples from consecutive pairs. The fitted scaler statistics equal those computed from the window's examples alone. Changing any data outside the window, including the Target_Run's outcome, leaves the scaler, model parameters, and predictions unchanged. The forecast input is the most recent run's vector.

**Validates: Requirements 13.3, 13.4, 13.5, 13.6, 13.7, 20.14**

### Property 19: Baseline equals the window mean

*For any* non-empty list of run summaries, each outcome of the Baseline_Forecast equals the arithmetic mean of that outcome over the window, before bounds.

**Validates: Requirements 14.1**

### Property 20: Bounds are applied equally and recorded

*For any* raw prediction vector from either method and *for any* correction worker count `r >= 1`, the adjusted vector satisfies: defects within 100 to 200; correction effort `E` within `2n` to `5n` minutes; full-stop and slowdown minutes at least 0; their sum at most 60 minutes with equal proportional scaling; and, with `predicted_line_finish = 400 + F + S` minutes, finish `C` between `minimum_finish = max(predicted_line_finish, E / r)` and `maximum_finish = predicted_line_finish + E`, where `minimum_finish <= maximum_finish`. Applying the bounds twice gives the same result. An adjustment record (outcome, rule, before, after) exists for an outcome if and only if its value changed. Raw values are preserved, and the same function and the same `r` are applied to both methods. In particular, for `r = 1`, `E = 600`, and raw `C = 400`, the adjusted `C` is at least 600.

**Validates: Requirements 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8, 14.9, 14.10, 14.12, 14.13, 14.15, 14.17, 20.29**

### Property 21: Category forecast preserves total and shares

*For any* window of runs and adjusted defect forecast, the category forecasts are non-negative, sum to the adjusted defect forecast, and each equals the adjusted total times the window's observed category share.

**Validates: Requirements 14.12**

### Property 22: Saved predictions are immutable

*For any* forecast already archived, adding Runs, retraining, or completing the Target_Run leaves every stored raw value, adjusted value, scaling value, and training ID unchanged, and a direct update attempt is rejected.

**Validates: Requirements 15.1, 15.2**

### Property 23: Evaluation arithmetic and shared targets

*For any* set of Runs with archived forecasts, the scored set contains exactly the completed Target_Runs for which both methods were available and saved before execution. Both methods are scored on the identical ID set. For each outcome, signed error equals actual minus adjusted prediction, MAE and RMSE equal independent computations, and `n_scored` is correct. The report is well-formed whichever method has the lower error. The walk-forward evaluation for run `i` uses only runs before `i` and writes nothing to the archive.

**Validates: Requirements 15.3, 15.4, 15.5, 15.6, 15.7, 15.8, 15.9, 20.27**

### Property 24: Persistence and serialization round trip

*For any* valid Realization, summary, forecast record, and Run metadata (Root_Seed, generator details, configuration, Engine_Version), writing then reading returns an equal value. `seconds_to_ticks` followed by `ticks_to_seconds` is the identity for whole-second values, and `minutes_to_ticks` followed by `ticks_to_minutes` is the identity for whole-tick values.

**Validates: Requirements 5.2, 7.8, 7.9, 15.1, 11.19**

### Property 25: Pause, cancel, and crash recovery preserve outcome

*For any* pause, cancel, or simulated unexpected shutdown at any committed point, the Realization hash is unchanged. A recovered Run is `paused` at its last committed `clock_ticks` with an incremented `recovery_epoch`, or `failed` with a reason if the stored data is inconsistent. A cancelled Run keeps its last committed progress and cannot resume. Resuming a paused or recovered Run yields the same completed summary as an uninterrupted Run.

**Validates: Requirements 11.6, 11.7, 11.8, 11.10, 11.11, 11.12, 20.12, 20.22, 20.23**

### Property 26: Reveal-only-elapsed events

*For any* committed clock position and event cursor, and any `after` cursor, the events API and the SSE stream return only events with `time_ticks` not greater than the committed clock, `seq` not greater than the committed cursor, and `seq` greater than `after` (or than the `Last-Event-ID` sequence number). Concatenating the responses of any reconnection pattern, with duplicates removed by `seq`, equals the event log prefix up to the committed cursor. No message is published before the transaction that commits its position. No summary values are returned before completion.

**Validates: Requirements 11.16, 11.17, 17.11, 27.1, 27.4**

### Property 27: Playback invariance and counter fold

*For any* sequence of playback-speed changes, pauses, resumes, reconnections, resizes, and an optional immediate finish, the final totals equal those of an uninterrupted run. *For any* committed clock position, folding the revealed events yields the Backend snapshot counters (processed, accepted, queue, per-category counts, interruption count), and `deriveScene` returns at most the maximum number of moving Packages while counters still count all Packages. After an immediate finish, the committed position is `T_finish`, the displayed time equals `T_finish`, and the counters equal the Backend totals.

**Validates: Requirements 17.3, 17.6, 17.7, 17.8, 17.10, 17.11, 17.12, 17.13, 20.15, 27.6**

### Property 28: Unit conversions and no inline conversion literals

*For any* integer tick count `t`, `ticks_to_seconds(t) = t / 10`, `ticks_to_minutes(t) = t / 600`, and `ticks_to_employee_hours(t) = t / 36,000`, all exactly (as `Fraction`). *For any* whole number of seconds `s`, `ticks_to_seconds(seconds_to_ticks(s)) = s`, and *for any* whole number of minutes `m`, `ticks_to_minutes(minutes_to_ticks(m)) = m`. `SHIFT_TICKS = 288,000` equals 8 hours, 480 minutes, and 28,800 seconds, and `IDEAL_LINE_TICKS = 240,000` equals 400 minutes. *For any* source file under `backend/ghostshift` other than `engine/units.py` and *for any* file under `frontend/src` other than `units.ts`, the file contains no numeric literal 3600, 36000, 28800, 288000, or 240000, and no arithmetic use of the literals 60, 600, or 10 as a unit conversion factor. *For any* number of line operators `k` and any tick count `t`, modeled assigned line labor is `k * t / 36,000` employee-hours, which equals 13.333333 for `k = 2` and `t = 240,000`.

**Validates: Requirements 26.1, 26.2, 26.3, 26.4, 26.5, 26.6, 26.7, 20.28, 7.8**

### Property 29: Plan freeze and atomic rejection

*For any* sequence of target edits, basis edits, and a start request, in any interleaving including concurrent execution on separate connections, every edit that commits before the start commits is recorded in `plan_change` and reflected in the Plan at the moment of start, and every edit that is processed after the start commits is rejected with `PLAN_FROZEN`. After the start, *for any* number of further edit attempts, `initial_target_values_json`, `initial_basis`, `target_values_json`, `basis`, all forecast rows, and all `plan_change` rows are byte-for-byte equal to their values immediately after the start, and a rejected edit leaves no partial row. *For any* edit attempted while the Run is `planned`, the edit is accepted and appended to the audit history. Direct SQL updates of a frozen Plan fail through the database triggers.

**Validates: Requirements 10.3, 10.11, 28.1, 28.2, 28.3, 20.30**

### Property 30: Buffered interpolation bounds

*For any* sequence of committed samples (with non-decreasing `sample_id`, `clock_ticks`, and `event_cursor`, arbitrary arrival times and delays, and any playback speeds) and *for any* wall-clock time `w` at which the displayed time is evaluated, the displayed time `d(w)` satisfies: `d(w) <= latest.clock_ticks`; `d` is non-decreasing in `w` within an epoch; when `w - D` is before the first sample, `d` equals the first sample's clock; between `prev` and `next` it equals `min(next.clock_ticks, prev.clock_ticks + prev.speed * BASE_RATE * (w - D - w_prev))`; while the Run is `paused`, `d` equals the committed pause position and does not change; and no event with `time_ticks` greater than the latest committed clock is ever counted, drawn, or held.

**Validates: Requirements 27.1, 27.5, 17.12, 17.10**

### Property 31: Snapshot reconciliation and duplicate suppression

*For any* client state (event log, counters, displayed time) reached through any sequence of received events, duplicates, drops, reconnects, and recoveries, and *for any* authoritative Playback_Snapshot `S`, reconciliation yields a client state whose counters equal `S.counters` at `S.clock_ticks` and `S.event_cursor`, with a last sequence number equal to `S.event_cursor`, whether `S` is later than, equal to, or earlier than what the client previously displayed. When `S.epoch` differs from the client's epoch, or `S.event_cursor` is below the client's last sequence number, or `S.clock_ticks` is below the client's latest committed clock, the client's counters, queue, and animation state are replaced by `S` and are not required to be monotonic. *For any* event whose `seq` is at or below the client's last sequence number in the same epoch, applying it changes no counter. *For any* continuation of events after reconciliation, the client's counters at the end of the Run equal the Backend totals.

**Validates: Requirements 27.2, 27.3, 27.4, 27.6, 17.11, 20.15**

### Property 32: Zero-defect and empty-schedule safety

*For any* interruption-free Test_Configuration with zero Affected_Packages, any `r >= 1`, and any valid line interval, `T_finish = T_line`, correction effort is 0, the correction schedule is empty, the staffing analysis completes without an error and returns `r_min = 1` with 0 additional employees (when `T_line <= 288,000`), correction utilization is reported as 0 with the label "no corrections scheduled", and no division by zero or `min()` or `max()` of an empty sequence is attempted. *For any* ratio whose divisor is `L` or `r * T_finish`, a zero divisor yields 0 with the empty-schedule flag. For the default line interval, `T_finish = T_line = 240,000` ticks.

**Validates: Requirements 29.1, 29.2, 29.3, 29.4, 20.31**

### Property 33: Speed invariance of the published event sequence

*For any* Run and *for any* sequence of speeds from `SPEEDS` (including 500), pauses, resumes, and speed changes applied at arbitrary sample points, the events published through successive committed cursors concatenate to the full event log `1..N` in order with no gap and no duplicate, the final committed position is `T_finish`, the clock never exceeds `T_finish`, each sample advances the clock by the whole ticks accrued as `elapsed wall-seconds x speed x TICKS_PER_SECOND`, and the completed summary, Staffing_Analysis, and realization hash equal those of the same Root_Seed played at speed 1.

**Validates: Requirements 30.1, 30.2, 30.8, 30.9, 17.11, 20.15**

## Error Handling

| Condition | Detection | Response | State effect |
| --- | --- | --- | --- |
| Start with existing Active_Run | Partial unique index and pre-check | 409 `ACTIVE_RUN_EXISTS` with the Active_Run ID | None |
| Start with stale forecast | Fingerprint compare in T2, evaluated only while the Run is `planned` | 409 `STALE_FORECAST`. Frontend shows banner and "Refresh forecast" | Plan reported stale by the derived flag. Run stays `planned` |
| Repeated or second-tab start, or repeated completion | The Run is no longer `planned` (already `running`, `paused`, or `completed`), primary keys | 409 `ALREADY_STARTED`, or the stored summary for completion | No new rows |
| Start on a cancelled or failed Run | State pre-check | 409 `ILLEGAL_TRANSITION` | Unchanged |
| Target or basis edit after the Run started | State check inside the edit transaction, plus triggers | 409 `PLAN_FROZEN`. Frontend shows the frozen Plan | Unchanged (atomic). No audit row |
| Client cursor ahead of the server | `after` or `Last-Event-ID` greater than `event_cursor`, or epoch mismatch | 409 `CURSOR_AHEAD` with the snapshot, or an SSE `reset` message | Client rolls back to the snapshot |
| SSE gap or duplicate event | Client sees `seq` not equal to last + 1, or `seq` at or below last | Client ignores duplicates and repairs gaps with `events?after=` | None |
| Empty correction schedule (`L = 0`) | `safe_ratio` | Utilization 0 with label "no corrections scheduled" | None |
| Frontend build missing at launch | `frontend/dist/index.html` absent | Message: run one-time setup `npm ci` then `npm run build` in `frontend`. Exit code 2 | None |
| Launcher not run with the project interpreter | `sys.executable` is not `.venv\Scripts\python.exe` | Message with the exact command. Exit code 2 | None |
| Illegal transition | Service check and trigger | 409 `ILLEGAL_TRANSITION` | Unchanged |
| Neural fit fails or does not converge | Exception or captured warning | Forecast stored `unavailable` (with error) or `available` with warning text. Frontend shows the text | Baseline unaffected |
| Fewer than 5 eligible runs | Count | Neural `unavailable: insufficient_history`. Baseline available from 1 run | None |
| No eligible history | Count 0 | Both `unavailable`. Plan can still use entered values | None |
| Database write interrupted | SQLite rollback | 500 `PERSISTENCE_ERROR`. Atomic transactions leave no partial rows | Unchanged |
| Realization inconsistent at recovery | Hash and row-count check | Run set to `failed` with `failure_reason` | `failed` |
| Unexpected engine or clock exception | Caught in RunClock | Run set to `failed` with reason. Clock task stops | `failed` |
| Summary requested before completion | State check | 409 `RUN_NOT_COMPLETED` | None |
| Port in use at launch | Bind test before server start | Message: "Port 8765 is already in use. Close the program using it, or set GHOSTSHIFT_PORT to a free port and run again." (names the actual port). Exit code 2 | None |
| Database file locked by another process | `sqlite3.OperationalError` after busy timeout | Launcher message naming the data path | None |
| Browser disconnects | SSE closes | Run continues. Reconnect sends `Last-Event-ID` and the client fetches the snapshot to reconcile | None |
| Recovery point earlier than the displayed position | Epoch change, or snapshot cursor or clock below the client's | Client replaces counters, queue, and animation state with the snapshot (not monotonic) | None on the server |
| Unknown request fields | Pydantic `extra="forbid"` | 422 | None |

Technical failures use the word "failed" only for `Run_State` (Requirement 16.12). User-facing text for API errors avoids the word for defects.

## Testing Strategy

### Approach

Both unit and property tests are used. Property tests cover the 32 properties above. Example tests cover specific fixtures, wording, layout, launch, and statistical sanity checks. Test order follows the directive: hand-calculated fixtures first, then seeded and property tests, then entry-point checks (Requirement 20.1).

PBT applies to the engine, forecaster arithmetic, state machine, and persistence logic (pure or in-memory logic). PBT does not apply to rendering, layout, fonts, hooks, launch, or the SQLite or scikit-learn libraries themselves. Those use example, snapshot, and integration tests.

### Tools

| Area | Tool |
| --- | --- |
| Backend unit and integration | `pytest`, always run as `.venv\Scripts\python.exe -m pytest` (the project interpreter, DDR-1) |
| Property-based (Python) | `hypothesis`, with `max_examples=100` or more, `deadline=None` |
| Lint-style source scans | `pytest` tests under `backend/tests/lint/` that parse source with `ast` (and a regular expression for `frontend/src`) |
| Property-based (TypeScript) | `fast-check`, `numRuns >= 100` |
| Frontend unit | `vitest`, React Testing Library |
| End to end, viewport, offline fonts | Playwright (Chromium) |
| License and lock checks | `pip-licenses`, `license-checker`, `scripts/verify_locks.py` |

Properties are not implemented from scratch. Each property test has a comment `Feature: ghostshift-production-intelligence, Property N: <title>` and implements exactly one property. Generators produce Realizations by seed for normal cases and use `testkit.build_fixture` strategies for out-of-range cases (long stops, large line intervals, many simultaneous arrivals).

### Hand-calculated fixtures (Requirement 20.1)

All times in this table are integer ticks (10 ticks per second, 600 ticks per minute, 36,000 ticks per employee-hour). Seconds and minutes appear in parentheses only as a cross-check. Package `k` is released at tick `48 k` without interruptions (`k = 1` at tick 48, which is 4.8 s). Expected values are hand-calculated and typed into the fixture files as literals, independent of the production formulas. Fixture setup uses `minutes_to_ticks` and `seconds_to_ticks` instead of inline conversion factors.

| ID | Fixture | Hand-calculated expectation |
| --- | --- | --- |
| F1 | No defects, no interruptions, `r = 1` (zero-defect fixture, Requirement 29) | `T_line = T_finish = 240,000` (400 min). `L = 0`, correction effort 0. Availability 1, schedule efficiency `240,000 / 240,000 = 1`. Staffing: `r_min = 1`, 0 additional employees, capacity reference 0. Correction utilization 0 with label "no corrections scheduled". No exception from an empty schedule |
| F2 | Defects at packages 10, 11, 12 with durations 1,200, 3,000, 1,500 (120, 300, 150 s) | Releases 480, 528, 576. `r=1`: starts 480, 1,680, 4,680. Finishes 1,680, 4,680, 6,180. `L = 5,700`. `r=2`: package 10 on worker 1 from 480 to 1,680. Package 11 on worker 2 from 528 to 3,528. Package 12 on worker 1 from 1,680 to 3,180 |
| F3 | Defects at packages 1 and 26, duration of package 1 = 1,200, `r = 1` | Package 1 releases at 48 and finishes at 1,248. Package 26 releases at `48 × 26 = 1,248`, the same instant. Phase (a) frees the worker. Phase (b) queues package 26. Phase (d) starts it at 1,248 |
| F4 | Conveyor_Jam of 3,000 ticks (300 s) after package 1,000 | Package 1,000 at 48,000. Package 1,001 at `48,000 + 3,000 + 48 = 51,048`. `T_line = 243,000` (405 min) |
| F5 | Production_Slowdown of 6,000 ticks (600 s) after package 2,000 | See the worked example: 62 releases at 96-tick spacing, the next release 24 ticks after the slowdown end. `T_line = 243,000` (loss 3,000 ticks) |
| F6 | Production_Slowdown of 12,000 ticks (1,200 s) after package 2,000 | 125 packages released at 96-tick spacing. The 125th release coincides with the slowdown end at `T0 + 12,000`. Phase (a) ends the slowdown, then phase (b) processes the release. `T_line = 246,000` (410 min) |
| F7 | Test_Configuration: two correction completions at the same instant on workers 1 and 2 (for example packages 10 and 11 with durations chosen so that both end at tick 4,000) | Completions are processed in worker ID order 1 then 2 |
| F8 | Test_Configuration: `line_interval_ticks = 56`, defects at packages 4,998, 4,999, 5,000, each 3,000 ticks, no interruptions (the late-arrival aggregate-capacity fixture) | Releases 279,888, 279,944, 280,000. `T_line = 280,000 <= 288,000`. `L = 9,000`, `ceil(9,000 / 288,000) = 1`. No package is late (`280,000 + 3,000 = 283,000 <= 288,000`). `r = 1`: finishes 282,888, 285,888, 288,888, so `T_finish = 288,888 > 288,000`. `r = 2`: package 4,998 on worker 1 ends 282,888, package 4,999 on worker 2 ends 282,944, package 5,000 on worker 1 from 282,888 to 285,888, so `T_finish = 285,888 <= 288,000`. `r_min = 2`, 1 additional employee. The capacity reference 1 is misleading |
| F9 | Test_Configuration: `line_interval_ticks = 58` | `T_line = 5,000 × 58 = 290,000 > 288,000`. `line_overrun` reported, no staff count shown as sufficient |
| F10 | Test_Configuration: `line_interval_ticks = 57`, one defect at package 5,000 with duration 3,300 ticks (outside the production range, allowed by `build_fixture`) | Release at 285,000, `285,000 + 3,300 = 288,300 > 288,000`. `late_arrival` reported with package 5,000, regardless of `r` |
| F10b | Same as F10 with duration 3,000 | `285,000 + 3,000 = 288,000`, which is not greater than 288,000, so no `late_arrival`. `r = 1` gives `T_finish = 288,000`, so `r_min = 1`. The acceptance at exactly tick 288,000 is counted: `accepted(288,000) = 5,000` and shift throughput `5,000 / 8 = 625` packages per hour (Requirement 8.7, 20.32) |
| F11 | F2 with `r=1`, no interruptions | `T_line = 240,000`, `T_finish = 240,000`. Line labor `2 × 240,000 / 36,000 = 13.333333` employee-hours. Correction labor `1 × 240,000 / 36,000 = 6.666667`. Correction effort `5,700 / 36,000 = 0.158333`. Idle `(240,000 − 5,700) / 36,000 = 6.508333`. Utilization `5,700 / 240,000 = 0.02375` |
| F12 | Metric arithmetic: forecasts `[10, 20]` vs actuals `[12, 17]` | Errors `+2, −3`. MAE `2.5`. RMSE `sqrt((4+9)/2) = 2.5495` |
| F13 | Unit conversions | 10 ticks = 1 s. 600 ticks = 1 minute. 36,000 ticks = 1 employee-hour. 288,000 ticks = 28,800 s = 480 min = 8 h. 240,000 ticks = 24,000 s = 400 min. History `E` for `L = 5,700` ticks is `5,700 / 600 = 9.5` minutes. `F = 3,000 / 600 = 5` minutes for a 3,000-tick full stop. `S = 3,000 / 600 = 5` minutes for the F5 slowdown. `C = 243,000 / 600 = 405` minutes for F4 |
| F14 | 400-minute line run, two Line_Operators (Requirement 26.6) | Modeled assigned line labor `2 × 240,000 / 36,000 = 13.333333` employee-hours (to 6 decimals) |
| F15 | Finish bound: `r = 1`, `n = 150`, `E = 600` minutes, `F = S = 0`, raw `C = 400` minutes, for both methods | `predicted_line_finish = 400`, `minimum_finish = max(400, 600 / 1) = 600`, `maximum_finish = 400 + 600 = 1,000`. Adjusted `C = 600` (at least 600). Raw 400 and the reason "below minimum_finish" are stored. A second case: `r = 3`, `E = 600`: `minimum_finish = max(400, 200) = 400`, so raw 400 is unchanged and no adjustment record is created. A third case: raw `C = 1,200` with `r = 1`: adjusted `C = 1,000`, reason "above maximum_finish" |
| F16 | Plan freeze race: edit target at the same time as start | Either the edit commits first and appears in the frozen targets and audit history, or the start commits first and the edit returns 409 `PLAN_FROZEN` with no audit row. No other outcome occurs |

All values for F7 are fixed during task execution by choosing the two durations and recomputing by hand, then recorded in the fixture file with the derivation. F8 to F10b are fully specified above and are copied into the fixture files with their derivations.

### Persistence and service tests (Requirements 20.12 to 20.24)

- **Fault injection.** A wrapper connection raises after N statements inside T1, T2, and T3. Tests assert all-or-nothing (Property 16).
- **Crash simulation.** Close the database without the shutdown path at random commit points, reopen, run recovery, resume, and compare with an uninterrupted Run (Property 25).
- **Second tab.** Two threads with separate connections issue `start` concurrently, and one is preceded by a history change. Exactly one outcome per rule (Properties 14, 15).
- **State machine.** A Hypothesis `RuleBasedStateMachine` issues random operations against a model of the transition table (Property 13).
- **Trigger tests.** Direct `UPDATE` and `DELETE` on immutable tables fail. Direct `UPDATE plan` and `INSERT INTO plan_change` for a plan whose Run is not `planned` fail with `PLAN_FROZEN`.
- **Plan freeze (Property 29, F16).** (1) Edit while `planned` succeeds and appends a `plan_change` row. (2) After start, an edit request returns 409 `PLAN_FROZEN`, and a snapshot of `plan`, `plan_change`, `forecast`, `forecast_value`, and `forecast_category` is byte-equal to the snapshot taken right after start. (3) Race: two threads with separate connections, released by a barrier, issue an edit and a start. Over many repetitions with random delays, every outcome is "edit then start" (edit present in the frozen targets) or "start then edit rejected". (4) A fault injected inside the edit transaction leaves no partial row.
- **Start preconditions.** A start on a Run in `running`, `paused`, or `completed` returns `ALREADY_STARTED` even when the fingerprint is also stale. A start on a `planned` Run with a changed fingerprint returns `STALE_FORECAST`. Completing a generated Comparable_Run changes the eligible IDs and makes an older plan stale.
- **Generated history.** A Run produced by `generate_production_history.py` (origin `generated`) enters the History_Window, `used_count` equals the number of Runs actually used (including when fewer than the selected N), and its forecasts are scored in the evaluation.
- **Playback API.** Snapshot and events endpoints return nothing beyond the committed cursor. SSE tests cover `Last-Event-ID` resume (same epoch), `reset` on an epoch mismatch, `reset` when the client cursor is ahead of the server, and that no message is sent before its sample's transaction commits.

### Unit and lint tests (Requirement 26, DDR-8)

- **Conversion tests.** F13 and F14 values, plus Property 28.
- **No inline conversion literals (lint-style).** `backend/tests/lint/test_no_inline_units.py` parses every `.py` file under `backend/ghostshift` except `engine/units.py` with `ast`. It fails on a numeric constant equal to 3600, 36000, 28800, 288000, or 240000, and on a `BinOp` with operator `*`, `/`, or `//` where one operand is the constant 60, 600, or 10 (a conversion factor). Distribution ranges such as `(600, 1200)` for slowdown seconds sit in `engine/config.py` as range tuples, not in arithmetic, so they are not flagged. A matching test scans `frontend/src` (except `units.ts`) with a regular expression for the same literals. The test lists any offending file and line.
- **Float scan.** `ghostshift/engine` contains no float literals or `float(` calls outside `units.py` (the `ticks_to_minutes_float` boundary) and display formatting.

### Zero-defect tests (Requirement 29, Property 32)

F1 is run through `simulate`, `metrics`, and `staffing_analysis` with `r = 1` and `r = 3`. Assertions: `T_finish == T_line == 240,000`, `L == 0`, correction effort 0, `r_min == 1`, 0 additional employees, utilization 0 with `empty_schedule == True` and label "no corrections scheduled", and no exception. A Hypothesis test varies `r`, `line_interval_ticks`, and interruption presence (none) for zero-defect fixtures. The Frontend component test renders the label.

### Compatibility check test (Requirement 20.34, 19.10 to 19.12)

`scripts/check_compat.py` creates an isolated environment, installs the actual selected dependencies, runs the commands listed in DDR-1, and writes `docs/compatibility-report.md`. An integration test runs the script in a temporary copy of the project and asserts that the report exists, lists each command with exit code and error text, and contains a "Result" line. The test is marked slow and runs during environment setup. It is pending verification until executed.

### Forecaster tests

- Hand fixtures for scaler statistics and for bounds (including F15 for both methods, with raw values and adjustment reasons preserved), with the F12 metric fixture.
- `HistorySummary` conversion test: F13 values `E = 9.5`, `F = 5`, `S = 5`, `C = 405` minutes from tick values via `ticks_to_minutes_float`.
- Evaluation test: bounded errors are the primary result, and the raw-basis table is computed from `raw_value` over the same Target_Run IDs.
- A forced non-convergence case (`max_iter=1`, test only) shows the warning is stored and displayed.
- An `MLPRegressor` parameter example test verifies Requirement 13.2 values.
- A walk-forward example shows retraining at each step and no write to `forecast`.

### Frontend tests

- Vitest and fast-check for `countersFold`, `deriveScene`, `interpolation.ts`, `reconcile.ts`, the clock reducer, and the playback invariance property (Properties 27, 30, 31). A fake wall clock and a scripted fake server drive the tests, so no real timers run.
- **Playback and recovery tests (Requirement 27.6, 20.15).**
  - *Counters:* for random committed positions, the fold of revealed events equals the Backend snapshot counters, and the four package states sum to 5,000.
  - *Duplicate events:* replaying any prefix or window of events, in any order, changes no counter and leaves the last sequence number unchanged.
  - *Interpolation:* displayed time never exceeds the latest committed clock, never decreases within an epoch, equals `min(next.clock, prev.clock + speed × BASE_RATE × (w − D − w_prev))` between samples, and no event beyond the committed cursor is revealed, under random sample jitter and speed changes.
  - *Pause and resume:* on pause, displayed time reaches the committed pause position and then holds. After resume, the display holds until a later sample arrives. Final totals equal an uninterrupted run.
  - *Immediate finish:* after `/finish`, the displayed time equals `T_finish` and the counters equal the Backend summary totals.
  - *Reconnect:* dropping the stream at a random point and resuming with `Last-Event-ID` gives the same event log as an uninterrupted stream, with no gap and no double counting.
  - *Recovery earlier than displayed:* the test displays up to a clock `c1`, then the server restarts from a committed position `c0 < c1` with an incremented epoch. The client receives `reset`, replaces its counters, queue, and animation state with the snapshot at `c0` (counters decrease), and then reaches the same final totals as an uninterrupted run.
- **Units.** A golden-vector file generated from `ghostshift.engine.units` (for example ticks 600, 36,000, 240,000, 288,000 and their converted values) is read by both pytest and vitest. `units.ts` must reproduce every value.
- Component tests: Start disabled while an Active_Run exists, stale banner, "modeled assigned employee-hours" labels, variance wording, chart tables, "affected packages" wording, unavailable forecast state, small-sample notice.
- Playwright: viewports (DDR-6), reduced-motion preference, immediate finish totals equal Backend totals, reload during a run, and offline font rendering (DDR-5).

### Platform and launch checks

These are not executed yet and are **pending verification**.

| Check | Command | Status |
| --- | --- | --- |
| Runtime and dependency compatibility (first setup task) | `.venv\Scripts\python.exe scripts\check_compat.py` (steps listed in DDR-1) | Pending verification. Result recorded in `docs/compatibility-report.md` |
| Project interpreter is the one used everywhere | `.venv\Scripts\python.exe -c "import sys; print(sys.executable)"` prints the project `.venv` path, and the launcher refuses to start under another interpreter | Pending verification |
| Fresh Windows setup, launch, browser opens, history persists after restart | `scripts/verify_fresh_setup.ps1` (to be written in the tasks phase) on a clean user profile. Setup runs `npm ci` and `npm run build` once, then `python app.py` runs with no build | Pending verification |
| Frontend build missing message | Rename `frontend\dist`, run `.venv\Scripts\python.exe app.py`, expect the one-time setup message and exit code 2 | Pending verification |
| Port conflict message | Start a listener on port 8765, then run `.venv\Scripts\python.exe app.py` and expect the message naming 8765 | Pending verification |
| Locks reproduce | `.venv\Scripts\python.exe scripts\verify_locks.py` | Pending verification |
| Hooks fire | Save a file under `backend/ghostshift/engine/` and observe the hook output. Check that the hook command resolves `.venv\Scripts\python.exe` from the hook's working directory | Pending verification |

The verification report lists exact commands, test counts, failures found, corrections made, and remaining limitations (Requirement 20.18), and marks every unexecuted check as pending (20.19).

## Design Decision Records

Each record gives a concrete choice and its verification method (Requirement 25.1). The list is DDR-1 to DDR-19 and every reference in this document points to one of them:

| Record | Topic |
| --- | --- |
| DDR-1 | Supported runtimes and the early compatibility check, selected project interpreter |
| DDR-2 | Dependency locks |
| DDR-3 | Supported replay environment and random streams |
| DDR-4 | Hook configuration |
| DDR-5 | Font bundling |
| DDR-6 | Viewport targets |
| DDR-7 | Project license |
| DDR-8 | Simulated time representation and unit conversions |
| DDR-9 | Progress commit interval |
| DDR-10 | Test_Configuration interface |
| DDR-11 | Launcher, port, build timing, and data location |
| DDR-12 | Steering files |
| DDR-13 | Playback publication, buffered interpolation, and reconciliation |
| DDR-14 | Plan freeze |
| DDR-15 | Completion-time forecast bound |
| DDR-16 | Comparable history, forecast refresh, and evaluation basis |
| DDR-17 | Playback speed set, Demo preset, sample cadence, and warehouse presentation (Clarification 21) |
| DDR-18 | Workspace archive, fresh start, and restore (Clarification 22) |
| DDR-19 | Combined Warehouse page and How-to-use guide (Clarification 23) |

Records DDR-1 to DDR-3 settle OD-11 and OD-12. DDR-4 settles OD-13. DDR-5 settles OD-14. DDR-6 settles OD-15. DDR-7 settles OD-10. DDR-8, DDR-9, and DDR-10 satisfy Requirement 25.8 to 25.10. DDR-11 to DDR-16 record the choices of Clarifications 13 to 19. DDR-17 records the Owner amendment of Clarification 21. DDR-18 records Clarification 22.

### DDR-1: Supported runtime versions, early compatibility check, and project interpreter (Requirements 19.10 to 19.12, 25.2, OD-11, Clarification 18)

- **Choice.** The starting runtimes are the ones installed on the Owner's machine: **Python 3.14.x** (3.14.6 observed) and **Node.js 25.x** (v25.6.0 observed, npm 11.8.0), on Windows with CPython from python.org. They are not replaced by a pinned older series in advance. The earlier proposal to pin Python 3.12 and Node 22 as the primary choice is withdrawn. NumPy, scikit-learn, and every other package are the newest releases that install and pass the check below, then pinned in the lock files (DDR-2). `requires-python` and `engines` are set to the verified series only after the check passes.
- **Early setup task (the first implementation task, before any application code).** Run `scripts/check_compat.py` (or the equivalent commands) in an isolated project environment with the actual selected dependencies. All Python commands use the project interpreter `.venv\Scripts\python.exe`. Node packages install into the project's local `frontend\node_modules`. Nothing is installed globally.

  | Step | Command | Pass condition |
  | --- | --- | --- |
  | 1 | `python --version`, `node --version`, `npm --version` | Versions are recorded |
  | 2 | `python -m venv .venv` | `.venv\Scripts\python.exe` exists |
  | 3 | `.venv\Scripts\python.exe -m pip install --upgrade pip` | Exit code 0 |
  | 4 | `.venv\Scripts\python.exe -m pip install --only-binary=:all: numpy scikit-learn scipy` | Exit code 0. A requirement to compile from source is a recorded failure |
  | 5 | `.venv\Scripts\python.exe -m pip install fastapi uvicorn pydantic pytest hypothesis httpx pip-tools pip-licenses` | Exit code 0 |
  | 6 | `.venv\Scripts\python.exe -c "import numpy, sklearn, fastapi, uvicorn, hypothesis; from sklearn.neural_network import MLPRegressor; print(numpy.__version__, sklearn.__version__)"` | Exit code 0 and the versions printed |
  | 7 | A smoke script that fits `MLPRegressor(hidden_layer_sizes=(4,), activation="tanh", solver="lbfgs", alpha=1.0, max_iter=2000, random_state=…)` on a 4-by-3 example, runs `numpy.random.Generator(PCG64(SeedSequence(1).spawn(4)[0]))`, starts `uvicorn` on a test app, and runs one `hypothesis` test | Exit code 0 |
  | 8 | `.venv\Scripts\python.exe -m pytest --version` and a one-test run | Exit code 0 |
  | 9 | In `frontend`: `npm install` of the selected packages (React, React DOM, React Router, TanStack Query, Recharts, Vite, TypeScript, Vitest, React Testing Library, fast-check, Playwright, `@fontsource/barlow`, `@fontsource/ibm-plex-mono`), then `npm ls` | Exit code 0. Peer-dependency or `engines` warnings are recorded as warnings, not as failures, unless the install exits non-zero |
  | 10 | `npm run build`, `npm test -- --run`, and `npx playwright install chromium` followed by one Playwright smoke test | Exit code 0 |

- **Compatibility report.** `docs/compatibility-report.md` records, for every step: the exact command, exit code, the package and version involved, and the exact error text of each failure or warning. A failure is recorded only with its command and error text. Node 25 being an odd-numbered non-LTS release is noted as information, not as a failure.
- **Decision rule.** If the report contains no failure, Python 3.14.x and Node 25.x are the supported runtimes and the recorded versions are written into the lock files and `docs/VERSIONS.md`. Only if the report records a concrete failure, the design proposes another runtime for **Owner approval** (for example Python 3.12 and Node 22 LTS), citing the recorded command and error. No runtime is switched without that approval.
- **Selected project interpreter.** After step 2, the single interpreter is `.venv\Scripts\python.exe`. It is used for dependency installation (`.venv\Scripts\python.exe -m pip …`), test runs (`.venv\Scripts\python.exe -m pytest …`), scripts, and launch (`.venv\Scripts\python.exe app.py`, equivalent to `python app.py` after `.venv\Scripts\activate`). Hook commands call `.venv\Scripts\python.exe` explicitly (DDR-4). `app.py` checks that `sys.executable` resolves to the project's `.venv\Scripts\python.exe` and otherwise prints the exact command and exits with code 2.
- **Verification (pending verification during environment setup).** Executing `scripts/check_compat.py` produces the report. Test `test_compat_report` (Requirement 20.34) runs the script in an isolated copy. The result block of the report is copied into this record after execution.

### DDR-2: Dependency locks (Requirement 25.3, OD-11)

- **Choice.** Python: direct dependencies in `requirements.in`, compiled with `.venv\Scripts\python.exe -m piptools compile --generate-hashes` into `requirements.lock.txt`, installed with `.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock.txt`. Frontend: `package-lock.json`, installed with `npm ci`. Versions actually used are copied into `docs/VERSIONS.md` by `scripts/verify_locks.py`.
- **Verification (pending).** `scripts/verify_locks.py` creates a clean venv with the same base interpreter recorded in the compatibility report, installs from the lock, and compares `pip freeze` with the lock. It runs `npm ci` in a clean copy and compares `npm ls --all --json` with the lock. A mismatch fails the script.

### DDR-3: Supported replay environment and random streams (Requirement 5.6, 25.2, OD-12)

- **Choice.** Replay-from-seed is guaranteed on Windows x64 with the Python and NumPy versions recorded by the compatibility check (DDR-1) and the lock file (DDR-2), using `numpy.random.Generator(PCG64)` children of `SeedSequence(root_seed).spawn(4)` in the order defects, categories, durations, equipment. `rng_details_json` stores the bit generator name, NumPy version, Python version, platform, and spawn order. Replay-from-realization (all stored values) is independent of NumPy.
- **Behavior outside the environment.** If stored `numpy` version differs from the running one, seed replay is reported as "not guaranteed" and the UI offers replay from the stored Realization only.
- **Verification.** Golden test: a fixed Root_Seed must produce a Realization whose canonical hash equals a committed value (`tests/fixtures/golden_realization.sha256`). It fails if NumPy changes the stream. Property 5 covers determinism.

### DDR-4: Hook configuration (Requirement 21.3, 25.4, OD-13)

- **Choice.** Kiro hook schema v1: files `.kiro/hooks/<id>.json`, with `{"version": "v1", "hooks": [{name, trigger, matcher, action}]}`. Trigger `PostFileSave`, whose `matcher` is a regex tested against the saved file path. Action type `command`. Proposed hooks:

| File | Trigger and matcher | Targeted check |
| --- | --- | --- |
| `ghostshift-engine-check.json` | `PostFileSave`, `backend[/\\]ghostshift[/\\]engine[/\\].+\.py$` | `.venv\Scripts\python.exe -m pytest backend/tests/engine backend/tests/lint -q -x` |
| `ghostshift-persistence-check.json` | `PostFileSave`, `backend[/\\]ghostshift[/\\](persistence\|services)[/\\].+\.(py\|sql)$` | `.venv\Scripts\python.exe -m pytest backend/tests/persistence backend/tests/services -q -x` |
| `ghostshift-forecast-check.json` | `PostFileSave`, `backend[/\\]ghostshift[/\\]forecast[/\\].+\.py$` | `.venv\Scripts\python.exe -m pytest backend/tests/forecast -q -x` |
| `ghostshift-frontend-check.json` | `PostFileSave`, `frontend[/\\]src[/\\](animation\|state\|components)[/\\].+\.tsx?$` | `npm --prefix frontend run test -- --run` |

```json
{
  "version": "v1",
  "hooks": [{
    "name": "GhostShift engine check",
    "trigger": "PostFileSave",
    "matcher": "backend[/\\\\]ghostshift[/\\\\]engine[/\\\\].+\\.py$",
    "action": { "type": "command", "command": ".venv\\Scripts\\python.exe -m pytest backend/tests/engine backend/tests/lint -q -x" }
  }]
}
```

Every Python hook command names the project interpreter `.venv\Scripts\python.exe` explicitly, so a hook never depends on which `python` is first on the `PATH` (DDR-1). The frontend hook runs `npm --prefix frontend run test -- --run`, which uses the local `node_modules`.

- **Rationale.** The schema matches the current Kiro documentation ([Kiro hooks](https://kiro.dev/docs/hooks/)). Legacy `.kiro.hook` files are reported as inert, so they are not used.
- **Verification (pending).** `scripts/validate_hooks.py` checks the JSON shape and that each matcher matches the intended paths and not others. Whether command hooks run from the workspace root, and the exact stdin payload, are pending verification: save a file in the engine directory and read the hook output. If the working directory differs, commands are prefixed with an explicit `cd /d <project path> &&` (the relative `.venv\Scripts\python.exe` then resolves from the project root). The final schema is checked against the Kiro version installed on the Owner's machine (Kiro "Help, About").

### DDR-5: Font bundling (Requirement 16.3, 25.5, OD-14)

- **Choice.** Barlow and IBM Plex Mono are self-hosted. Use the `@fontsource/barlow` and `@fontsource/ibm-plex-mono` npm packages, import only the needed weights (`woff2`, `latin` subset), and let Vite copy them into `dist/assets`. No CDN and no Google Fonts links. Both fonts use the SIL Open Font License 1.1. License texts go into `THIRD_PARTY_LICENSES.md` and `frontend/public/fonts/LICENSES/`. Fallback stack: `system-ui, "Segoe UI", sans-serif` and `ui-monospace, Consolas, monospace`.
- **Verification (pending).** `npm view @fontsource/barlow license` and `npm view @fontsource/ibm-plex-mono license` print the license. A Playwright test blocks every non-localhost request, loads each view, and asserts `document.fonts.check('16px Barlow')` and `document.fonts.check('16px "IBM Plex Mono"')` are true. A build check greps `dist` for `https://fonts.` and fails if found.

### DDR-6: Viewport targets (Requirements 18.1, 18.2, 25.6, OD-15)

- **Choice.** Normal laptop: **1366 × 768 CSS pixels** (minimum supported width 1280). Narrow screen: **390 × 844 CSS pixels** (layout switches below 720 px width). Views use CSS grid with a single column below the breakpoint, and tables scroll horizontally inside their container.
- **Verification (pending).** Playwright projects at 1366×768, 1920×1080, 390×844 and 768×1024. For each view, assert no horizontal page overflow (`document.documentElement.scrollWidth <= innerWidth`), the Start, pause, and finish controls are visible, and capture screenshots for owner review.

### DDR-7: Project license (Requirements 22.1, 22.3, 25.7, OD-10)

- **Choice (recommendation, to be confirmed by the Owner after the license check).** MIT License, file `LICENSE` at the repository root.
- **Rationale.** MIT is OSI-approved and recognized by GitHub's license detection. Expected dependencies (FastAPI, Uvicorn, Pydantic, React, Vite, Recharts, scikit-learn, NumPy, SciPy) use MIT, BSD-3-Clause, or compatible licenses, and the fonts use OFL-1.1, which allows bundling with software. Apache-2.0 is the alternative if the Owner wants an explicit patent grant.
- **Verification (pending).** `pip-licenses --format=markdown --with-urls` in the locked venv, `npx license-checker --production --summary` in `frontend`, and a manual look at font and image asset licenses. Results are written to `THIRD_PARTY_LICENSES.md`. Any copyleft or unknown result blocks the choice until reviewed. The result is recorded in this DDR after execution.

### DDR-8: Simulated time representation and unit conversions (Requirements 23.11, 25.8, 26)

- **Choice.** Integer ticks, 10 per second (see "Time representation"). Employee-hours are ticks / 36,000, forecast minutes are ticks / 600, eight hours are 288,000 ticks, and the ideal line duration is 240,000 ticks. All conversions live in one module, `ghostshift.engine.units` (`ticks_to_seconds`, `ticks_to_minutes`, `ticks_to_employee_hours`, `seconds_to_ticks`, `minutes_to_ticks`, `SHIFT_TICKS`, `IDEAL_LINE_TICKS`, `ticks_to_minutes_float`), mirrored for presentation by `frontend/src/units.ts`. No inline literals 3600, 600, or 36000 (or the derived 28800, 288000, 240000) appear elsewhere. Database columns are named `*_ticks` (engine domain) or `*_min` (forecast domain). No floats in the engine. Slowdown speed factor is a `Fraction` validated so that work amounts stay integer.
- **Verification.** Property 28 and fixtures F13 and F14 (conversions and 13.333333 employee-hours for 400 minutes with two Line_Operators). Property 6 and Property 9 (exact identities and ordering), fixtures F4 to F6 (including the slowdown that ends at a release instant). The lint-style test `test_no_inline_units.py` (AST scan of `backend/ghostshift`, regular-expression scan of `frontend/src`) and a float scan of `ghostshift/engine`. A golden-vector test compares `units.ts` with `units.py`.

### DDR-9: Progress commit interval (Requirement 25.9)

- **Choice.** The RunClock commits `clock_ticks`, `event_cursor`, and `sample_id` as one sample every 250 wall-milliseconds while running (`SAMPLE_INTERVAL_SECONDS = 0.25`; it was 1 wall-second before Clarification 21, DDR-17), and on every state transition. Playback speed does not change the commit interval. Events are published only after the commit (DDR-13).
- **Verification.** Crash simulation test (Property 25): after a kill at a random point, the recovered Run's `clock_ticks` equals the last committed value, is at most one interval behind the live clock, and the resumed Run completes with identical totals.

### DDR-10: Test_Configuration interface (Requirement 25.10)

- **Choice.** `ghostshift.engine.testkit.build_fixture(spec, defects, interruptions)`, as defined in Components and Interfaces. It is used only by tests and never persisted.
- **Verification.** Request models with `extra="forbid"` (example test sends `scenario` and expects 422), `create_planned_run` assertion test, and the AST import-graph test described above.

### DDR-11: Launcher, port, build timing, and data location (Requirements 19.4 to 19.9, 19.12, 19.13)

- **Choice.**
  - **Port.** Default 8765 on `127.0.0.1` only (override with `GHOSTSHIFT_PORT`). A bind test before startup produces, on conflict: "Port 8765 is already in use. Close the program using it, or set GHOSTSHIFT_PORT to a free port and run again." (the message names the actual port) and exit code 2.
  - **Frontend build timing.** The Frontend is built once during initial setup: `cd frontend`, `npm ci`, `npm run build`. Normal launch (`.venv\Scripts\python.exe app.py`, or `python app.py` with the venv activated) needs no build and no Node. `app.py` serves the built `frontend/dist`. If `frontend/dist/index.html` is missing, it prints "The frontend has not been built. Run the one-time setup: cd frontend, npm ci, npm run build." and exits with code 2. `frontend/dist` is not committed.
  - **Interpreter.** `app.py` verifies it runs under the project's `.venv\Scripts\python.exe` (DDR-1).
  - **Data.** `app.py` resolves the project root from `__file__`, stores data in `<project>/data/ghostshift.sqlite3` (ignored by git), starts Uvicorn, polls `/api/health`, then calls `webbrowser.open`.
- **Verification (pending).** Port-conflict check, missing-build check, and fresh Windows setup check in "Platform and launch checks".

### DDR-12: Steering files (Requirement 21.2)

- **Choice.** `.kiro/steering/product-scope.md`, `units-and-accounting.md`, `forecast-isolation.md`, `launch-behavior.md`, each short, stating scope (5,000 packages, PD tags), units (ticks, seconds, "modeled assigned employee-hours"), accounting invariants (four states sum to 5,000), forecasting isolation (no seed, no future data, no replay in history), and launch commands.
- **Verification.** Review by the Owner at Milestone 1. Files are listed in the verification report.

### DDR-13: Playback publication, buffered interpolation, and reconciliation (Requirements 17, 27, 25.1)

- **Choice.**
  1. **Publication.** The RunClock advances the clock, then commits one sample (`clock_ticks`, `event_cursor`, `sample_id`) in a single transaction (DDR-9), and only after that commit publishes the events with `seq` above the previous cursor and the sample message. Any handler that reads events uses the committed cursor, never the in-memory clock. This is how events are published "only through a Committed_Clock_Position and an Event_Cursor" (Requirement 27.1).
  2. **Buffered interpolation.** The client displays time one render delay `D` behind its newest committed sample (default `D` = one sample interval = 250 wall-milliseconds, DDR-9). It linearly interpolates the displayed time between the two samples `prev` and `next` that bracket `wallNow − D`, scaled by the playback speed: `d = min(next.clock_ticks, prev.clock_ticks + prev.speed × BASE_RATE × (wallNow − D − w_prev))`. The result never exceeds the latest committed clock, never decreases within an epoch, and never reveals an event with `time_ticks` greater than the committed position. This replaces the earlier expression `min(serverClock + elapsed, lastRevealedClock)`, which held displayed time stationary between samples. `BASE_RATE = TICKS_PER_SECOND` ticks per wall-second, so speed 1 is real time and matches the RunClock (Clarification 21 replaced the earlier presentation constant of one simulated minute per wall-second, which ran 60 times faster than the RunClock). The speed set is defined in DDR-17. While paused, the display freezes at the committed pause position. Immediate finish commits `T_finish` and the final cursor in one transaction, and the client jumps to `T_finish`.
  3. **Snapshot and cursor.** Payloads are defined in "Backend API" (Playback_Snapshot, events, SSE messages). The snapshot carries `epoch`, `sample_id`, `clock_ticks`, `event_cursor`, all counters, queue, workers, line state, and `recent_events`.
  4. **SSE `Last-Event-ID`.** Each SSE message has `id: <epoch>:<event_cursor>`. A reconnect with the same epoch and a cursor not above the server's resumes with the missing events. An epoch mismatch, a cursor ahead of the server, or a cursor older than the retained window yields a `reset` message carrying the snapshot.
  5. **Reconciliation algorithm** (`reconcile.ts`), run on every page load, SSE reconnect, `reset`, `CURSOR_AHEAD`, and sequence gap:
     1. Fetch `GET /api/runs/{id}/snapshot` (authoritative `S`).
     2. If `S.epoch != local.epoch`, or `S.event_cursor < local.lastSeq`, or `S.clock_ticks < local.latestCommittedClock`, then **roll back**: discard the local event log and sample list, set counters, queue, workers, and line state to `S`, set the scene from `S.recent_events`, set `local.lastSeq = S.event_cursor`, `local.epoch = S.epoch`, and displayed time `= S.clock_ticks`. Counters are allowed to decrease. Running animations (ghost effects, moving packages) are cleared and rebuilt from the snapshot.
     3. Otherwise fetch `events?after=local.lastSeq` up to `S.event_cursor`, append the events in order, and ignore any with `seq <= local.lastSeq`. Then compare the fold with `S.counters`. A mismatch is treated as a roll back (step 2) and logged as a diagnostic.
     4. Resume interpolation from the next committed sample.
  6. **Duplicates.** An event with `seq <= local.lastSeq` in the same epoch is ignored and changes no counter. An event with `seq > local.lastSeq + 1` triggers gap repair through `events?after=`.
  7. **Why recovery can be earlier than the display.** The client only displays events up to a committed position. After an operating-system crash or power loss, SQLite in WAL mode with `synchronous=NORMAL` can lose the last commits, so the recovered position can be earlier than a position the browser already displayed. `recovery_epoch` makes this visible to the client, and the roll back handles it. The same path covers a restore of the database from a backup.
- **Verification.** Properties 26, 27, 30, and 31. The tests listed under "Frontend tests" and "Persistence and service tests": counters, duplicate events, pause and resume, immediate finish, reconnect, and recovery earlier than the displayed position.

### DDR-14: Plan freeze (Requirement 28, Clarification 16)

- **Choice.** Target and basis edits are accepted only while the Plan's Run is `planned`. `PlanService.edit_targets` runs `BEGIN IMMEDIATE`, reads the Run state, returns 409 `PLAN_FROZEN` (no write) unless it is `planned`, and otherwise appends a `plan_change` row and updates `plan.target_values_json` or `plan.basis` in the same transaction. The start transaction (T2) sets `plan.frozen_seq`. `plan.initial_target_values_json` and `plan.initial_basis` never change. Database triggers (see "Constraints, triggers, and transactions") reject edits of a frozen Plan, any update of the fingerprint or forecast references, and any update or delete of `plan_change`. Because both transactions use `BEGIN IMMEDIATE`, an edit and a start are serialized, and exactly one of "edit then start" and "start then rejected edit" occurs.
- **Verification.** Property 29, fixture F16, the plan-freeze tests (including the race between edit and start with two connections), and the trigger tests.

### DDR-15: Completion-time forecast bound (Requirements 14.9 to 14.12, 14.17, Clarification 14)

- **Choice.** With correction effort `E` in minutes, `r` correction workers of the target run's configuration, and `predicted_line_finish = 400 + F + S` minutes: `minimum_finish = max(predicted_line_finish, E / r)` and `maximum_finish = predicted_line_finish + E`. The function `apply_bounds` applies it to both methods, preserves raw values, and records each adjustment reason. The old bound (line finish to line finish plus `E`) is replaced. The target's `r` comes from the Plan's configuration snapshot. Matching Staffing_Configuration in `comparable_key` guarantees that history shares that `r` (see "Bounds").
- **Verification.** Property 20, fixture F15 (`r = 1`, `E = 600`, raw 400, adjusted at least 600, applied to both methods), and the bounds unit tests.

### DDR-16: Comparable history, forecast refresh, and evaluation basis (Requirements 10.12 to 10.17, 11.21, 12.5, 12.11, 14.13, 15.6, 8.7, Clarification 19)

- **Choice.**
  1. **Generated runs are comparable.** A generated production run follows the same forecast-before-execution workflow (T1, T2, T3) and is stored with `origin='generated'`. It is labeled "simulation run (generated)" and is eligible for the History_Window and for evaluation like any other completed production Run. No "demo runs are not comparable" rule exists.
  2. **Window.** The Forecaster uses the available Comparable_Runs up to the selected window length (5 to 20) and the interface displays the actual count used, also when it is fewer than selected (`used_count`).
  3. **Refresh.** The fingerprint covers the configuration, the selected window length, and the ordered eligible history IDs. Completing any Comparable_Run changes the eligible IDs, so older plans become stale. "Refresh forecast" creates a new Plan and forecasts, supersedes the older planned Run, and retains the superseded forecasts in the archive.
  4. **Shift end.** An event at exactly tick 288,000 is counted: shift throughput uses `accepted(288,000)` (inclusive), and the late-arrival check treats `arrival + duration == 288,000` as on time.
  5. **Evaluation basis.** Bounded (adjusted) predictions are primary. Raw predictions stay stored and viewable (`basis=raw`).
  6. **License.** MIT remains the recommended license pending the license check and Owner approval (DDR-7).
  7. **Assumptions.** PD-1 to PD-6 remain proposed operating assumptions that task planning uses as its working basis, and keep their tags.
- **Verification.** Properties 15, 17, and 23, the generated-history test, the F10b boundary fixture, and the raw-versus-bounded evaluation test.

### DDR-17: Playback speed set, Demo preset, sample cadence, and warehouse presentation (Requirement 30, Requirement 17, Clarification 21)

- **Diagnosis.** The RunClock advanced `speed x TICKS_PER_SECOND` ticks per wall-second with a maximum speed of 16, so the fastest playback was 16 times real time. The Frontend interpolated with `BASE_RATE = minutes_to_ticks(1)`, 60 times the RunClock rate, so displayed time reached each committed sample early and then waited for the next one, and motion stepped once per second. Rendering (at most 60 drawn Packages) and the timeline (already cached per Run and realization hash in `services/playback.py`) were not the cause.
- **Choice.**
  1. **Rate.** Speed `s` means `s` simulated seconds per wall-second in the RunClock and in `interpolation.ts` (`BASE_RATE = TICKS_PER_SECOND`). The expected wall duration at a constant speed is `T_finish / (s x TICKS_PER_SECOND)` seconds.
  2. **Speed set.** `SPEEDS = (1, 2, 4, 8, 16, 60, 120, 250, 500)` in `services/clock.py`, the `PlaybackRequest` literal, and `frontend/src/api/types.ts`. The set is a superset of the earlier one, so existing requests stay valid. No schema change: `run.playback_speed` is an INTEGER.
  3. **Demo preset.** A toolbar button labeled "Demo (500x)" selects 500, and a labeled select offers every speed. Start from the Planning view calls `start`, then `POST /api/runs/{id}/playback` with speed 500.
  4. **Cadence.** `SAMPLE_INTERVAL_SECONDS = 0.25` (DDR-9). The Frontend render delay is one interval.
  5. **Presentation windows.** The inspect, divert, exit, and ghost windows of `deriveScene` are set in wall-seconds (0.6, 0.8, 1.6, and 2.5) and converted to ticks with the current speed. Clean Packages are drawn by a stride of Package IDs chosen so that about 12 clean Packages are drawn at once; affected Packages are always drawn, up to `MAX_MOVING`. Counters always fold every revealed event.
  6. **Warehouse scene.** A canvas draws a dark warehouse (shelving, floor markings), a roller conveyor, an Inspection gate, a diverter chute to the Correction_Queue belt, a correction station with workers, and an accepted exit. Packages are drawn as cartons: normal (tan), affected (violet with category shape), in correction (violet with glowing outline). Ghost effects rise from the gate with the category shape and label. Labels, legend, and the text alternative are DOM elements. Line stopped or slowed is shown on the scene and in text.
  7. **Layout and style.** Shared dark palette, typography, spacing scale (4, 8, 12, 16, 24 px), panels, and control states (enabled, disabled, selected with `aria-pressed`, focus ring) for all four views. Live Floor order: status cards, playback toolbar (sticky), scene with the category panel beside it (below it under 1024 px), progress bar.
  8. **Labels.** "Target", "Forecast (Neural)", "Forecast (Baseline)", and "Actual". One short availability sentence per forecast method.
- **Verification.** Property 33, the backend clock and API tests at the new speeds, the interpolation tests with the new rate (Property 30), component tests for the toolbar, and Playwright checks: toolbar visible without scrolling at the DDR-6 viewports, a Demo-speed run whose totals equal `/summary` and whose replay matches, playback-path invariance at 500, and the empty-history first-run test. `scripts/measure_playback.py` and a Playwright measurement record the values of Requirement 30.19 in `docs/checks/`.

### DDR-18: Workspace archive, fresh start, and restore (Requirement 31, Clarification 22)

- **Choice.**
  1. **Workspace.** The workspace is the application database file. Archives are SQLite files in an "archives" directory beside it, named "workspace-<UTC timestamp>.sqlite3". Archive names are validated against that pattern, so no other path can be read or written.
  2. **Archive.** With the workspace gate held (item 5), a connection with no open transaction checks that no Run is running or paused and copies the database with "sqlite3.Connection.backup" in steps; a progress callback aborts the copy at a deadline (30 seconds by default), also while a step finds the database locked, so a lock held elsewhere cannot stall the switch. The copy is verified before anything changes: "PRAGMA integrity_check" is "ok", the schema version matches, and the row counts of every table equal those of the workspace. A failed copy is deleted.
  3. **Fresh start.** After a verified archive, an empty database is created in a temporary file by the normal migrations, checked, and copied over the workspace with the backup mechanism (the workspace path and every open connection stay valid). Learned state is not stored outside the database (each forecast is fitted when its Plan is created), so clearing the database clears it. The scenario, configuration, and artwork are code and files outside the database.
  4. **Restore.** The current workspace is archived first (step 2). The selected archive is copied to a temporary file, migrated to the current schema, checked, and copied over the workspace.
  5. **Coordination.** One "WorkspaceGate" is shared by the app. Middleware gives every mutating API request (plans, Run lifecycle, playback speed, replay) a mutation slot for its whole duration. A switch takes the gate exclusively: new mutations get 409 "WORKSPACE_SWITCHING" at once, in-flight ones are awaited for at most 10 seconds (otherwise 409 "WORKSPACE_BUSY" with nothing changed), and the gate is held through archive, preparation, replacement, and recovery. The run clock writes only while a Run is running, which blocks the switch, and starting or resuming a Run is a gated mutation. Workspace handlers run in the thread pool, so waiting never blocks the event loop. Timeline caches are cleared after a switch. If preparation fails, the workspace has not been touched. If replacement fails, the workspace is compared with the archived snapshot and copied back from the archive only when it no longer matches; a verified archive is never deleted. Errors: 409 "WORKSPACE_BUSY" (a Run is running or paused), 404 "ARCHIVE_NOT_FOUND", 500 "WORKSPACE_ARCHIVE_FAILED" and "WORKSPACE_INIT_FAILED".
  6. **API.** "GET /api/workspace" (current counts, whether switching is allowed and why not, archives with their counts), "POST /api/workspace/fresh", "POST /api/workspace/restore" with "{archive_id}". Existing endpoints are unchanged.
  7. **Frontend.** After a switch the query cache is cleared and the routed views are remounted, so no selection survives; the app returns to Planning.
- **Verification.** Backend tests on temporary databases: fresh start empties every table and keeps an archive equal to the old workspace; restore recovers plans, runs, summaries, and evaluation; a forced archive or initialization failure leaves the workspace unchanged; running and paused Runs block switching; archive names outside the pattern are rejected. A browser check on the isolated e2e server covers the confirmation, the empty Planning view, and restore.

### DDR-19: Combined Warehouse page and How-to-use guide (Requirement 32, Clarification 23)

- **Choice.**
  1. **Routes.** "/warehouse" is the main and default page. "/planning" and "/live" redirect to "/warehouse", and the page derives its state from the Backend, so the redirect lands in the matching state. "/guide" is the How-to-use page. The navigation is Warehouse, Results, History, How to use.
  2. **State derivation.** The page state is derived, not stored:
     - Running or Paused: an Active_Run exists.
     - Ready: a planned Run exists.
     - Completed: the Run remembered by the planner context is completed and no newer Plan exists.
     - Planning: the Planner opened the panel.
     - Idle: otherwise.
     Opening the page issues only GET requests. A planner context above the router holds the draft targets and basis, the open or closed panel, the selected speed, and the remembered Run ID. A visit to the guide and back therefore keeps them, including the Completed state. Run and playback data come from the Backend and the query cache.
  3. **Reuse.** "WarehouseView" composes the existing Planning pieces (TargetEditor, forecast cards, planningLabels, and the create, edit, and start mutations) and the Live Floor pieces (the warehouse renderer, PlaybackControls, status cards, and category legend). There is no second planning implementation. "Create next run" becomes "Plan next shift". "Start Demo (500×)" becomes "Start shift", with a speed select beside it that defaults to Demo 500×.
  4. **Layout.** On desktop the page is a grid of about 72% scene and 28% statistics. The scene keeps the artwork aspect ratio and the complete correction station, and the legend sits outside the scene box. At 1366×768 the scene, the playback controls, and the essential counters fit without vertical scrolling; the expanded planning form may scroll. Narrow widths stack in one column without horizontal overflow.
  5. **Guide.** "GuideView" is a normal routed page in the shared theme. It has a contents list and seven sections, with longer text in expandable details. The thresholds it states are read from the same configuration values that planningLabels uses. It states that sufficient history does not guarantee a Neural fit. The Workspace controls (Start fresh, the archive list, restore, and the blocked state) move from the modal into a "WorkspaceControls" component in guide section 6; their Backend behavior is unchanged. After a switch the Frontend clears the query cache and resets the planner context (DDR-18 item 7). The modal and the Planning introduction panel are removed.
- **Verification.**
  - Component tests: state derivation, redirects, guide sections, workspace controls, and the planner-context reset after a switch.
  - Playwright:
    - empty-history plan to start to completion;
    - starting an existing saved Plan without a duplicate;
    - pause and resume;
    - completed-run to guide to Warehouse round trip keeping the Completed state;
    - Plan next shift;
    - a guide round trip during a Run keeping the Run state;
    - fit at 1366×768 and no horizontal overflow at 390×844;
    - screenshots of idle, planning panel, running, and guide.
  - TypeScript and the production build.

## Requirements Traceability

| Requirement | Design elements | Properties and tests |
| --- | --- | --- |
| 1 Operating scope | `ScenarioSpec`, `NORMAL_SCENARIO`, API request models with `extra=forbid`, PD tags | Property 2; examples (constants, 422 on overrides) |
| 2 Package generation | Stream derivation and draw order, Methodology_Panel | Properties 1, 2, 4 |
| 3 Error categories | Category table in `engine.config` | Property 2 |
| 4 Package accounting | Four-phase algorithm, `snapshot` | Property 1 |
| 5 Random streams and replay | SeedSequence spawn, DDR-3, `ReplayService` | Properties 4, 5, 11, 24 |
| 6 Interruptions | Realization draw, line work ledger, worked slowdown example in ticks | Properties 3, 6, 7, 9; F4, F5, F6 |
| 7 Correction queue | Phase (d), `correction_schedule`, `package` table, `*_ticks` columns | Properties 7, 24, 28; F2, F3 |
| 8 Labor metrics | Metrics table in ticks via `units` helpers (/36,000), Fractions, inclusive shift end at 288,000 ticks | Property 8; F11, F14 |
| 9 Staffing analysis | `staffing_analysis`, `ceil(L/288,000)` capacity reference, Test_Configuration interface (DDR-10) | Property 10; F8, F9, F10, F10b |
| 10 Planner workflow | T1/T2/T3, Forecast_Fingerprint, start procedure, refresh on fingerprint change (DDR-16) | Properties 13, 15, 16, 29 |
| 11 Run lifecycle | State machine, triggers, recovery, progress commit interval (DDR-9) | Properties 13, 14, 15, 16, 17, 24, 25, 26 |
| 12 History window | Comparable query, `comparable_key` including Staffing_Configuration, generated production runs included, actual count shown (DDR-16) | Properties 12, 17 |
| 13 Neural forecast | Neural_Forecast section | Property 18 |
| 14 Bounds and categories | `apply_bounds` with E/r completion bound (DDR-15), category forecast | Properties 19, 20, 21; F15 |
| 15 Archive and evaluation | `forecast*` tables, immutability triggers, bounded primary and raw secondary evaluation (DDR-16) | Properties 17, 22, 23, 24; F12 |
| 16 Interface views | Frontend section, `ChartWithTable` | Component and Playwright examples |
| 17 Live floor and playback | RunClock, SSE, buffered interpolation (DDR-13), `countersFold` | Properties 26, 27, 30, 31 |
| 18 Responsiveness | DDR-6, reduced motion | Playwright |
| 19 Delivery and launch | DDR-1 (early Python 3.14 and Node 25 compatibility check, project venv interpreter), DDR-2, DDR-11 (port 8765, build at setup) | Pending platform verification checks |
| 20 Verification | Testing Strategy | All Properties 1 to 33 and fixtures F1 to F16 |
| 21 Milestones, steering, hooks | DDR-1, DDR-4 (hooks call `.venv\Scripts\python.exe`), DDR-12 | `validate_hooks.py` |
| 22 Submission | DDR-7 (MIT recommended pending license check and Owner approval), generated-history script | Manual checklist |
| 23 Event ordering | Four-phase algorithm and tie-breaks, DDR-8 | Properties 3, 6, 7, 9; F3, F6, F7 |
| 24 Replay and what-if isolation | `whatif_result`, `kind` constraint | Properties 5, 11, 12 |
| 25 Design records | DDR-1 to DDR-19 | Verification listed in each DDR |
| 26 Time units | `engine.units` helpers, DDR-8, no-inline-literal lint test | Property 28; F13, F14 |
| 27 Playback reconciliation | Committed clock position and event cursor, snapshot API, DDR-13 | Properties 26, 27, 30, 31 |
| 28 Plan freeze | `PlanService.edit_targets`, `plan_freeze` triggers, DDR-14 | Property 29; F16 |
| 29 Zero-defect and empty schedule | Empty-schedule handling in simulate, metrics, and staffing | Property 32; F1 |
| 31 Introduction, help, branding, workspace archive | DDR-18, header help dialog, Planning introduction | Workspace backend tests, browser workspace check |
| 30 Playback speed and warehouse presentation | DDR-17, DDR-9, DDR-13, `deriveScene` presentation windows, warehouse renderer, shared theme | Properties 27, 30, 33; component and Playwright checks; playback measurement |
| 32 Combined Warehouse page and guide | DDR-19, WarehouseView, planner context, GuideView, WorkspaceControls | Component tests; Playwright Warehouse and guide checks |

OD-10 maps to DDR-7 (license); OD-11 to DDR-1 and DDR-2 (runtime versions, early compatibility check, locks); OD-12 to DDR-3 (replay environment); OD-13 to DDR-4 (hooks); OD-14 to DDR-5 (fonts); OD-15 to DDR-6 (viewports). OD-3 remains a proposed working assumption (PD-1). Every Property 1 to 33 is referenced by at least one row.

## Open Questions for the Owner

1. **License.** MIT is recommended, pending the license check and Owner approval (DDR-7).
2. **Proposed assumptions PD-1 to PD-6.** These remain proposed operating assumptions that task planning uses as its working basis. Please approve them or record changes. PD-1 (roles) and PD-2 (line rate) change only `ScenarioSpec` constants and the labeled formulas.
3. **Release at a recovery instant (Requirement 23.5).** The design reads the requirement as follows: a release is never due at a full-stop recovery instant, and the exercised case is a Production_Slowdown ending at a release instant (fixture F6). Please confirm this reading.
4. **Hook behavior.** The working directory and stdin payload of Kiro command hooks are pending verification. If hooks cannot run from the workspace root, an explicit `cd` prefix is acceptable (DDR-4). Please confirm.
5. **Correction utilization when L = 0.** It is reported as 0 and labelled "no corrections scheduled" (Requirement 29). Please confirm.
6. **Fallback runtime.** If the compatibility report records a concrete failure on Python 3.14 or Node 25, please approve the proposed fallback (Python 3.12 and Node 22 LTS) at that time (DDR-1).

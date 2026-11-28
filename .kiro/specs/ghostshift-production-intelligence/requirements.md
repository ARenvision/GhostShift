# Requirements Document

## Introduction

GhostShift — Haunted Production Intelligence is a local application that lets a production planner forecast a simulated packaging run, watch the production-floor results unfold on a haunted conveyor visualization, and compare the outcome with the plan. It combines a deterministic, seeded simulation of 5,000 packages with correct production accounting, a FIFO correction queue, labor and overtime analysis, overtime-versus-staffing analysis, persistent SQLite history, and a neural-network forecast evaluated against a rolling arithmetic-mean baseline.

This document derives from `kiro_packaging_line_directive.md` (ARenvision, draft for owner review) and from twenty owner clarifications given during design review. Source section numbers are cited as "Directive §N". Owner clarifications are cited as "Clarification N" (N from 1 to 20).

Clarifications 13 through 20 are the latest owner corrections:

- Clarification 13: time units (10 ticks per second) and the conversions derived from them (Requirement 26).
- Clarification 14: the completion-time forecast bound (Requirement 14, criteria 9 through 11).
- Clarification 15: playback publication and reconnect reconciliation (Requirement 27).
- Clarification 16: plan freeze after a Run starts (Requirement 28).
- Clarification 17: zero-defect, interruption-free fixtures and the empty correction schedule (Requirement 29 and Requirement 20).
- Clarification 18: early environment compatibility check (Requirement 19 and Requirement 21).
- Clarification 19: routine choices (port, build timing, history composition, shift-end inclusion, evaluation basis, window size, forecast refresh, license, and PD status), applied in Requirements 8, 10, 11, 12, 15, 19, and 22.
- Clarification 20: editorial consistency with Clarifications 13 through 19.
- Clarification 21 (Owner amendment before Milestone 1 acceptance): playback speed as a multiple of real time, a Demo preset of 500x, responsive playback, and a warehouse-style Live Floor with consistent styling of all four views, guided by the Owner's visual reference (Requirement 30 and Requirement 17.5).
- Clarification 22 (Owner amendment before Milestone 1 acceptance): an introduction and in-app help, Ghostshift branding, a polished Planning presentation, and a Start fresh action that archives the current workspace and can restore an archive (Requirement 31).
- Clarification 23 (Owner amendment, November 26, 2026): one combined Warehouse page replaces the separate Planning and Live Floor views, and the modal help is replaced by a How to use guide page (Requirement 32). Requirement 32 supersedes in part criteria 31.1 and 31.2 and the separate Planning and Live Floor views of Requirement 30.

**Status of the content.**

- Requirements 1 through 22 state the directive's operating requirements and its technical, verification, delivery, and submission obligations, revised to reflect the owner clarifications.

- Requirements 23 through 29 are new. They state obligations that come from the owner clarifications: deterministic event ordering (Clarification 3), replay and what-if isolation (Clarification 8), design decision records (Clarification 11), time units (Clarification 13), playback reconciliation (Clarification 15), plan freeze (Clarification 16), and degenerate-case handling (Clarification 17).

- The engineering choices in Directive §2 remain **proposed working assumptions during design review** (Clarification 1). They are listed in the section "Proposed Working Assumptions During Design Review". Every criterion that depends on one of them carries the tag **[PROPOSED WORKING ASSUMPTION PD-n]**.

- Every open question from the first draft of this document has a disposition in the section "Disposition of Outstanding Decisions". Items resolved by an owner clarification are reflected in the requirements and cite the clarification number.

## Glossary

- **GhostShift**: The complete local application described by this document.

- **Simulation_Engine**: The backend component that generates run outcomes, advances the simulated clock, and performs all operational calculations.

- **Backend**: The Python (FastAPI) server that hosts the Simulation_Engine, Forecaster, Persistence_Layer, and static frontend files.

- **Frontend**: The React with TypeScript browser interface, including the conveyor animation.

- **Persistence_Layer**: The component that reads and writes the single local SQLite database.

- **Forecaster**: The component that produces the Neural_Forecast and Baseline_Forecast and evaluates saved forecasts.

- **Neural_Forecast**: A prediction from the scikit-learn `MLPRegressor` model defined in Requirement 13.

- **Baseline_Forecast**: The arithmetic mean of each predicted outcome over the selected History_Window.

- **Planner**: The production planner who configures, starts, and reviews runs.

- **Owner**: The ARenvision project owner who approves milestones and the proposed working assumptions.

- **Run**: One simulation of 5,000 packages from plan to completion.

- **Normal_Production_Run**: A Run that uses the standard scenario: 5,000 Packages, the default staffing, the default distributions, and the default Interruption configuration.

- **Test_Configuration**: A configuration supplied directly to the Simulation_Engine by an automated test to build a controlled fixture. A Test_Configuration is not available through the Frontend and never produces a Normal_Production_Run.

- **Active_Run**: A Run in the running or paused Run_State. A paused Run remains an Active_Run.

- **Run_State**: One of planned, running, paused, completed, cancelled, or failed. A Run in the failed state is a technical failure of the Run and is unrelated to Affected_Packages.

- **Package**: One unit of production, identified by a unique integer ID from 1 through 5,000.

- **Affected_Package**: A Package selected to have a defect. The directive's phrase "failed package" has the same meaning. This document uses "Affected_Package" to avoid confusion with the failed Run_State.

- **Error_Category**: One of the eight defect categories listed in Requirement 3.

- **Line**: The conveyor that releases Packages at the nominal rate. A Package released from the Line reaches Inspection at the same simulated instant.

- **Line_Operator**: A worker assigned to the Line.

- **Correction_Worker**: A worker who corrects one Affected_Package at a time.

- **Staffing_Configuration**: The pair of the Line_Operator count and the Correction_Worker count used by a Run.

- **Inspection**: The point where a Package exits the Line and its defect status is detected.

- **Correction_Queue**: The first-in, first-out queue of Affected_Packages waiting for a Correction_Worker.

- **Tick**: The engine's internal time unit. The engine stores 10 Ticks per second (Clarification 13).

- **Correction_Duration**: The time needed to correct one Affected_Package, sampled as an integer number of seconds (120 through 300) and stored as Ticks (1,200 through 3,000).

- **Generated_Production_Run**: A Run created by GhostShift's simulator, clearly labeled as generated, that follows the same forecast-before-execution workflow as any other Run (Clarification 19).

- **Interruption**: An equipment event of type Conveyor_Jam, Scanner_Outage, Equipment_Stoppage, or Production_Slowdown.

- **Full_Stop**: An Interruption during which the Line releases no new Packages.

- **Production_Slowdown**: An Interruption during which the Line runs at 50% of nominal speed.

- **Checkpoint**: One of the four Package counts (1,000, 2,000, 3,000, 4,000) at which an interruption draw occurs.

- **Event_Phase**: One of four ordered processing phases applied to events that share the same simulated instant, defined in Requirement 23.

- **T_line**: Elapsed Ticks from run start to the final Package release from the Line.

- **T_finish**: Elapsed Ticks from run start to the later of the final Line release and the last correction finish.

- **L**: The sum of all Correction_Durations in a Run, in Ticks.

- **E**: The correction effort of a Run or forecast, in minutes (L / 600 for an actual Run).

- **r**: The number of Correction_Workers.

- **Modeled_Assigned_Employee_Hours**: Employee-hours for which the model treats a worker as assigned: Line_Operators from time zero through T_line, and Correction_Workers from time zero through T_finish. This quantity is not a payroll, wage, or break calculation.

- **Shift_Length**: 288,000 Ticks (28,800 seconds, eight hours).

- **Ideal_Line_Duration**: The Line duration of an interruption-free Run. PROPOSED WORKING ASSUMPTION PD-2: 240,000 Ticks (24,000 seconds, 400 minutes).

- **Committed_Clock_Position**: The simulated clock position, in Ticks, most recently committed by the Backend.

- **Event_Cursor**: The ordered position in the revealed event sequence up to which events have been published.

- **Playback_Snapshot**: The Backend's authoritative state of counters, queue, and Line state at a given Committed_Clock_Position and Event_Cursor.

- **Plan_Freeze**: The state of a Plan from the moment its Run starts, in which targets, basis, forecasts, and audit history are immutable.

- **Equivalent_Slowdown_Loss**: The sum, over Production_Slowdowns, of elapsed slowdown duration multiplied by (1 − speed factor).

- **Root_Seed**: The persisted integer from which the independent random streams of a Run derive.

- **Event_Realization**: The complete set of generated defect selections, categories, Correction_Durations, and Interruption outcomes for a Run.

- **Plan**: The saved record of configuration, forecasts, history identifiers, model details, and selected basis made before a Run starts.

- **History_Window**: The latest 5 to 20 Comparable_Runs, in completion order, selected for comparison and training.

- **Comparable_Run**: A completed Run with matching package volume, line speed, Staffing_Configuration, distributions, interruption configuration, and engine major version.

- **Forecast_Fingerprint**: The identity of the inputs to a forecast: the configuration fingerprint, the selected History_Window length, and the ordered list of eligible history Run IDs.

- **Stale_Forecast**: A saved forecast whose current Forecast_Fingerprint no longer equals the Forecast_Fingerprint recorded when the forecast was made.

- **Forecast_Archive**: The persisted record of predictions, raw and adjusted, model parameters, and context for each saved forecast.

- **Target_Run**: The Run for which a saved forecast was made.

- **Replay**: A re-execution of a completed or persisted Run from its stored Root_Seed or Event_Realization, performed for verification or review.

- **Staffing_Analysis**: The after-run comparison of the baseline workforce against the minimum Correction_Worker count that finishes within the Shift_Length.

- **What_If_Scenario**: A Staffing_Analysis calculation that reapplies the original Event_Realization with a different Correction_Worker count.

- **Methodology_Panel**: The interface panel that states the probability distributions and calculation methods.

- **Engine_Version**: The version identifier of the Simulation_Engine, with major, minor, and patch parts.

- **Design_Document**: The technical design document of this spec, produced in the design phase.

- **Launcher**: The `app.py` entry point.

## Proposed Working Assumptions During Design Review

The following choices come from Directive §2. Per Clarification 1, they are **proposed working assumptions during design review**. They guide the design and tasks phases. They are not final approvals. Each dependent requirement criterion carries the tag **[PROPOSED WORKING ASSUMPTION PD-n]**. Requirement 1 requires that the specification continue to mark them this way.

| ID | Decision | Proposed working assumption | Consequence stated in the directive |
| --- | --- | --- | --- |
| PD-1 | Baseline roles | Two dedicated Line_Operators and one dedicated Correction_Worker | Corrections proceed while the Line operates or stops |
| PD-2 | Ideal line duration | 400 minutes (240,000 Ticks) for 5,000 Packages (12.5 packages per minute) | 80 minutes of slack within the 480-minute shift |
| PD-3 | Interruption model | Four Checkpoints, each with a 50% independent interruption probability | Each Run has 0 to 4 Interruptions |
| PD-4 | Additional staffing | Add Correction_Workers and keep the two Line_Operators | Staffing_Analysis measures the correction bottleneck and reports any conveyor constraint |
| PD-5 | Forecast model | A small local neural network and a rolling arithmetic-mean baseline | Both produce predictions before the next simulation begins |
| PD-6 | Delivery | Local browser application with Python backend, React interface, and SQLite history | A Windows launch opens the application locally and history survives restarts |

Further details the directive also labels as engineering proposals: the operating distributions, the role allocation, the line rate, the neural architecture and hyperparameters, and the scoring workflow. These are also proposed working assumptions.

Per Clarification 19, PD-1 through PD-6 remain proposed operating assumptions that the task-planning phase uses as its working basis.

## Requirements

### Requirement 1: Operating Scope and Working Assumptions

**User Story:** As a Planner, I want the simulation to use the stated operating parameters, so that forecasts and results reflect the agreed production scenario.

#### Acceptance Criteria

1. THE Simulation_Engine SHALL simulate 5,000 Packages per Run.

2. THE Simulation_Engine SHALL model a baseline workforce of three employees. **[PROPOSED WORKING ASSUMPTION PD-1: two Line_Operators and one Correction_Worker]**

3. THE Simulation_Engine SHALL use a Shift_Length of 288,000 Ticks (28,800 seconds).

4. THE Simulation_Engine SHALL produce between 100 and 200 Affected_Packages inclusive in every Normal_Production_Run, which is a defect rate between 2% and 4% of 5,000 Packages (Clarification 6).

5. THE Simulation_Engine SHALL assign each Correction_Duration between 120 and 300 seconds inclusive.

6. THE Simulation_Engine SHALL support exactly eight Error_Categories.

7. THE Simulation_Engine SHALL model Interruptions at four Checkpoints with four Interruption types. **[PROPOSED WORKING ASSUMPTION PD-3]**

8. THE GhostShift SHALL analyze the most recent 5 to 20 completed Comparable_Runs and retain every completed Run beyond that window.

9. THE GhostShift SHALL report time and labor capacity only, and SHALL exclude wages, paid breaks, and overtime premiums from this build.

10. THE GhostShift specification SHALL identify PD-1 through PD-6 as proposed working assumptions during design review and SHALL tag every dependent requirement criterion with its PD identifier (Clarification 1).

11. THE Frontend SHALL accept no Package volume, defect range, or Correction_Duration range other than the standard scenario for a Normal_Production_Run.

### Requirement 2: Package Generation

**User Story:** As a Planner, I want each Run's defects drawn reproducibly within the approved range, so that every normal run is realistic and comparable.

#### Acceptance Criteria

1. THE Simulation_Engine SHALL assign unique Package IDs 1 through 5,000 in each Run.

2. WHEN a Normal_Production_Run is generated, THE Simulation_Engine SHALL draw an integer Affected_Package count uniformly from 100 through 200 inclusive.

3. WHEN the Affected_Package count is drawn, THE Simulation_Engine SHALL select that many distinct Package IDs without replacement from 1 through 5,000.

4. THE Simulation_Engine SHALL assign each Affected_Package exactly one Error_Category.

5. THE Simulation_Engine SHALL assign each of the eight Error_Categories with a fixed probability of 1/8 in this version, and GhostShift SHALL provide no mechanism to change the category probabilities (Clarification 6).

6. THE Simulation_Engine SHALL draw each Correction_Duration uniformly from the integers 120 through 300 inclusive, in seconds.

7. THE Simulation_Engine SHALL store each Correction_Duration in the event record of its Affected_Package.

8. THE Methodology_Panel SHALL state the probability distributions used for the Affected_Package count, Package selection, categories, Correction_Durations, and Interruptions.

### Requirement 3: Error Categories

**User Story:** As a Planner, I want defects classified into the eight accepted categories, so that recurring problems are visible.

#### Acceptance Criteria

1. THE Simulation_Engine SHALL define Error_Category 1 as Incorrect shipping label.

2. THE Simulation_Engine SHALL define Error_Category 2 as Missing shipping label.

3. THE Simulation_Engine SHALL define Error_Category 3 as Damaged packaging.

4. THE Simulation_Engine SHALL define Error_Category 4 as Incorrect package weight.

5. THE Simulation_Engine SHALL define Error_Category 5 as Barcode scanning failure.

6. THE Simulation_Engine SHALL define Error_Category 6 as Incorrect package contents.

7. THE Simulation_Engine SHALL define Error_Category 7 as Packaging seal failure.

8. THE Simulation_Engine SHALL define Error_Category 8 as Sorting or routing error.

9. THE Simulation_Engine SHALL produce category totals whose sum equals the Affected_Package count of the Run.

### Requirement 4: Package Accounting

**User Story:** As a Planner, I want every package accounted for at every moment, so that I can trust the counters.

#### Acceptance Criteria

1. WHEN a Package exits the Line, THE Simulation_Engine SHALL treat the Package as reaching Inspection at the same simulated instant and SHALL detect its defect status at that instant (Clarification 2).

2. WHEN an unaffected Package is detected at Inspection, THE Simulation_Engine SHALL pass the Package to accepted output.

3. WHEN an Affected_Package is detected at Inspection, THE Simulation_Engine SHALL divert the Package to the Correction_Queue.

4. WHEN a correction of an Affected_Package finishes successfully, THE Simulation_Engine SHALL return the Package to accepted output.

5. THE Simulation_Engine SHALL perform exactly one successful correction per Affected_Package.

6. WHILE a Run is in progress, THE Simulation_Engine SHALL place every Package in exactly one of four mutually exclusive states: awaiting Inspection, accepted, queued for correction, or in correction service.

7. THE Simulation_Engine SHALL include in the awaiting-Inspection state every Package that has not yet reached Inspection (Clarification 2).

8. WHILE a Run is in progress, THE Simulation_Engine SHALL maintain that the four state counts sum to 5,000 at every simulated instant.

9. THE Simulation_Engine SHALL count processed Packages as Packages that have reached Inspection.

10. THE Simulation_Engine SHALL count Affected_Packages as detected defects.

11. WHEN a Run completes, THE Simulation_Engine SHALL report processed count 5,000, accepted count 5,000, and an empty Correction_Queue.

### Requirement 5: Random Streams and Replay

**User Story:** As a developer, I want seeded, independent random streams, so that runs replay exactly and staffing comparisons are fair.

#### Acceptance Criteria

1. THE Simulation_Engine SHALL use independent seeded random streams for defect selection, categories, Correction_Durations, and equipment events.

2. THE Persistence_Layer SHALL persist the Root_Seed, the random generator details, the configuration, and the Engine_Version for every Run.

3. WHEN a Run is replayed with the same Root_Seed, configuration, and Engine_Version in the documented supported environment, THE Simulation_Engine SHALL reproduce identical events and summaries.

4. WHEN staffing scenarios are compared, THE Simulation_Engine SHALL reuse the exact defect realization and Interruption realization of the original Run.

5. THE Forecaster SHALL exclude the Root_Seed from prediction features.

6. THE Design_Document SHALL define the supported environment in which replay is guaranteed (see Requirement 25).

### Requirement 6: Equipment Interruptions

**User Story:** As a Planner, I want equipment interruptions modeled with distinct stop and slowdown metrics, so that delays are measured accurately.

#### Acceptance Criteria

1. WHEN Package 1,000, 2,000, 3,000, or 4,000 is released from the Line and reaches Inspection, THE Simulation_Engine SHALL independently draw whether an Interruption occurs at that Checkpoint, with both events occurring at the same simulated instant (Clarification 2). **[PROPOSED WORKING ASSUMPTION PD-3: probability 50% per Checkpoint]**

2. WHEN an Interruption is triggered, THE Simulation_Engine SHALL select one of Conveyor_Jam, Scanner_Outage, Equipment_Stoppage, or Production_Slowdown with equal probability 1/4. **[PROPOSED WORKING ASSUMPTION PD-3]**

3. THE Simulation_Engine SHALL draw the elapsed duration of a Conveyor_Jam uniformly from integer seconds 300 through 720, and the Line behavior SHALL be Full_Stop.

4. THE Simulation_Engine SHALL draw the elapsed duration of a Scanner_Outage uniformly from integer seconds 180 through 480, and the Line behavior SHALL be Full_Stop.

5. THE Simulation_Engine SHALL draw the elapsed duration of an Equipment_Stoppage uniformly from integer seconds 480 through 900, and the Line behavior SHALL be Full_Stop.

6. THE Simulation_Engine SHALL draw the elapsed duration of a Production_Slowdown uniformly from integer seconds 600 through 1,200, and the Line SHALL run at 50% of nominal speed.

7. WHEN an Interruption is triggered, THE Simulation_Engine SHALL begin the Interruption after the Checkpoint Package is released, in Event_Phase (c) of the same simulated instant (see Requirement 23).

8. WHILE a Full_Stop is active, THE Simulation_Engine SHALL release no new Packages.

9. WHILE a Production_Slowdown is active, THE Simulation_Engine SHALL advance Line production at 50% of nominal speed and preserve partial Package progress.

10. WHEN a Production_Slowdown ends, THE Simulation_Engine SHALL resume nominal speed.

11. WHILE an Interruption is active, THE Correction_Workers SHALL remain available to work on queued corrections.

12. WHEN a Full_Stop occurs, THE Simulation_Engine SHALL model one Line_Operator handling recovery within the sampled Full_Stop duration, with both Line_Operators remaining assigned through the final Line release. **[PROPOSED WORKING ASSUMPTION PD-1]**

13. THE Simulation_Engine SHALL record each Interruption with its own event ID, type, start time, end time, and delay measurement.

14. THE Simulation_Engine SHALL count Interruptions separately from Affected_Packages.

15. THE Simulation_Engine SHALL report Full_Stop duration and Production_Slowdown duration as distinct metrics.

16. THE Simulation_Engine SHALL calculate Equivalent_Slowdown_Loss as the sum of elapsed slowdown duration multiplied by (1 − speed factor).

17. WHEN a default Run completes, THE Simulation_Engine SHALL report Line duration equal to 400 minutes plus Full_Stop time plus Equivalent_Slowdown_Loss. **[PROPOSED WORKING ASSUMPTION PD-2]**

18. THE Simulation_Engine SHALL apply the deterministic ordering and tie-breaking rules of Requirement 23 to simultaneous Line releases, correction completions, Interruption transitions, and worker assignments.

19. THE Simulation_Engine SHALL sample each Interruption duration in integer seconds and store it as Ticks (seconds × 10).

### Requirement 7: Correction Queue and Worker Assignment

**User Story:** As a Planner, I want corrections handled in a defined order, so that queue behavior is predictable and verifiable.

#### Acceptance Criteria

1. THE Correction_Queue SHALL operate first-in, first-out.

2. WHILE a Correction_Worker is correcting a Package, THE Correction_Worker SHALL finish that Package before taking another.

3. WHILE r is greater than 1, THE Simulation_Engine SHALL allow Correction_Workers to correct distinct Packages concurrently.

4. WHEN more than one Correction_Worker is available at the same time, THE Simulation_Engine SHALL assign the earliest queued Package to the lowest available worker ID.

5. THE Simulation_Engine SHALL set each correction start time to the later of the Package arrival time and the assigned Correction_Worker's availability time.

6. THE Simulation_Engine SHALL set each correction finish time to its start time plus its Correction_Duration.

7. THE Simulation_Engine SHALL set T_finish to the later of the final Line release time and the last correction finish time.

8. THE Simulation_Engine SHALL store and calculate all times in integer Ticks internally and convert to seconds, minutes, or hours only for presentation, using the conversions of Requirement 26.

9. THE Persistence_Layer SHALL persist, for each correction, its assigned worker ID, start time, finish time, and duration.

### Requirement 8: Labor and Performance Metrics

**User Story:** As a Planner, I want labor and efficiency figures with clear definitions and units, so that I can judge a Run's cost in time and effort.

#### Acceptance Criteria

1. THE Simulation_Engine SHALL calculate correction effort in employee-hours as L / 36,000, with L in Ticks.

2. THE Simulation_Engine SHALL calculate modeled assigned line labor in employee-hours as 2 × T_line / 36,000, with T_line in Ticks. **[PROPOSED WORKING ASSUMPTION PD-1: two Line_Operators]**

3. THE Simulation_Engine SHALL calculate modeled assigned correction labor in employee-hours as r × T_finish / 36,000, treating each Correction_Worker as assigned from time zero through T_finish (Clarification 7).

4. THE Simulation_Engine SHALL calculate modeled assigned correction idle time in employee-hours as (r × T_finish − L) / 36,000, including idle time before the first Affected_Package arrives (Clarification 7).

5. THE Simulation_Engine SHALL calculate elapsed overtime in hours as max(T_finish − 288,000, 0) / 36,000.

6. THE Simulation_Engine SHALL calculate employee overtime in employee-hours as [2 × max(T_line − 288,000, 0) + r × max(T_finish − 288,000, 0)] / 36,000. **[PROPOSED WORKING ASSUMPTION PD-1]**

7. THE Simulation_Engine SHALL calculate shift throughput in packages per hour as the number of accepted Packages at 288,000 Ticks divided by 8, counting every acceptance event that occurs at exactly 288,000 Ticks (inclusive shift end) (Clarifications 7 and 19).

8. THE Simulation_Engine SHALL calculate line availability as (T_line − full-stop Ticks) / T_line.

9. THE Simulation_Engine SHALL calculate line schedule efficiency as 240,000 / T_line. **[PROPOSED WORKING ASSUMPTION PD-2: ideal duration 240,000 Ticks]**

10. THE Simulation_Engine SHALL calculate correction utilization as L / (r × T_finish), subject to the empty-schedule rule of Requirement 29.

11. THE Simulation_Engine SHALL treat the Line_Operators as assigned from time zero through T_line, and SHALL treat the Correction_Workers as assigned from time zero through T_finish.

12. THE Frontend SHALL label modeled assigned labor measures as "modeled assigned employee-hours" and SHALL label every measure with its units and definition, including availability and schedule efficiency.

13. THE Simulation_Engine SHALL cross-check each reported labor measure against an independent reconciliation (see Requirement 20).

### Requirement 9: Overtime Versus Additional Staffing

**User Story:** As a Planner, I want to know how many extra correction workers would have avoided overtime, so that I can weigh staffing against overtime after a Run.

#### Acceptance Criteria

1. WHEN a Run completes, THE Frontend SHALL display the original three-person workforce result with elapsed completion, employee overtime, correction effort, Correction_Queue peak, and accepted Packages at shift end. **[PROPOSED WORKING ASSUMPTION PD-1]**

2. WHEN the Staffing_Analysis runs, THE Simulation_Engine SHALL first check whether the final Line release exceeds 288,000 Ticks.

3. WHEN the Staffing_Analysis runs, THE Simulation_Engine SHALL check whether any Affected_Package arrives too late to finish its own correction by 288,000 Ticks.

4. IF the final Line release exceeds 288,000 Ticks, THEN THE Frontend SHALL display the Line-overrun constraint and state that a Correction_Worker increase cannot resolve it.

5. IF a defective Package arrives too late to finish its own correction by 288,000 Ticks, THEN THE Frontend SHALL display the late-arrival constraint, identify the Package, and state that a Correction_Worker increase cannot resolve it.

6. IF either constraint applies, THEN THE Frontend SHALL NOT present a staff count as sufficient.

7. WHEN neither constraint applies, THE Simulation_Engine SHALL execute a What_If_Scenario for r from 1 through the Affected_Package count, reusing the original arrivals and Correction_Durations. **[PROPOSED WORKING ASSUMPTION PD-4]**

8. WHEN neither constraint applies, THE Simulation_Engine SHALL report the smallest integer r for which T_finish is at most 288,000 Ticks (480 minutes).

9. THE Simulation_Engine SHALL calculate additional employees as the minimum r minus 1.

10. THE Frontend SHALL display the resulting total workforce, completion time, modeled assigned employee-hours, and correction utilization for the minimum r.

11. THE Frontend SHALL display ceil(L / 288,000) as a capacity reference and SHALL identify it as not the staffing result.

12. THE Frontend SHALL present the Staffing_Analysis as an after-run comparison using known outcomes.

13. THE Frontend SHALL label any recommendation derived from a forecast as an estimate.

14. THE GhostShift SHALL exclude monetary comparison until an explicit future wage model is added.

15. THE Simulation_Engine SHALL produce the Line-overrun and late-arrival constraints only through Test_Configurations, because the standard scenario cannot reach either constraint (Clarification 6).

### Requirement 10: Planner Workflow Ordering and Forecast Validity

**User Story:** As a Planner, I want forecasts saved before a run begins and rejected if their inputs changed, so that predictions can be evaluated honestly against actual outcomes.

#### Acceptance Criteria

1. WHEN the Planner opens planning, THE Frontend SHALL display the configuration, the eight-hour target, the selected History_Window length, and forecast availability.

2. THE Frontend SHALL allow the Planner to base the Plan on forecast values or on entered target values.

3. THE Persistence_Layer SHALL record the selected basis and every change the Planner makes to the values while the Run is planned (see Requirement 28).

4. WHEN the Planner requests a forecast, THE Backend SHALL read a consistent snapshot of completed historical Runs.

5. WHEN the snapshot is read, THE Forecaster SHALL train the eligible Neural_Forecast and calculate the Baseline_Forecast.

6. WHEN forecasts are calculated, THE Persistence_Layer SHALL save in one committed transaction the Plan, both forecasts or their availability reasons, history IDs, configuration, the Forecast_Fingerprint, and model details.

7. WHEN, and only when, the Plan transaction has committed, THE Simulation_Engine SHALL generate the Event_Realization of the new Run.

8. WHILE a Run is running, THE Backend SHALL advance the simulated clock, persist progress, and reveal events as their times arrive.

9. WHEN a Run completes, THE Persistence_Layer SHALL commit completion records and summaries in one atomic transaction.

10. WHEN completion is committed, THE Backend SHALL join the actual outcomes to the saved Plan and predictions for evaluation.

11. WHEN a Run starts, THE Backend SHALL lock the Run's configuration and apply Plan_Freeze (see Requirement 28).

12. IF the configuration, the selected History_Window length, or the eligible history Run IDs differ from those recorded in the saved Forecast_Fingerprint, THEN THE Backend SHALL mark the forecast as a Stale_Forecast and SHALL reject the start request until the Planner refreshes the forecast (Clarification 5).

13. WHEN the Planner starts a Run, THE Persistence_Layer SHALL compare the current Forecast_Fingerprint with the saved Forecast_Fingerprint and SHALL change the Run_State to running within one atomic transaction (Clarification 5).

14. IF a start request originates from a second browser tab and the saved Forecast_Fingerprint no longer matches the current Forecast_Fingerprint, THEN THE Backend SHALL reject the start request as stale and SHALL create no Run (Clarification 5).

15. IF a start request arrives while an Active_Run exists, THEN THE Backend SHALL reject the request and report the existing Active_Run (see Requirement 11).

16. WHEN the Forecast_Fingerprint changes while a Run is planned, THE Backend SHALL mark the saved forecast as a Stale_Forecast and THE Frontend SHALL offer a forecast refresh (Clarification 19).

17. WHEN a forecast refresh is requested, THE Forecaster SHALL calculate new forecasts against the current Forecast_Fingerprint and THE Persistence_Layer SHALL retain the superseded forecasts in the Forecast_Archive (Clarification 19).

### Requirement 11: Run Lifecycle, Persistence, and Concurrency

**User Story:** As a Planner, I want a single active run with clear state transitions that survives restarts and repeated clicks, so that history is consistent and trustworthy.

#### Acceptance Criteria

1. THE Persistence_Layer SHALL record each Run in exactly one Run_State: planned, running, paused, completed, cancelled, or failed.

2. THE Backend SHALL permit only the following Run_State transitions: planned to running, planned to cancelled, running to paused, running to completed, running to cancelled, running to failed, paused to running, paused to cancelled, and paused to failed (Clarification 4).

3. THE Backend SHALL treat completed, cancelled, and failed as terminal Run_States from which no transition occurs.

4. THE Backend SHALL permit at most one Active_Run at a time, and a paused Run SHALL remain an Active_Run (Clarification 4).

5. IF a request attempts a Run_State transition not listed in criterion 2, THEN THE Backend SHALL reject the request and leave the Run_State unchanged.

6. WHEN a Run is paused, THE Persistence_Layer SHALL store the clock position and the immutable Event_Realization.

7. WHEN GhostShift restarts, THE Backend SHALL allow the Planner to resume a persisted paused Run with its original outcome preserved.

8. WHEN the Planner cancels a planned, running, or paused Run, THE Persistence_Layer SHALL commit the cancelled Run_State, the last committed progress, and the original Event_Realization in one transaction, and SHALL release the Active_Run slot (Clarification 4).

9. THE Backend SHALL NOT resume a cancelled Run.

10. WHEN GhostShift starts and finds a Run persisted in the running Run_State after an unexpected shutdown, THE Backend SHALL change that Run to the paused Run_State at its last committed progress, preserving the original Event_Realization (Clarification 4).

11. IF the persisted progress or Event_Realization of a recovered Run cannot be read consistently, THEN THE Backend SHALL change the Run to the failed Run_State and SHALL record the reason.

12. WHEN a paused Run is resumed from recovered progress, THE Simulation_Engine SHALL continue from the last committed progress and SHALL produce the same completed totals as an uninterrupted Run with the same Event_Realization.

13. IF a Start request arrives for a Run that has already started, THEN THE Backend SHALL reject the duplicate and create no additional Run.

14. IF a completion write is repeated through repeated clicks, browser reconnection, or a second browser tab, THEN THE Persistence_Layer SHALL create exactly one completion record.

15. THE Persistence_Layer SHALL keep cancelled and failed Runs identifiable and SHALL exclude them from forecasting history.

16. THE Backend SHALL keep future Event_Realization events internal to the Simulation_Engine.

17. THE Backend SHALL serve only revealed events to the live display.

18. THE Persistence_Layer SHALL use a single local SQLite database with foreign keys enabled and transactions for multi-record writes.

19. THE Persistence_Layer SHALL identify configuration snapshots, Plans, predictions, Run states, package events, correction assignments, equipment events, and final summaries by stable IDs and schema versions.

20. IF a write is interrupted, THEN THE Persistence_Layer SHALL leave the database in a consistent state without partial completion records.

21. THE Persistence_Layer SHALL label each Generated_Production_Run as generated and as a simulation run, and SHALL treat a Generated_Production_Run that followed the forecast-before-execution workflow as a completed production Run for Comparable_Run selection (Clarification 19).

### Requirement 12: History Retention and Window Selection

**User Story:** As a Planner, I want a configurable analysis window while all history is kept, so that I can compare recent trends without losing old runs.

#### Acceptance Criteria

1. THE Persistence_Layer SHALL retain every completed Run.

2. THE Frontend SHALL provide a History_Window selector with values from 5 through 20.

3. THE Forecaster SHALL use the selected value as the comparison and training window length.

4. THE Forecaster SHALL select the latest Comparable_Runs in completion order.

5. THE Forecaster SHALL use the available Comparable_Runs up to the selected window length, and THE Frontend SHALL display the actual number of Comparable_Runs used, including when it is fewer than the selected window (Clarification 19).

6. THE Forecaster SHALL treat a Run as a Comparable_Run only when package volume, line speed, Staffing_Configuration, distributions, interruption configuration, and engine major version match those of the Plan being forecast (Clarification 10).

7. THE Forecaster SHALL compare the Line_Operator count and the Correction_Worker count of each candidate Run with the Staffing_Configuration of the Plan, so that Runs with a different Correction_Worker count are not Comparable_Runs (Clarification 10).

8. THE Forecaster SHALL exclude cancelled, failed, running, paused, and planned Runs from the History_Window.

9. THE Forecaster SHALL exclude Replays and What_If_Scenarios from the History_Window (see Requirement 24).



10. THE GhostShift SHALL treat storage limits, export, and deletion of completed history as out of scope for this version (Clarification 12).

11. THE Forecaster SHALL include Generated_Production_Runs that meet the Comparable_Run criteria in the History_Window (Clarification 19).

### Requirement 13: Neural Forecast

**User Story:** As a Planner, I want a small local neural network forecast, so that I can see whether it predicts the next run better than a simple average.

#### Acceptance Criteria

1. THE Forecaster SHALL implement the Neural_Forecast with scikit-learn `MLPRegressor`. **[PROPOSED WORKING ASSUMPTION PD-5]**

2. THE Forecaster SHALL configure one hidden layer of four tanh units, the L-BFGS solver, `alpha=1.0`, `max_iter=2000`, `early_stopping=False`, and a fixed model seed, and SHALL keep this configuration fixed for the initial evaluation. **[PROPOSED WORKING ASSUMPTION PD-5]**

3. THE Forecaster SHALL standardize inputs and targets using statistics fitted only on the current training window.

4. THE Forecaster SHALL form each training example from a consecutive pair of Comparable_Runs, so that a window of five Runs yields four examples.

5. THE Forecaster SHALL use as inputs, from the preceding completed Run, the Affected_Package count, correction effort in minutes, and total equivalent equipment delay in minutes (full-stop minutes plus Equivalent_Slowdown_Loss minutes).

6. THE Forecaster SHALL predict the next Run's Affected_Package count, correction effort, full-stop minutes, Equivalent_Slowdown_Loss minutes, and complete-run finish minutes.

7. THE Forecaster SHALL supply the most recent observed Run as the input for the next forecast.

8. IF fewer than five Comparable_Runs exist, THEN THE Frontend SHALL show historical accumulation and any available Baseline_Forecast and SHALL mark the Neural_Forecast as unavailable due to insufficient history.

9. IF the model fit fails or emits a convergence warning, THEN THE Frontend SHALL display the error or warning.

10. IF a fallback prediction is used, THEN THE Forecaster SHALL record and display the fallback's actual identity.

11. THE Frontend SHALL display small-sample status for the forecast, including the number of training examples, and SHALL identify the neural evaluation as experimental.

12. THE Forecaster SHALL receive only historical summaries and known planning inputs.

### Requirement 14: Baseline, Physical Bounds, and Category Forecast

**User Story:** As a Planner, I want both forecasts held to the same physical limits, so that predictions are plausible and comparable.

#### Acceptance Criteria

1. THE Forecaster SHALL calculate the Baseline_Forecast as the arithmetic mean of each of the five predicted outcomes over the selected History_Window.

2. THE Forecaster SHALL apply the same bounds to the Neural_Forecast and the Baseline_Forecast.

3. THE Forecaster SHALL bound expected Affected_Package count within 100 to 200.

4. THE Forecaster SHALL bound predicted correction effort within 2 minutes × expected Affected_Package count and 5 minutes × expected Affected_Package count.

5. THE Forecaster SHALL bound predicted full-stop minutes and Equivalent_Slowdown_Loss minutes to be nonnegative.

6. WHERE the default Interruption configuration is in use, THE Forecaster SHALL limit total equivalent equipment delay to 60 minutes. **[PROPOSED WORKING ASSUMPTION PD-3]**

7. IF the sum of predicted delay components exceeds the delay bound, THEN THE Forecaster SHALL scale the delay components down proportionally.

8. THE Forecaster SHALL derive predicted line finish from the Ideal_Line_Duration and the predicted equivalent delays. **[PROPOSED WORKING ASSUMPTION PD-2]**

9. THE Forecaster SHALL bound predicted complete-run finish, in minutes, using predicted line finish, predicted correction effort E in minutes, and the Correction_Worker count r of the Plan, as follows: minimum_finish = max(predicted_line_finish, E / r), and maximum_finish = predicted_line_finish + E (Clarification 14).

10. THE Forecaster SHALL apply the bound of criterion 9 equally to the Neural_Forecast and the Baseline_Forecast (Clarification 14).

11. THE Frontend SHALL state the minimum and maximum bound used, and the Methodology_Panel SHALL explain that the maximum bound is conservative when r is greater than 1 (Clarification 14).

12. THE Forecaster SHALL preserve raw predictions, adjusted predictions, and the reason for each adjustment, including each adjustment made by the bound of criterion 9 (Clarification 14).

13. THE Forecaster SHALL use the bounded predictions for primary evaluation and SHALL retain the raw predictions for inspection (Clarification 19).

14. THE Forecaster SHALL distribute predicted total defects across Error_Categories using the observed category shares over the same History_Window.

15. THE Forecaster SHALL preserve fractional expectations in calculations and round only for display.

16. THE Frontend SHALL state the category forecast method next to the category chart.

17. WHEN a Plan has one Correction_Worker, a predicted correction effort of 600 minutes, and a raw complete-run finish prediction of 400 minutes, THE Forecaster SHALL adjust the finish prediction to at least 600 minutes and SHALL record the raw 400-minute value and the adjustment reason (Clarification 14).

### Requirement 15: Forecast Archive and Evaluation

**User Story:** As a Planner, I want forecast accuracy measured only on predictions made before each run, so that the comparison between methods is honest.

#### Acceptance Criteria

1. THE Persistence_Layer SHALL store, for each forecast, the model parameters, fitted scaling values, training-run IDs, library versions, forecast time, configuration fingerprint, Forecast_Fingerprint, raw and final predictions, and any fitting warning.

2. WHEN a model is retrained, THE Persistence_Layer SHALL leave all archived predictions unchanged.

3. THE Forecaster SHALL evaluate only saved forecasts that were made before their Target_Runs started.

4. THE Forecaster SHALL include a Target_Run in the method comparison only when both the Neural_Forecast and the Baseline_Forecast were saved before that Target_Run executed (Clarification 9).

5. THE Forecaster SHALL calculate signed error as actual minus predicted and absolute error, each in the metric's units.

6. THE Forecaster SHALL calculate errors from the bounded predictions of Requirement 14 criterion 13, and SHALL calculate mean absolute error and root mean squared error separately for each of the five predicted outcomes, each expressed in the units of that outcome (Clarification 9).

7. THE Frontend SHALL display, for each outcome and each method, the mean absolute error, the root mean squared error, the units, and the number of Target_Runs evaluated, using the same set of Target_Run IDs for both methods (Clarification 9).

8. WHERE a retrospective training check is performed, THE Forecaster SHALL use walk-forward evaluation and the Frontend SHALL identify it separately from live saved-forecast evaluation.

9. THE Frontend SHALL show which method has the lower recorded error for each outcome on the shared Target_Runs, including when the Baseline_Forecast has the lower error.

10. THE Frontend SHALL state that independent random Run outcomes provide limited predictable information and that the small-sample neural evaluation is experimental (Clarification 9).

11. THE GhostShift SHALL define forecast correctness as: forecasts saved before execution, bounds applied equally, archived predictions unchanged by retraining, error metrics matching arithmetic fixtures, and both methods reported on the same Target_Runs. THE GhostShift SHALL NOT define forecast correctness as the Neural_Forecast outperforming the Baseline_Forecast (Clarification 9).

12. THE Forecaster SHALL prevent a Run's results from entering any training window before that Run is completed (see Requirement 20).

### Requirement 16: Interface Views and Results

**User Story:** As a Planner, I want connected views for planning, live floor, results, and history, so that I can follow a run from plan to comparison.

#### Acceptance Criteria

1. THE Frontend SHALL provide connected views for planning, the live floor, run results, and historical comparison.

2. THE Frontend SHALL apply a dark industrial visual style with one concise header and key operational figures near the top.

3. THE Frontend SHALL use readable fonts, with Barlow and IBM Plex Mono as the candidates (see Requirement 25).

4. THE planning view SHALL show the configuration, the saved Plan, both forecasts, the history count, and a Start control.

5. THE results view SHALL compare Plan, Baseline_Forecast, Neural_Forecast, and actual values for Affected_Package count, labor, delays, and completion.

6. THE results view SHALL include the category distribution and the overtime-versus-staffing comparison.

7. THE history view SHALL support selecting Runs, reviewing recurring categories, comparing trends, and plotting prediction error over successive saved forecasts.

8. THE Frontend SHALL label positive variances explicitly, for example as additional minutes or additional failures.

9. THE Frontend SHALL show a distinct unavailable state for forecasts with insufficient history.

10. THE Frontend SHALL provide table access to every chart's values.

11. THE Frontend SHALL use plain control and status wording understandable to production staff.

12. THE Frontend SHALL label defects as "affected packages" and SHALL reserve the word "failed" for the Run_State.

13. WHILE an Active_Run exists, THE Frontend SHALL disable the Start control and show the status of the Active_Run.

### Requirement 17: Live Floor, Animation, and Playback

**User Story:** As a Planner, I want a live haunted-floor display with playback controls, so that I can watch results unfold without changing them.

#### Acceptance Criteria

1. THE live floor SHALL show moving Packages, Inspection, diversion, correction work, and accepted output.

2. WHEN an Affected_Package is detected, THE Frontend SHALL show a ghost effect tied to its actual Error_Category and event time.

3. THE live accumulator SHALL show each of the eight Error_Category counts, total Affected_Packages, corrective work discovered and completed, Correction_Queue size, and Interruption count.

4. THE live status SHALL show processed count, accepted count, current Line state, simulated time, progress, and overtime status.

5. THE Frontend SHALL provide pause, resume, playback speed, and immediate-finish controls in the playback toolbar of Requirement 30 (Clarification 21).

6. WHEN the Planner selects immediate finish, THE Backend SHALL execute the same Event_Realization schedule as normal playback.

7. THE Frontend SHALL render a manageable moving subset of Packages, and THE Backend SHALL account for every Package.

8. THE Frontend SHALL update counters from all elapsed events, including those whose animations are not drawn.

9. THE Simulation_Engine SHALL keep all operational calculations in the Backend.

10. THE Frontend SHALL render animation from the revealed event stream and the simulated clock.

11. THE GhostShift SHALL produce identical completed totals regardless of playback speed, frame rate, pause and resume, browser resizing, immediate finish, or browser reconnection.

12. WHEN the Planner pauses, THE Frontend SHALL pause the animation and the simulated clock together.

13. WHEN the Planner jumps to the end, THE Frontend SHALL complete animations and summaries consistently with the Backend totals.

14. WHERE reduced-motion mode is enabled, THE Frontend SHALL preserve all information and controls.

### Requirement 18: Responsiveness and Accessibility

**User Story:** As a Planner, I want the application usable on a laptop and a narrow screen, so that I can use it in different settings.

#### Acceptance Criteria

1. THE Frontend SHALL support a normal laptop viewport whose pixel dimensions the Design_Document defines (see Requirement 25).

2. THE Frontend SHALL provide a usable narrow-screen layout whose pixel dimensions the Design_Document defines (see Requirement 25).

3. THE Frontend SHALL honor the operating-system reduced-motion preference.

4. THE Frontend SHALL provide text equivalents of status that is otherwise conveyed only by color or animation.

### Requirement 19: Technical Delivery and Launch

**User Story:** As a Planner on Windows, I want to launch the whole application with one command, so that I can run it locally without extra setup.

#### Acceptance Criteria

1. THE Backend SHALL use Python with FastAPI, SQLite, NumPy, and scikit-learn. **[PROPOSED WORKING ASSUMPTION PD-6]**

2. THE Frontend SHALL use React with TypeScript. **[PROPOSED WORKING ASSUMPTION PD-6]**

3. THE GhostShift SHALL lock dependency versions and document the versions actually used (see Requirement 25).

4. THE Launcher SHALL be `app.py` and SHALL serve a built Frontend through the Backend.

5. WHEN the Planner runs `python app.py`, THE Launcher SHALL open the browser when the server is ready, using the selected project interpreter.

6. THE GhostShift documentation SHALL provide exact Windows setup commands.

7. THE Launcher SHALL listen on port 8765 by default (Clarification 19).

8. IF port 8765 or the configured port is already in use, THEN THE Launcher SHALL display an actionable message naming the port.

9. THE GhostShift setup procedure SHALL build the Frontend once during initial setup, and WHEN the Planner launches GhostShift after setup, THE Launcher SHALL require no Frontend build (Clarification 19).

10. THE GhostShift setup procedure SHALL include, as an early task, a compatibility check of the installed Python 3.14 and Node 25 in an isolated project environment using the actual selected dependencies (Clarification 18).

11. IF the compatibility check finds a failure, THEN THE GhostShift documentation SHALL record each concrete failure, including the package, version, and error, before another runtime is required (Clarification 18).

12. THE GhostShift SHALL use the one selected project interpreter for launch, dependency installation, tests, and hooks (Clarification 18).

13. THE Backend SHALL resolve data paths from the project location.

14. THE GhostShift SHALL keep runtime data outside the public repository's tracked source files.

15. WHEN GhostShift restarts, THE Persistence_Layer SHALL preserve history.

### Requirement 20: Verification

**User Story:** As the Owner, I want verification evidence for each critical behavior, so that I can trust the calculations.

#### Acceptance Criteria

1. THE GhostShift test suite SHALL begin with hand-calculated scheduling fixtures before broader seeded simulations and entry-point checks.

2. THE GhostShift test suite SHALL verify package conservation: exactly 5,000 distinct IDs, mutually exclusive states, and 5,000 accepted at completion.

3. THE GhostShift test suite SHALL verify that every Normal_Production_Run has 100 to 200 Affected_Packages, one category per defect, and category totals equal to the Affected_Package count.

4. THE GhostShift test suite SHALL verify that every Correction_Duration is 120 to 300 seconds and that every service interval uses its assigned duration.

5. THE GhostShift test suite SHALL verify FIFO order and worker concurrency against small hand-calculated fixtures.

6. THE GhostShift test suite SHALL verify the 400-minute (240,000-Tick) Line result in a controlled interruption-free fixture, plus exact full-stop and slowdown examples. **[PROPOSED WORKING ASSUMPTION PD-2]**

7. THE GhostShift test suite SHALL reconcile modeled assigned employee-hours, correction effort, idle time, and employee overtime independently of the production formulas.

8. THE GhostShift test suite SHALL verify the minimum feasible Correction_Worker count using Test_Configurations, including a late-arrival case where the aggregate capacity reference is misleading.

9. THE GhostShift test suite SHALL include a Line-overrun fixture and a late-defect fixture, each built from a Test_Configuration, that produce accurate constraint explanations.

10. THE GhostShift test suite SHALL verify that an identical seed, configuration, and Engine_Version produce identical events and summaries.

11. THE GhostShift test suite SHALL verify that Correction_Worker scenarios reuse the same arrivals, defects, and equipment events.

12. THE GhostShift test suite SHALL verify persistence across restart, pause and resume, repeated Start, duplicate completion, and interrupted writes.

13. THE GhostShift test suite SHALL verify that forecast commit precedes Event_Realization generation and that Run results cannot enter training early.

14. THE GhostShift test suite SHALL verify that standardization excludes future data, that saved predictions survive retraining, and that error metrics match arithmetic fixtures for each outcome.

15. THE GhostShift test suite SHALL verify that different playback speeds, immediate finish, pause and resume, and browser reconnection yield the same completed totals, and SHALL include the playback and recovery tests of Requirement 27.

16. THE GhostShift test suite SHALL verify that a fresh documented Windows setup launches the complete application, opens the browser, and preserves history after restart.

17. WHERE property-based or broad seeded tests improve coverage of conservation, queue, staffing, and replay behavior, THE GhostShift test suite SHALL use them.

18. THE GhostShift verification report SHALL state exact commands, test counts, failures found, corrections made, and remaining limitations.

19. IF a platform check has not been executed, THEN THE GhostShift verification report SHALL mark it as pending verification.

20. THE GhostShift test suite SHALL verify the Run_State transition table, including rejection of every transition not listed in Requirement 11.

21. THE GhostShift test suite SHALL verify that a second Start request is rejected while an Active_Run exists, including while that Active_Run is paused.

22. THE GhostShift test suite SHALL verify that cancellation preserves last committed progress and the original Event_Realization, and that a cancelled Run cannot resume.

23. THE GhostShift test suite SHALL verify recovery after a simulated unexpected shutdown: the Run returns as paused at the last committed progress and completes with totals identical to an uninterrupted Run.

24. THE GhostShift test suite SHALL verify that a Stale_Forecast is rejected at start for each change type (configuration, History_Window length, eligible history IDs), including a start request from a second tab.

25. THE GhostShift test suite SHALL verify the Event_Phase order and every tie-breaking rule of Requirement 23 using hand-calculated fixtures with simultaneous events.

26. THE GhostShift test suite SHALL verify that Replays and What_If_Scenarios leave the History_Window, training data, and forecast evaluation unchanged.

27. THE GhostShift test suite SHALL verify that the neural-versus-baseline comparison uses only Target_Runs with both forecasts saved before execution, and that the metrics report is valid whether the Neural_Forecast or the Baseline_Forecast has the lower error.

28. THE GhostShift test suite SHALL verify the unit conversions of Requirement 26, including 400 minutes with two Line_Operators producing 13.333333 modeled assigned employee-hours.

29. THE GhostShift test suite SHALL verify the completion-time bound of Requirement 14 criterion 9, including the fixture of criterion 17 (one Correction_Worker, 600 correction minutes, raw 400-minute finish, adjusted finish at least 600 minutes), applied to both methods with raw values and adjustment reasons preserved.

30. THE GhostShift test suite SHALL verify Plan_Freeze: target edits succeed while the Run is planned, and a target-edit request after the Run starts is rejected atomically with the original targets, basis, forecasts, and audit history unchanged.

31. THE GhostShift test suite SHALL verify the zero-defect, interruption-free fixtures of Requirement 29.

32. THE GhostShift test suite SHALL verify that an event at exactly 288,000 Ticks is counted in shift throughput.

33. THE GhostShift test suite SHALL verify that a Generated_Production_Run that followed the forecast-before-execution workflow enters the History_Window, and that the displayed Comparable_Run count equals the number actually used.

34. THE GhostShift test suite SHALL verify the compatibility check of Requirement 19 criteria 10 through 12 by running the check in an isolated project environment with the selected dependencies.

### Requirement 21: Milestones, Steering, and Hooks

**User Story:** As the Owner, I want staged deliveries with evidence, so that I can review and steer development.

#### Acceptance Criteria

1. WHEN the Owner approves the directive, THE development process SHALL create Kiro requirements, design, and implementation tasks under `.kiro/specs/`, placing the environment compatibility check of Requirement 19 criterion 10 among the earliest setup tasks (Clarification 18).

2. THE development process SHALL maintain concise steering covering product scope, units, accounting invariants, forecasting isolation, and launch behavior.

3. THE development process SHALL configure supported hooks that run targeted checks when calculation or persistence files change, using the hook schema of the installed Kiro version, with the concrete configuration recorded in the Design_Document (see Requirement 25).

4. WHEN Milestone 1 is delivered, THE GhostShift SHALL include the engine, live interface, persistence, Staffing_Analysis, forecasting, baseline comparison, charts, setup instructions, and initial executable checks, completing all implementation tasks.

5. WHEN Milestone 2 is delivered, THE development process SHALL include the full verification plan results, investigation and correction of observed failures, reruns of affected checks, and reproducible evidence.

6. WHEN Milestone 3 is delivered, THE development process SHALL include improvements to visual clarity, conveyor effects, navigation, loading behavior, responsiveness, and report comprehension, with verified calculations preserved, and an end-to-end demonstration with archived forecasts and history.

7. WHEN each milestone is delivered, THE development process SHALL give the Owner the exact launch command, completed functionality, verification results, and concrete outstanding issues.

8. WHEN a milestone is delivered, THE development process SHALL review Owner feedback before starting the next milestone.

9. IF Kiro finds a demonstrated conflict with the directive, THEN THE development process SHALL propose a correction and explain its effect before changing approved scope.

10. THE development process SHALL record actual Kiro work through specs, steering, hooks, commits, and test results.

### Requirement 22: Submission Preparation

**User Story:** As the Owner, I want a complete Kiroween submission package, so that the project is eligible and judged on all criteria.

#### Acceptance Criteria

1. THE submission package SHALL include a public GitHub repository with source, assets, setup instructions, and a detectable open-source license selected as recorded in the Design_Document (see Requirement 25). The MIT license is the recommended license, pending the dependency and asset license check and Owner approval (Clarification 19).

2. THE repository SHALL include the root `.kiro` directory under version control, containing actual development evidence.

3. THE submission package SHALL document the confirmation of dependency and asset licenses made when the project license was selected.

4. THE submission package SHALL include a publicly visible YouTube demonstration shorter than three minutes.

5. THE demonstration SHALL show the Planner's saved forecast, a live failure and interruption, operational variances, Staffing_Analysis, historical results, and both models' actual errors.

6. THE submission package SHALL include the project description, category selection, and an explanation of Kiro usage that reports only capabilities actually used.

7. THE repository SHALL identify every Generated_Production_Run as generated by this simulator.

8. WHEN the submission is prepared, THE Owner SHALL recheck the current submission form and official rules.

9. THE submission SHALL address the five equally weighted judging criteria: Potential Impact, Technological Implementation, Design, Innovation/Idea, and Presentation.

10. THE submission SHALL be completed by the deadline stated in the directive: December 4, 2026 at 2 p.m. Pacific (5 p.m. Eastern), subject to the Owner's recheck in criterion 8.

### Requirement 23: Deterministic Event Ordering and Tie-Breaking

**User Story:** As a developer, I want a fixed order for simultaneous events, so that queue state, counters, and replays are identical on every run.

#### Acceptance Criteria

1. WHEN more than one event occurs at the same simulated instant, THE Simulation_Engine SHALL process the events in four ordered Event_Phases: (a) complete existing corrections and equipment recoveries, (b) process Package releases and Inspection, (c) begin triggered Interruptions, (d) assign available Correction_Workers to queued Packages (Clarification 3).

2. WHEN more than one correction completes in Event_Phase (a), THE Simulation_Engine SHALL process the completions in ascending Correction_Worker ID order.

3. WHEN an equipment recovery and a correction completion occur at the same instant, THE Simulation_Engine SHALL process the correction completions first and then the recoveries in ascending Interruption event ID order.

4. WHEN more than one Package is released at the same instant in Event_Phase (b), THE Simulation_Engine SHALL process the releases and Inspection in ascending Package ID order.

5. WHEN an equipment recovery ends at an instant at which a release is due, THE Simulation_Engine SHALL complete the recovery in Event_Phase (a) before the release is processed in Event_Phase (b).

6. WHEN more than one Interruption is triggered at the same instant in Event_Phase (c), THE Simulation_Engine SHALL begin the Interruptions in ascending Interruption event ID order.

7. WHEN more than one Package is waiting in the Correction_Queue in Event_Phase (d), THE Simulation_Engine SHALL assign Packages in first-in, first-out order, with ties in arrival instant broken by ascending Package ID.

8. WHEN more than one Correction_Worker is available in Event_Phase (d), THE Simulation_Engine SHALL assign the next queued Package to the available Correction_Worker with the lowest worker ID.

9. THE Simulation_Engine SHALL assign each Interruption an event ID in ascending Checkpoint order.

10. THE Simulation_Engine SHALL apply the same Event_Phase order and tie-breaking rules to normal playback, immediate finish, Replay, recovery after unexpected shutdown, and What_If_Scenarios.

11. THE Simulation_Engine SHALL compare simultaneous instants as equal integer Tick values (Requirement 26), and THE Design_Document SHALL specify the Tick representation (see Requirement 25).

### Requirement 24: Replay and What-If Isolation

**User Story:** As a Planner, I want replays and staffing what-if calculations to reuse the original outcome and stay out of production history, so that the forecast history reflects only real production runs.

#### Acceptance Criteria

1. WHEN a Replay or a What_If_Scenario is executed, THE Simulation_Engine SHALL reuse the original Event_Realization of the Run without drawing new random values (Clarification 8).

2. THE Persistence_Layer SHALL identify any stored Replay or What_If_Scenario result as such and SHALL link the result to the original Run.

3. THE Persistence_Layer SHALL NOT record a Replay or What_If_Scenario as a completed production Run.

4. THE Forecaster SHALL exclude Replay and What_If_Scenario results from the History_Window, training data, and forecast evaluation (Clarification 8).

5. WHEN a Replay or What_If_Scenario completes, THE Persistence_Layer SHALL leave the original Run summary, Plan, and archived forecasts unchanged.

6. THE Frontend SHALL label results from a Replay or What_If_Scenario as not part of production history.

### Requirement 25: Design Decision Records

**User Story:** As the Owner, I want the technical design to record concrete choices with verification methods, so that deferred decisions are settled and checkable before implementation.

#### Acceptance Criteria

1. THE Design_Document SHALL record, for each topic in criteria 2 through 10, the concrete choice made and the method that verifies the choice (Clarification 11).

2. THE Design_Document SHALL record the supported Python and Node.js versions (starting from the installed Python 3.14 and Node 25 per Clarification 18), and the NumPy and scikit-learn versions, together with the supported operating system, the recorded results of the compatibility check, and the replay guarantee that applies to them.

3. THE Design_Document SHALL record the dependency lock mechanism for Python and frontend packages and the method that verifies a clean install reproduces the locked versions.

4. THE Design_Document SHALL record the hook configuration: the hook schema of the installed Kiro version, the trigger for each hook, and the targeted check each hook runs.

5. THE Design_Document SHALL record whether Barlow and IBM Plex Mono are bundled locally, the font licenses, and the method that verifies the Frontend renders with no network access.

6. THE Design_Document SHALL record pixel dimensions for the normal laptop viewport and for the narrow-screen layout, and the method that verifies the layouts at those dimensions.

7. THE Design_Document SHALL record the selected open-source license, the result of the dependency and asset license check, and the location of the license file.

8. THE Design_Document SHALL record the integer Tick representation of simulated time that makes the ordering of Requirement 23 exact, and the test that verifies it.

9. THE Design_Document SHALL record the interval at which a running Run commits progress, and the test that verifies recovery after unexpected shutdown resumes from the last committed progress.

10. THE Design_Document SHALL record the Test_Configuration interface and the method that keeps Test_Configurations out of the Frontend.

11. IF the Design_Document leaves any topic in criteria 2 through 10 without a concrete choice and verification method, THEN THE development process SHALL report the topic to the Owner before implementation begins.

### Requirement 26: Time Units and Conversions

**User Story:** As a developer, I want one fixed time unit and exact conversions, so that every duration, labor figure, and forecast uses consistent numbers.

#### Acceptance Criteria

1. THE Simulation_Engine SHALL store simulated time as integer Ticks at 10 Ticks per second (Clarification 13).

2. THE Simulation_Engine SHALL calculate employee-hours from Ticks as Ticks / 36,000 (Clarification 13).

3. THE Simulation_Engine SHALL calculate forecast minutes from Ticks as Ticks / 600 (Clarification 13).

4. THE Simulation_Engine SHALL represent eight hours as 288,000 Ticks (Clarification 13).

5. THE Simulation_Engine SHALL represent the Ideal_Line_Duration as 240,000 Ticks (Clarification 13). **[PROPOSED WORKING ASSUMPTION PD-2]**

6. WHEN a Run has a 400-minute Line duration and two Line_Operators, THE Simulation_Engine SHALL report modeled assigned line labor of 13.333333 employee-hours (2 × 400 / 60) (Clarification 13). **[PROPOSED WORKING ASSUMPTION PD-1]**

7. THE GhostShift SHALL state every numeric example in the specification, the Methodology_Panel, and the interface in units consistent with criteria 1 through 5.

### Requirement 27: Playback Publication and Reconciliation

**User Story:** As a Planner, I want the live display to stay correct across reconnects and recovery, so that counters and animation always agree with the Backend.

#### Acceptance Criteria

1. THE Backend SHALL publish events to the Frontend only through a Committed_Clock_Position and an Event_Cursor (Clarification 15).

2. WHEN the Frontend reconnects or the Run recovers, THE Frontend SHALL reconcile its displayed state against the authoritative Playback_Snapshot and Event_Cursor from the Backend (Clarification 15).

3. IF the recovery point is earlier than the position the Frontend previously displayed, THEN THE Frontend SHALL replace its displayed counters and queue with the Playback_Snapshot of the recovery point (Clarification 15).

4. WHEN the Frontend receives an event at or before its current Event_Cursor, THE Frontend SHALL ignore the duplicate without changing any counter (Clarification 15).

5. THE Frontend SHALL animate smoothly by buffered interpolation between committed samples, and THE Design_Document SHALL specify the buffering method (Clarification 15).

6. THE GhostShift test suite SHALL verify counters, duplicate events, pause and resume, immediate finish, reconnection, and a recovery point earlier than the previously displayed position (Clarification 15).

### Requirement 28: Plan Freeze

**User Story:** As a Planner, I want the original plan preserved once a run starts, so that planned-versus-actual comparison is trustworthy.

#### Acceptance Criteria

1. WHILE a Run is in the planned Run_State, THE Backend SHALL accept edits to the Plan's target values (Clarification 16).

2. WHEN a Run starts, THE Persistence_Layer SHALL preserve the original targets, selected basis, forecasts, and audit history for planned-versus-actual comparison (Clarification 16).

3. IF a target-edit request arrives after the Run has started, THEN THE Backend SHALL reject the request atomically and leave the Plan, targets, basis, forecasts, and audit history unchanged (Clarification 16).

### Requirement 29: Zero-Defect and Empty-Schedule Handling

**User Story:** As a developer, I want zero-defect, interruption-free fixtures handled safely, so that edge-case calculations never fail or mislead.

#### Acceptance Criteria

1. WHEN a Test_Configuration produces zero Affected_Packages and no Interruptions, THE Simulation_Engine SHALL set T_finish equal to T_line and SHALL set correction effort to zero (Clarification 17).

2. WHEN the Staffing_Analysis runs on a Run with zero Affected_Packages, THE Simulation_Engine SHALL retain the baseline Correction_Worker count of one and SHALL report zero additional employees (Clarification 17).

3. WHEN the Correction schedule is empty (L equals 0), THE Simulation_Engine SHALL calculate correction utilization without division by zero and SHALL report it as 0, and THE Frontend SHALL label the value as "no corrections scheduled" (Clarification 17).

4. THE Simulation_Engine SHALL apply the empty-schedule handling of criterion 3 to every ratio that has L or r × T_finish as a divisor.

### Requirement 30: Playback Speed, Demo Preset, and Warehouse Presentation (Clarification 21)

**User Story:** As a Planner, I want fast, responsive playback on a clear warehouse-style floor, so that I can watch a whole run in about a minute without losing any event or changing any result.

*Superseded in part by Requirement 32 (Clarification 23): the separate Planning and Live Floor views are replaced by the combined Warehouse page.*

#### Acceptance Criteria

1. THE playback speed SHALL be a multiple of real time: at speed s, the simulated clock SHALL advance s simulated seconds (s x 10 Ticks) per wall-second, in the Backend clock and in the Frontend displayed time alike.

2. THE GhostShift SHALL accept the playback speeds 1, 2, 4, 8, 16, 60, 120, 250, and 500, and SHALL keep accepting every speed that was accepted before this amendment.

3. THE Frontend SHALL offer a Demo preset labeled "Demo (500x)" that selects speed 500, and SHALL keep every slower speed selectable.

4. WHEN a Run is started from the Planning view, THE Frontend SHALL request the Demo speed, and THE Planner SHALL be able to change the speed while the Run is running or paused.

5. WHILE the Live Floor shows a running or paused Run, THE Live Floor SHALL show a playback toolbar with Pause or Resume, Finish now, the speed control, and the Demo preset, and the toolbar SHALL be visible without scrolling at every viewport defined by the Design_Document (see Requirement 25).

6. WHEN the Planner pauses, resumes, changes the speed, or finishes, THE toolbar SHALL show the resulting state within 1 wall-second of the Backend response, and THE Backend SHALL remain the authority for the Run_State.

7. THE expected wall duration of playback at a constant speed s SHALL be the simulated duration of the Run divided by s, and THE verification report SHALL compare the measured duration with this expected value.

8. THE Backend SHALL publish every event of the Event_Realization in sequence order at every speed, and THE Frontend SHALL count every published event, including events whose animation is not drawn.

9. THE GhostShift SHALL produce identical completed totals, an identical event sequence, and identical analytical results for the same Root_Seed at every speed and for every sequence of speed changes, pauses, and resumes.

10. THE Live Floor SHALL present a warehouse scene in which Packages move on a conveyor, pass an Inspection gate, are diverted to the Correction_Queue, are corrected at a correction station, and leave as accepted output, and every drawn movement SHALL be derived from revealed simulation events and the displayed simulated time.

11. THE warehouse scene SHALL distinguish normal, affected, and in-correction Packages by shape or marking in addition to color, and SHALL show a ghost effect tied to the actual Error_Category and event time of each detected Affected_Package that is drawn.

12. WHILE playback runs at a speed at which a drawn Package would be visible for less than 0.5 wall-seconds, THE Frontend SHALL draw a representative subset of Packages so that each drawn Package stays visible for at least 0.5 wall-seconds, and the counters SHALL still include every event.

13. THE Live Floor SHALL show status cards (processed, accepted, Line state, simulated time, Run_State, overtime status, connection), the eight Error_Category counters with total Affected_Packages, corrective work discovered and completed, and Correction_Queue size, a legend of Package markings, and a progress bar.

14. THE Planning, Live Floor, Results, and History views SHALL share one visual style: the same color palette, typography, spacing scale, panel treatment, and control states, with body text of at least 14 CSS pixels and text contrast of at least 4.5:1 against its background.

15. THE Frontend SHALL show distinct visual states for enabled, disabled, selected, and focused controls.

16. THE Planning view SHALL state forecast availability in one short sentence per forecast method, and THE Planning and Results views SHALL label plan targets "Target", predictions "Forecast" with the method name, and completed values "Actual".

17. THE Frontend SHALL display only values that come from the Backend or from the revealed event stream, and SHALL show no example, placeholder, or hard-coded operational values.

18. THE changes of this requirement SHALL NOT change the Simulation_Engine, the Event_Realization, the approved operating defaults PD-1 to PD-6, the calculations, the forecasts, the Staffing_Analysis, the stored history, the eight Error_Categories, the units, or the existing API request and response fields.

19. THE verification report SHALL record measured playback performance at the Demo speed: the simulated duration of the measured Run, the expected and measured wall duration from start to completion, the Backend sample commit duration (mean and maximum), the interval between samples received by the browser, and the Live Floor frame rate at the laptop viewport.

### Requirement 31: Introduction, Help, Branding, and Workspace Archive (Clarification 22)

**User Story:** As a Planner, I want a short introduction, help I can open anywhere, and a way to start over without losing my earlier work, so that I can learn the application and run fresh demonstrations safely.

#### Acceptance Criteria

1. THE Frontend SHALL show an introduction on the Planning view of a workspace with no completed Run, stating that GhostShift simulates one shift of 5,000 Packages, that Affected_Packages create correction work, queues, delays, and possible overtime, the view sequence Planning, Live Floor, Results, History, that targets are benchmarks that do not determine outcomes, and that forecasts use simulated history and are experimental. THE introduction SHALL be dismissible and SHALL NOT block any control. *Superseded in part by Requirement 32 (Clarification 23): the introduction on the separate Planning view is replaced by the idle Warehouse preview and the guide.*

2. THE main navigation SHALL provide a control labeled "How to use" on every view that opens help covering plan creation, starting and pausing, playback speed, results, history comparison, starting fresh, the main measures, and forecast availability, operable by keyboard. *Superseded in part by Requirement 32 (Clarification 23): the modal help is replaced by the guide page.*

3. THE header and the introduction SHALL show an original inline SVG logo combining a shipping carton and a ghost motif next to the GhostShift wordmark, with no external asset dependency.

4. THE Planning view SHALL keep the three-step workflow of Requirement 30 with one prominent next action, styled basis choices, a compact summary of the fixed scenario, short availability statuses with longer explanations expandable, and display rounding that does not change stored values. THE Frontend SHALL NOT state that the Neural forecast becomes available after a fixed number of runs.

5. WHEN the Planner confirms Start fresh, THE Backend SHALL copy the current workspace database to an archive with the SQLite backup mechanism, verify the copy, and only then replace the workspace content with an empty, migrated workspace. Plans, Runs, forecasts, evaluation history, and every other stored row SHALL be cleared; the fixed simulation settings, the application configuration, and the artwork SHALL be unchanged.

6. THE Backend SHALL list the archives and SHALL restore a selected archive only after archiving the current workspace in the same way.

7. WHILE a Run is running or paused, THE Backend SHALL reject Start fresh and restore, and THE Frontend SHALL state that the Run must first finish or be cancelled.

8. IF archiving, verification, or initialization fails, THEN THE Backend SHALL leave the current workspace usable and unchanged and SHALL return an error that names the failed step.

9. AFTER a workspace switch, THE Frontend SHALL discard every cached Backend response and selection, so that no plan, forecast, or result of another workspace is shown.

10. "Create next run" SHALL keep all history; only Start fresh and restore change the workspace.

11. THE History and Results charts SHALL order series and legend entries in completion order, and THE History view SHALL show recorded category outcomes separately from the category forecast and its method text.

12. WHILE the Run is paused, THE Live Floor SHALL describe playback as paused and SHALL keep the selected speed.

### Requirement 32: Combined Warehouse Page and How-to-use Guide (Clarification 23)

**User Story:** As a Planner, I want planning and the live warehouse on one page and a full guide as a normal page, so that I can plan, run, and review a shift without switching views and can learn the application in context.

*Supersession.* This requirement supersedes the separate Planning and Live Floor views of Requirement 30 and criteria 31.1 and 31.2. Those criteria remain in this document with a note. All other criteria of Requirements 30 and 31 continue to apply to the Warehouse page.

#### Acceptance Criteria

1. THE main navigation SHALL contain exactly these entries in this order: Warehouse, Results, History, How to use.

2. THE Warehouse page SHALL combine the planning controls and the Live Floor, and SHALL be the single page that holds Plan, Run, and playback interaction.

3. WHILE no Run is active and no saved next Plan exists (Idle state), THE Warehouse page SHALL show the approved static warehouse artwork labeled as an idle preview and a prominent "Plan a shift" action.

4. WHEN the Warehouse page is opened, THE Frontend SHALL NOT itself create a Run or advance the simulation, and an already running Run SHALL continue normally.

5. WHEN the Planner selects "Plan a shift" (Planning state), THE Warehouse page SHALL reveal a compact panel on the same page with the existing target choices, the entered-target fields, and the forecast availability statements.

6. WHEN the Planner saves a Plan (Ready state), THE Frontend SHALL save it through the existing Plan API, SHALL show its key figures, SHALL allow speed selection, and SHALL offer "Start shift".

7. WHILE a Run is running or paused, THE Warehouse page SHALL collapse the planning panel, SHALL emphasize the live warehouse, SHALL keep the saved Plan summary accessible, and SHALL apply the existing Plan freeze rules.

8. WHEN a Run completes (Completed state), THE Warehouse page SHALL keep the completed scene and totals visible and SHALL offer "View results" and "Plan next shift".

9. THE Frontend SHALL reuse the existing planning controls, validation, and Run logic, and SHALL NOT contain a second planning implementation.

10. THE Warehouse page SHALL save targets and forecasts before a Run starts, SHALL accept entered targets when the history is empty, and SHALL disable each unavailable forecast with an explanation.

11. WHEN an existing saved Plan is reviewed and started, THE Frontend SHALL start the Run from that Plan without creating a duplicate Plan.

12. WHEN the Planner navigates between pages, THE Frontend SHALL NOT restart, cancel, or alter a Run, and SHALL retain planning, Run, and playback state across a visit to How to use and back.

13. WHEN the legacy path /planning or /live is opened, THE Frontend SHALL show the matching state of the Warehouse page.

14. WHERE the viewport is a desktop width, THE Warehouse page SHALL give the warehouse scene 70 to 75 percent of the content width with compact statistics beside it.

15. THE Warehouse page SHALL keep every operational count, access to the full Error_Category descriptions, the artwork proportions, and the complete correction station, and SHALL NOT let the legend cover a station label.

16. THE Warehouse page SHALL fit the operational scene, the playback controls, and the essential counters within the viewport at 1366 by 768 pixels, and SHALL allow vertical scrolling for the expanded planning form.

17. WHERE the viewport is narrow, THE Warehouse page SHALL stack its content readably without horizontal page overflow.

18. WHEN the Planner selects "How to use", THE Frontend SHALL open a normal application page, not a modal, with the same header, dark theme, typography, cards, spacing, and responsive styling as the other pages, and with a short contents list, and the guide page SHALL allow vertical scrolling.

19. THE guide SHALL contain these sections: (1) Quick start covering plan, save, start, watch, review, and compare; (2) Planning a shift covering entered targets versus forecasts, required fields, saving, and locking; (3) Operating the warehouse covering package flow, the eight Error_Categories, the Correction_Queue, Interruptions, pause and resume, completion, and playback speed; (4) Understanding Results covering Affected_Packages, correction effort, completion time, line delays, modeled assigned employee-hours, overtime, and staffing comparisons; (5) History and forecasts covering Comparable_Run history, Baseline and Neural availability, successful model fitting, and eligibility for paired evaluation; (6) Workspace controls covering Plan next shift versus Start fresh, confirmation, archiving, restoring, and refusal while a Run is running or paused; (7) Common questions covering unavailable Neural forecasts, zero eligible comparisons, the completed connection status, and playback speed.

20. THE guide SHALL give concise explanations with expandable detail, SHALL use the actual button labels of the implemented workflow, and SHALL read each availability threshold it states from the existing configuration.

21. THE guide SHALL state that sufficient history does not guarantee a successful Neural fit, and SHALL distinguish simulated outcomes, forecasts, and saved targets.

22. THE guide SHALL make the existing archive, Start fresh, and restore controls reachable, and THE Backend behavior of those controls SHALL remain as specified in Requirement 31.

23. THE changes of this requirement SHALL NOT change the Simulation_Engine, the calculations, the forecasts, the Staffing_Analysis, the approved operating defaults PD-1 to PD-6, the 5,000-Package scenario, or the Backend APIs, SHALL NOT redesign the Results or History views, SHALL NOT change the logo or the warehouse artwork, and SHALL NOT add dependencies, decorative animation, or analytics.

## Disposition of Outstanding Decisions

Each item below was listed as an open decision in the first draft of this document. Every item has exactly one disposition: Resolved by owner (with clarification number), Resolved by requirement, Deferred to design (with topic), or Remains a proposed working assumption.

| ID | Topic | Disposition | Detail |
| --- | --- | --- | --- |
| OD-1 | Interruption trigger timing | Resolved by owner (Clarification 2) | Release from the Line and arrival at Inspection are the same simulated instant. Requirements 4.1 and 6.1 apply this. |
| OD-2 | Simultaneous event ordering | Resolved by owner (Clarification 3) | Four Event_Phases with tie-breaking by Package ID, worker ID, and event ID. Requirement 23 states the rules and Requirement 20.25 requires tests. |
| OD-3 | Three-person workforce versus roles | Remains a proposed working assumption | PD-1 (two Line_Operators and one Correction_Worker) stays proposed. Requirements 1.2, 6.12, 8.2, 8.6, and 9.1 carry the tag. |
| OD-4 | 100–200 versus 2–4%, and "normal" | Resolved by owner (Clarification 6) | A Normal_Production_Run is the standard 5,000-package scenario. Requirements 1.4, 1.11, and 2.2 apply this. |
| OD-5 | Run state transitions | Resolved by owner (Clarification 4) | Requirement 11 defines the transitions, cancellation, and recovery after unexpected shutdown. |
| OD-6 | Stale forecast rule | Resolved by owner (Clarification 5) | Changes to configuration, History_Window length, or eligible history IDs invalidate the forecast, checked atomically at start. Requirements 10.12 through 10.14 apply this. |
| OD-7 | Concurrent runs | Resolved by owner (Clarification 4) | One Active_Run at a time, and a paused Run remains active. Requirements 10.15 and 11.4 apply this. |
| OD-8 | Shift-end throughput | Resolved by owner (Clarification 7) | Shift throughput is accepted Packages at 288,000 Ticks (28,800 seconds) divided by eight, and events at exactly 288,000 Ticks are counted (Clarification 19). Requirement 8.7 applies this. |
| OD-9 | "Awaiting inspection" state | Resolved by owner (Clarification 2) | The state includes every Package that has not yet reached Inspection. Requirement 4.7 applies this. |
| OD-10 | License choice | Deferred to design (license selection and dependency and asset license check); MIT is the recommended license pending the license check and Owner approval (Clarification 19) | Requirements 22.1 and 25.7 require the concrete choice and its verification. |
| OD-11 | Dependency and runtime versions | Deferred to design (supported runtime versions and dependency locks); the installed Python 3.14 and Node 25 are checked early in an isolated environment (Clarification 18) | Requirements 19.10 through 19.12, 25.2, and 25.3 require the check, concrete versions, lock mechanism, and verification. |
| OD-12 | Supported replay environment | Deferred to design (supported environment and replay guarantee) | Requirements 5.6 and 25.2 require the definition and verification. |
| OD-13 | Hook schema | Deferred to design (hook configuration) | Requirement 25.4 requires schema, triggers, and checks. |
| OD-14 | Font bundling and offline use | Deferred to design (font bundling) | Requirement 25.5 requires the choice, licenses, and an offline check. |
| OD-15 | Viewport targets | Deferred to design (viewport targets) | Requirements 18.1, 18.2, and 25.6 require pixel dimensions and verification. |
| OD-16 | Submission deadline | Resolved by requirement | Requirement 22.8 requires the Owner to recheck the official rules, and Requirement 22.10 ties the deadline to that recheck. |
| OD-17 | Terminology collision (failed package versus failed Run_State) | Resolved by requirement | The Glossary defines Affected_Package, and Requirement 16.12 requires the interface to reserve "failed" for the Run_State. |
| OD-18 | Forecast input choice and quality threshold | Resolved by owner (Clarification 9) | No acceptance threshold requires the neural model to beat the baseline. Requirement 15.11 defines correctness criteria, and the small-sample experimental status is retained in Requirements 13.11 and 15.10. |
| OD-19 | Bound at line finish | Resolved by owner (Clarification 10), superseded by Clarification 14 | The bound is now minimum_finish = max(predicted_line_finish, E / r) and maximum_finish = predicted_line_finish + E, applied to both methods. Requirements 14.9 through 14.11 apply this. |
| OD-20 | Infeasibility under default parameters | Resolved by owner (Clarification 6) | Line-overrun and late-arrival fixtures use engine-level Test_Configurations. Requirements 9.15, 20.8, and 20.9 apply this. |
| OD-21 | Correction worker idle time at start | Resolved by owner (Clarification 7) | Correction_Workers are assigned from time zero through T_finish, including initial idle time. Requirements 8.3 and 8.4 apply this. |
| OD-22 | Category probabilities | Resolved by owner (Clarification 6) | The eight probabilities stay equal in this version with no mechanism to change them. Requirement 2.5 applies this. |
| OD-23 | Storage limit, export, and deletion | Resolved by owner (Clarification 12) | All completed history is retained. Storage management is out of scope for this version. Requirement 12.10 applies this. |

Additional clarifications and where they are applied:

| Clarification | Applied in |
| --- | --- |
| 1: PD-1 through PD-6 remain proposed working assumptions | Introduction, section "Proposed Working Assumptions During Design Review", Requirement 1.10, and the tag on each dependent criterion |
| 8: Replays and what-if calculations reuse the original realization and stay outside training history | Requirements 5.4, 12.9, and 24 |
| 10: Matching staffing configurations determine comparable history | Requirements 12.6 and 12.7 |
| 11: Technical choices are settled in the design | Requirement 25 |
| 13: Ticks, conversions, and unit-consistent examples | Glossary, Requirements 1.3, 6.19, 7.8, 8, 9, 23.11, 25.8, and 26 |
| 14: Completion-time forecast bound | Requirements 14.9 through 14.12 and 14.17, and Requirement 20.29 (replaces the former conservative-bound text of OD-19, Clarification 10) |
| 15: Playback and recovery reconciliation | Requirement 27 and Requirement 20.15 |
| 16: Plan freeze | Requirements 10.3 and 10.11, Requirement 28, and Requirement 20.30 |
| 17: Zero-defect and empty-schedule fixtures | Requirements 8.10 and 29, and Requirement 20.31 |
| 18: Early environment compatibility check | Requirements 19.5, 19.10 through 19.12, 21.1, and 25.2, and Requirement 20.34 |
| 19: Routine choices | Port 8765 and build timing: 19.7 through 19.9. Generated runs in history: 11.21, 12.11. Inclusive shift end: 8.7. Bounded evaluation: 14.13 and 15.6. Window count: 12.5. Forecast refresh: 10.16 and 10.17. MIT: 22.1. PD-1 through PD-6: the section "Proposed Working Assumptions During Design Review" |
| 20: Editorial consistency | Requirements 11.21, 12.11, and 22.7 (generated production runs replace demonstration history), and Requirement 8.7 (inclusive shift end) |
| 21: Playback speed, Demo preset, and warehouse presentation | Requirement 30 and Requirement 17.5 |
| 22: Introduction, help, branding, and workspace archive | Requirement 31 |

Disposition change: OD-19 (bound at line finish) is superseded by Clarification 14. The earlier conservative upper bound is replaced by minimum_finish = max(predicted_line_finish, E / r) and maximum_finish = predicted_line_finish + E, applied to both methods. Requirements 14.9 through 14.11 apply this.

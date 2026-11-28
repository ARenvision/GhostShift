# Kiro Packaging Line — development directive

ARenvision · Draft for owner review

This directive develops the approved haunted packaging-line concept in the supplied project handoff. It is ready for technical review. Obtain the owner's approval of the proposed engineering defaults in section 2 before transferring the directive to Kiro for implementation.

## 1. Product and development objective

Build a complete local application that lets a production planner forecast a run, watch the production-floor results unfold, and compare the outcome with the plan. Combine a haunted conveyor visualization with correct production accounting, correction queues, staffing analysis, persistent history, and neural-network forecasting evaluated against a statistical baseline.

The approved operating requirements are 5,000 packages, three baseline employees, an eight-hour shift, package failures between 2% and 4%, individual correction times of 2–5 minutes, eight accepted error categories, equipment interruptions, and analysis of the most recent 5–20 completed runs. Retain all completed history beyond that analysis window.

Use Kiro to implement the application, its tests, and its refinements. Record actual Kiro work through specs, steering, hooks, commits, and test results. The owner reviews the three milestones described below.

## 2. Proposed engineering defaults for owner approval

These choices resolve details left open by the handoff. Treat them as proposals until approved.

| Decision | Proposed default | Consequence |
| --- | --- | --- |
| Baseline roles | Two dedicated line operators and one dedicated correction worker | Corrections can proceed while the conveyor operates or stops |
| Ideal line duration | 400 minutes for 5,000 packages | Nominal throughput is 12.5 packages/minute, leaving 80 minutes within the 480-minute shift |
| Interruption model | Four checkpoints, each with a 50% independent interruption probability | Each run has 0–4 interruptions |
| Additional staffing | Add correction workers while retaining the two line operators | Staffing analysis measures the correction bottleneck and reports any conveyor constraint |
| Forecast model | A small local neural network and a rolling arithmetic-mean baseline | Both produce predictions before the next simulation begins |
| Delivery | A local browser application with Python backend, React interface, and SQLite history | Windows launch opens the application locally and history survives restarts |

The simulation represents an eight-hour production window with continuously available assigned workers. Paid breaks, wages, and overtime premiums require separate assumptions if added later. Report time and labor capacity for this build.

## 3. Technical delivery

Use Python with FastAPI, SQLite, NumPy, and scikit-learn for simulation, persistence, and forecasting. Use React with TypeScript for the interface and conveyor animation. Choose maintained charting and testing packages, lock dependency versions, and document the versions actually used.

The Python entry point is `app.py`. Serve a built frontend through the local backend. Provide exact Windows setup commands and a normal `python app.py` launch that opens the browser when the server is ready. Detect a conflicting port and give an actionable message. Resolve data paths from the project location. Keep runtime data outside the public repository's tracked source files.

Keep operational calculations in the backend. Render animation from the event stream and simulated clock. Animation speed, frame rate, pause, and browser resizing must preserve the same operational results.

Use a single local SQLite database with foreign keys and transactions. Keep configuration snapshots, plans, predictions, run states, package events, correction assignments, equipment events, and final summaries identifiable by stable IDs and schema versions.

## 4. Package generation and accounting

Assign unique package IDs 1–5,000. Draw an integer failed-package count uniformly from 100 through 200 inclusive, then select that many distinct package IDs without replacement. This makes the realized defect rate fall within the approved 2–4% on every normal run.

Assign each affected package exactly one category, using equal probabilities initially.

1. Incorrect shipping label.
2. Missing shipping label.
3. Damaged packaging.
4. Incorrect package weight.
5. Barcode scanning failure.
6. Incorrect package contents.
7. Packaging seal failure.
8. Sorting or routing error.

Draw each correction requirement uniformly in integer seconds from 120 through 300 inclusive. Preserve it in the event record. State the probability distributions in the methodology panel.

Detect a package's defect when it exits the line and enters inspection. Pass an unaffected package to accepted output. Divert an affected package to the correction queue. A successful correction returns it to accepted output. The initial model performs one successful correction per affected package.

For every simulated instant, these states must be mutually exclusive and sum to 5,000. Packages awaiting inspection, accepted packages, queued corrections, and corrections in service. Track processed packages as those that have reached inspection. Track affected packages as detected defects. At completion, processed and accepted counts both equal 5,000, with an empty correction queue.

Use independent seeded random streams for defect selection, categories, correction times, and equipment events. Persist the root seed, generator details, configuration, and engine version. Replay must reproduce the same results in the documented supported environment. Staffing comparisons must reuse the exact defect and interruption realization.

## 5. Equipment interruptions

After packages 1,000, 2,000, 3,000, and 4,000 reach inspection, independently draw whether an interruption occurs. If triggered, select one of these types with equal probability.

| Type | Elapsed duration, uniform integer seconds | Line behavior |
| --- | --- | --- |
| Conveyor jam | 300–720 | Stop |
| Scanner outage | 180–480 | Stop |
| Equipment stoppage | 480–900 | Stop |
| Production slowdown | 600–1,200 | Run at 50% of nominal speed |

An interruption begins after the checkpoint package is released. For stops, release no new packages until recovery. For slowdowns, advance line production at the reduced rate for the sampled elapsed duration, preserving partial package progress. Resume nominal speed afterward. The checkpoint spacing and default maximum durations prevent overlap. Define deterministic ordering for simultaneous releases, correction completions, and interruption transitions.

Correction workers remain available during every interruption. One line operator handles recovery within the modeled stop duration. Both line operators remain assigned and paid through the final line release.

Keep full-stop duration and slowdown duration as distinct metrics. Define equivalent slowdown loss as the sum of elapsed slowdown duration multiplied by one minus its speed factor. For a completed default run, line duration equals 400 minutes plus full-stop time plus equivalent slowdown loss.

Equipment events must have their own event IDs, counts, start and end times, and delay measurements. Their counts do not contribute to package-defect counts.

## 6. Correction queue and labor calculations

Use a first-in, first-out correction queue. A correction worker handles one package at a time and finishes it before taking another. Multiple correction workers can operate concurrently on distinct packages. At a tie, assign the earliest package to the lowest available worker ID.

For each correction, start time is the later of the package arrival and the assigned worker's availability. Finish time is start plus correction duration. Total run completion is the later of the final line release and the last correction finish.

Calculate in seconds internally and convert to minutes or hours at presentation. For `r` correction workers, define `T_line` as line completion, `T_finish` as complete-run finish, and `L` as the sum of correction work. The two line operators leave at `T_line`. Correction workers remain assigned until `T_finish`.

- Correction effort in employee-hours equals `L / 3600`.
- Paid line labor equals `2 × T_line / 3600`.
- Paid correction labor equals `r × T_finish / 3600`.
- Paid correction idle time equals `(r × T_finish − L) / 3600`.
- Elapsed overtime equals `max(T_finish − 28,800, 0) / 3600`.
- Employee overtime equals `[2 × max(T_line − 28,800, 0) + r × max(T_finish − 28,800, 0)] / 3600`.
- Shift throughput equals accepted packages at 28,800 seconds divided by eight hours.
- Line availability equals `(T_line − full_stop_seconds) / T_line`.
- Line schedule efficiency equals `24,000 / T_line`.
- Correction utilization equals `L / (r × T_finish)`.

Label each measure with its units and definition. Schedule efficiency reflects the chosen ideal duration. Label availability and schedule efficiency explicitly in the interface.

## 7. Overtime versus additional staffing

After a run, display the result for the original three-person workforce, including elapsed completion, employee overtime, corrective effort, queue peak, and accepted packages at shift end.

For additional staffing, rerun the deterministic correction schedule against the original arrivals and work requirements. Search correction-worker counts from one through the number of defective packages. Report the smallest integer count that finishes within 480 minutes. Additional employees equal that count minus one. Include the resulting total workforce, completion time, paid labor, and correction utilization.

Check conveyor and arrival feasibility first. If the final line release exceeds shift end, or a defective package arrives too late to finish its own correction by shift end, display the specific constraint. A correction-worker increase cannot resolve either constraint under these operating assumptions. Avoid presenting a staff count as sufficient when the schedule remains infeasible.

The aggregate lower bound `ceil(L / 28,800)` is a capacity reference. Establish the actual staffing result through the arrival-aware schedule. More correction workers can reduce queue waiting while leaving individual correction durations and line throughput fixed.

Show this analysis as an after-run comparison using known outcomes. Keep recommendations based on forecasts labeled as estimates. Any comparison of money requires an explicit future wage model.

## 8. Planner workflow and persistent run history

At planning time, let the user review configuration, the eight-hour target, selected history length, and forecast availability. The user's plan may use either forecast or entered target values. Record the selected basis and any user changes.

Use this sequence for every run.

1. Read a consistent snapshot of completed historical runs.
2. Train the eligible neural model and calculate the baseline forecast.
3. Save the plan, both forecasts or their availability reasons, history IDs, configuration, and model details in a committed transaction.
4. Start the new run and generate its random outcome events only after that commit succeeds.
5. Advance the simulated clock, persist progress, and reveal events as their times arrive.
6. Commit completion records and summaries atomically.
7. Join actual outcomes to the already saved plan and predictions for evaluation.

Lock each run's configuration once started. Prevent duplicate starts and duplicate completion records from repeated clicks, browser reconnection, or a second tab. A forecast becomes stale if its configuration or relevant history changes before starting. Refresh it before allowing execution.

Use explicit planned, running, paused, completed, cancelled, and failed states. Support resuming a persisted paused run after restart. Store the clock position and immutable event realization so resuming preserves the original outcome. Cancelled and failed runs remain identifiable and excluded from forecasting history.

Keep future simulation events internal to the engine. Forecasting receives historical summaries and known planning inputs. Serve only revealed events to the live display. Store the seed for reproducibility and exclude it from prediction features.

Retain every completed run. The 5–20 selector controls the comparison and training window. Display the actual eligible count if fewer comparable runs exist. Keep separately generated demo histories labeled as simulation runs.

## 9. Forecast specification

Implement a local, regularized multilayer perceptron with scikit-learn `MLPRegressor`. Start with one hidden layer of four tanh units, L-BFGS optimization, `alpha=1.0`, `max_iter=2000`, `early_stopping=False`, and a fixed model seed. Standardize inputs and targets using statistics fitted only on each training window. Keep this configuration fixed for the initial evaluation.

Define comparable history as completed runs with matching package volume, line speed, staffing, distributions, interruption configuration, and engine major version. Select the latest 5–20 comparable runs in completion order. Each consecutive pair is one training example. A window of five runs provides four transitions, which is a very small experimental training set.

Use three inputs from the preceding completed run. Failed-package count, correction effort in minutes, and total equivalent equipment delay in minutes. Predict the next run's failed-package count, correction effort, full-stop minutes, equivalent slowdown-loss minutes, and complete-run finish minutes. The most recent observed run supplies the inputs for the next forecast.

The comparison model predicts the arithmetic mean of those same five outcomes over the same selected history window. Before five eligible runs, show historical accumulation and any available baseline forecast, with the neural forecast marked as unavailable due to insufficient history. A model fitting error or convergence warning must remain visible. Preserve any fallback's actual identity.

Apply documented physical bounds equally to both methods. Expected failures must be within 100–200, correction effort within 2–5 minutes multiplied by expected failures, and equipment delays nonnegative. Under default interruption bounds, total equivalent equipment delay is at most 60 minutes. Scale down predicted delay components proportionally if their sum exceeds that bound. Derive line finish from ideal duration and the predicted equivalent delays. Bound predicted complete-run finish between line finish and line finish plus all corrective effort. This conservative upper bound allows for work arriving late and indivisible correction jobs. Preserve raw predictions, adjusted predictions, and adjustment reasons.

For category forecasts, distribute predicted total defects using observed category shares over the same history window. State this method alongside the category chart. Preserve fractional expectations in calculations and round only for display.

Store model parameters, fitted scaling values, training-run IDs, library versions, forecast time, configuration fingerprint, raw and final predictions, and any fitting warning. Archive the predictions themselves so later retraining cannot change historical forecast scores.

Evaluate only saved forecasts made before their target runs started. Report actual-minus-predicted signed error and absolute error in each metric's units. Across eligible scored runs, report mean absolute error and root mean squared error, with the number of evaluated forecasts. Use walk-forward evaluation for any retrospective training checks and clearly identify those separately from live saved forecasts.

Independent random run outcomes provide limited predictable information. Present model performance on the generated runs honestly. The interface must make small-sample status visible. Show whichever method performed better on the actual recorded errors.

## 10. Interface, animation, and analysis

Use a dark industrial interface with one concise header and the key operational figures visible near the top. Use established readable fonts, such as Barlow and IBM Plex Mono. Keep controls and status text understandable to production staff.

Provide connected views for planning, the live floor, run results, and historical comparison.

- Planning shows configuration, the saved plan, both forecasts, history count, and a Start control.
- The live floor shows moving packages, inspection, diversion, correction work, and accepted output. Affected packages trigger a ghost effect tied to their actual category and event time.
- A live accumulator shows each of the eight error counts, total affected packages, corrective work discovered and completed, queue size, and equipment interruptions.
- Live status includes processed and accepted counts, current line state, simulation time, progress, and overtime status.
- Controls include pause, resume, playback speed, and an immediate finish option that executes the same event schedule.
- Results compare plan, baseline forecast, neural forecast, and actual for failures, labor, delays, and completion. Include category distribution and overtime-versus-staffing comparisons.
- History supports selecting runs, reviewing recurring categories, comparing trends, and plotting prediction error over successive saved forecasts.

Render a manageable moving subset of packages while accounting for every package through the backend. Counters update from all elapsed events. Reduced-motion mode preserves all information and controls. Pause animation and the operational clock together. Complete animations and summaries consistently when jumping to the end.

Explain positive variances with explicit labels such as additional minutes or additional failures. Use a distinct unavailable state for forecasts with insufficient history. Preserve table access to chart values. Support a normal laptop viewport and a usable narrow-screen layout.

## 11. Verification Kiro must implement and run

Start with hand-calculated scheduling fixtures, then broaden to seeded simulations and application entry-point checks.

| Area | Required evidence |
| --- | --- |
| Package conservation | Exactly 5,000 distinct IDs, mutually exclusive package states, and 5,000 accepted at completion |
| Defects | Every normal run has 100–200 affected packages, one category per defect, and category totals matching affected count |
| Corrections | Every work requirement is 120–300 seconds and every service interval uses the assigned duration |
| Queues | FIFO and worker concurrency verified against small hand-calculated fixtures |
| Time | Ideal 400-minute line result in a controlled interruption-free fixture, plus exact stop and slowdown examples |
| Labor | Paid labor, corrective effort, idle time, and employee overtime reconciled independently |
| Staffing | Minimum feasible worker count verified, including a late-arrival case where aggregate labor capacity is misleading |
| Infeasibility | Explicit line-overrun and late-defect fixtures produce accurate constraint explanations |
| Replay | Identical seed, configuration, and engine produce identical events and summaries |
| Comparisons | Worker-count scenarios reuse the same arrivals, failures, and equipment events |
| Persistence | Restart, pause/resume, repeated Start, duplicate completion, and interrupted writes preserve consistency |
| Forecast ordering | Tests prove forecast commit precedes event generation and results cannot enter training early |
| Model evaluation | Standardization excludes future data, saved predictions survive retraining, and error metrics match arithmetic fixtures |
| Playback | Different speeds, immediate finish, pause/resume, and browser reconnection yield the same completed totals |
| Entry point | Fresh documented Windows setup launches the complete application, opens the browser, and preserves history after restart |

Use property-based or broad seeded tests where they improve conservation, queue, staffing, and replay coverage. Report exact commands, test counts, failures found, corrections made, and remaining limitations. Treat an unexecuted platform check as pending verification.

## 12. Kiro milestones and working instructions

After the owner approves this directive, use it to create Kiro requirements, design, and implementation tasks under `.kiro/specs/`. Maintain concise steering for product scope, units, accounting invariants, forecasting isolation, and launch behavior. Configure useful supported hooks to run targeted checks when relevant calculation or persistence files change. Use the installed Kiro version's supported hook schema.

Milestone 1 delivers the complete working application. Include the engine, live interface, persistence, staffing analysis, forecasting, baseline comparison, charts, setup instructions, and initial executable checks. Continue through all implementation tasks so the reviewer can exercise the complete workflow.

Milestone 2 validates the engineering. Run the full verification plan, investigate observed failures, correct defects, and rerun affected checks. Deliver the results and reproducible evidence.

Milestone 3 refines the product. Improve visual clarity, conveyor effects, navigation, loading behavior, responsiveness, and report comprehension while preserving verified calculations. Perform an end-to-end demonstration with archived forecasts and history.

At each milestone, give the owner the exact launch command, completed functionality, verification results, and concrete outstanding issues. Review owner feedback before moving to the next milestone. Kiro should propose a correction for a demonstrated conflict with this directive and explain its effect before changing approved scope.

## 13. Submission preparation

The official Kiroween rules currently specify December 4, 2026 at 2 p.m. Pacific, equivalent to 5 p.m. Eastern, as the submission deadline. Five equally weighted judging criteria are Potential Impact, Technological Implementation, Design, Innovation/Idea, and Presentation.

Prepare a public GitHub repository with source, assets, setup instructions, a detectable open-source license, and the root `.kiro` directory containing actual development evidence. Preserve `.kiro` in version control. Confirm dependency and asset licenses when selecting the project license.

Prepare a publicly visible YouTube demonstration shorter than three minutes, plus the required project description, category selection, and explanation of Kiro usage. The demonstration should show the planner's saved forecast, a live failure and interruption, operational variances, staffing analysis, historical results, and both models' actual errors. Report Kiro capabilities that were actually used.

Recheck the current submission form and official rules when preparing the submission. Keep the public repository's reproducible demonstration data explicitly identified as generated by this simulator.

## 14. Sources for this draft

- Official competition requirements and judging criteria, checked during preparation. [Kiroween official rules](https://kiroween.devpost.com/rules)
- Kiro requirements, design, tasks, and hook workflow. [Kiro first-project documentation](https://kiro.dev/docs/getting-started/first-project/)
- Persistent project guidance. [Kiro steering documentation](https://kiro.dev/docs/steering/)
- Supported event automation. [Kiro hooks documentation](https://kiro.dev/docs/hooks/)
- Neural-network estimator behavior and small-dataset solver guidance. [scikit-learn MLPRegressor documentation](https://scikit-learn.org/stable/modules/generated/sklearn.neural_network.MLPRegressor.html)

The operating distributions, role allocation, line rate, neural architecture, and scoring workflow are engineering proposals in this directive. They are choices for the simulation and require the owner's review under section 2.

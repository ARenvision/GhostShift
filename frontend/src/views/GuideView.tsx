// Guide page (Requirements 32.18 to 32.22). A normal page with the shared header and styling.
// Availability thresholds come from the configuration, never from literals in this file.
import { useConfig } from "../api/hooks";
import { WorkspaceControls } from "../components/WorkspaceControls";
import { LABOR_LABEL } from "../units";
import "../styles/guide.css";

const SECTIONS = [
  { id: "quick-start", title: "Quick start" },
  { id: "planning", title: "Planning a shift" },
  { id: "operating", title: "Operating the warehouse" },
  { id: "results", title: "Understanding Results" },
  { id: "history", title: "History and forecasts" },
  { id: "workspace", title: "Workspace controls" },
  { id: "questions", title: "Common questions" },
] as const;

function runsText(n: number | undefined): string {
  return n === undefined ? "some completed comparable runs" : `at least ${n} completed comparable run${n === 1 ? "" : "s"}`;
}

export function GuideView({ onSwitched }: { onSwitched: () => void }) {
  const config = useConfig();
  const req = config.data?.forecast_requirements;
  const categories = Object.entries(config.data?.error_categories ?? {}).sort(([a], [b]) => Number(a) - Number(b));

  return (
    <section aria-label="How to use" className="guide-page">
      <h2 className="view-title">How to use GhostShift</h2>

      <nav className="panel guide-contents" aria-label="Contents">
        <ol>
          {SECTIONS.map((s) => (
            <li key={s.id}>
              <a href={`#${s.id}`}>{s.title}</a>
            </li>
          ))}
        </ol>
      </nav>

      <section id="quick-start" className="panel guide-section" aria-labelledby="h-quick-start">
        <h3 id="h-quick-start">Quick start</h3>
        <ol>
          <li>Choose "Plan a shift" on the Warehouse page and enter or copy the five targets.</li>
          <li>Save the plan.</li>
          <li>Choose "Start shift" and watch the warehouse line run.</li>
          <li>When the shift ends, choose "View results".</li>
          <li>Open History to compare completed runs with each other and with their forecasts.</li>
        </ol>
      </section>

      <section id="planning" className="panel guide-section" aria-labelledby="h-planning">
        <h3 id="h-planning">Planning a shift</h3>
        <p>
          A plan holds five targets. You can type them yourself or copy them from a forecast. All five fields are
          required before the plan can be saved.
        </p>
        <details className="details">
          <summary>Entered targets, forecasts, and locking</summary>
          <p>
            Entered targets are your own benchmarks. A forecast is a prediction from completed runs, and copying it
            only fills in the fields. Once the shift starts, the saved plan is locked and its targets no longer
            change. Targets are benchmarks and do not determine outcomes.
          </p>
        </details>
      </section>

      <section id="operating" className="panel guide-section" aria-labelledby="h-operating">
        <h3 id="h-operating">Operating the warehouse</h3>
        <p>
          Packages move along the line. An affected package has one of eight error categories and waits in the
          correction queue for the correction worker.
        </p>
        <details className="details">
          <summary>Error categories, queue, interruptions, and playback</summary>
          {categories.length > 0 ? (
            <ul aria-label="Error categories">
              {categories.map(([k, name]) => (
                <li key={k}>{name}</li>
              ))}
            </ul>
          ) : (
            <p className="muted">The eight error categories are listed here once the configuration loads.</p>
          )}
          <p>
            The correction queue holds affected packages until the correction worker is free. An interruption stops
            or slows the line while a correction is under way. Pause and Resume are on the playback controls.
            The shift is complete when all 5,000 packages are done. Playback speed only changes how fast you
            watch; Demo (500×) is the default and no speed changes any result.
          </p>
        </details>
      </section>

      <section id="results" className="panel guide-section" aria-labelledby="h-results">
        <h3 id="h-results">Understanding Results</h3>
        <p>
          Results shows affected packages, correction effort, completion time, and line delays. Labor is shown as{" "}
          {LABOR_LABEL}, which are modeled figures, not measured or payroll hours.
        </p>
        <details className="details">
          <summary>More about the measures</summary>
          <ul>
            <li>Affected packages: packages with an error that needs correction work.</li>
            <li>Correction effort, full-stop delay, and slowdown loss are in minutes.</li>
            <li>Completion time: when the last package is done. An eight-hour shift is 480 minutes.</li>
            <li>Overtime: time worked beyond the standard shift length.</li>
            <li>Staffing comparison: how other staffing levels would have changed the same shift.</li>
          </ul>
        </details>
      </section>

      <section id="history" className="panel guide-section" aria-labelledby="h-history">
        <h3 id="h-history">History and forecasts</h3>
        <p>
          Forecasts learn from comparable history: completed runs of the same scenario. Baseline needs{" "}
          {runsText(req?.baseline_min_runs)}. Neural needs {runsText(req?.neural_min_runs)} and a successful model
          fit. Sufficient history does not guarantee a successful Neural fit.
        </p>
        <details className="details">
          <summary>Paired evaluation and terms</summary>
          <p>
            A completed run is eligible for paired evaluation only when both forecasts were available for its plan
            before it started, so the two can be compared on the same run.
          </p>
          <p>
            Simulated outcomes are what a run produced. Forecasts are predictions from earlier simulated history and
            are experimental. Saved targets are the benchmarks stored with a plan.
          </p>
        </details>
      </section>

      <section id="workspace" className="panel guide-section" aria-labelledby="h-workspace">
        <h3 id="h-workspace">Workspace controls</h3>
        <p>These controls are also available from "Start fresh / Restore" at the top of Warehouse, including the live view.</p>
        <p>
          "Plan next shift" keeps all history. "Start fresh" is different: it archives the current workspace and
          then clears it. "Restore" brings an archive back after archiving the current workspace. Neither can run
          while a run is running or paused.
        </p>
        <WorkspaceControls onSwitched={onSwitched} />
      </section>

      <section id="questions" className="panel guide-section" aria-labelledby="h-questions">
        <h3 id="h-questions">Common questions</h3>
        <details className="details">
          <summary>Why is the Neural forecast unavailable?</summary>
          <p>
            It needs {runsText(req?.neural_min_runs)} and a successful model fit. It may stay unavailable even with
            enough history.
          </p>
        </details>
        <details className="details">
          <summary>Why are there zero eligible comparisons?</summary>
          <p>
            Paired evaluation needs completed runs whose plans had both forecasts available before the shift
            started. Until then the count stays at zero.
          </p>
        </details>
        <details className="details">
          <summary>Why does the connection say "completed"?</summary>
          <p>The live connection closes by design when the shift ends. "Completed" means the run finished normally.</p>
        </details>
        <details className="details">
          <summary>Does playback speed change the result?</summary>
          <p>No. Speed only changes how fast you watch. Demo (500×) is the default.</p>
        </details>
      </section>
    </section>
  );
}

export default GuideView;

// Live status cards: processed and accepted counts, Line state, simulated time, Run_State, overtime status,
// and connection (Requirements 17.4, 30.13), plus the progress footer. Overtime status is presentation
// derived from simulated time versus the shift length (the shift end is inclusive, so tick SHIFT_TICKS is
// still "at shift end"). It is not an operational result. Every value comes from the caller.
import { SHIFT_TICKS, formatDuration } from "../units";

/** GhostShift models exactly one shift of 5,000 packages. */
export const PACKAGE_COUNT = 5000;

export interface OvertimeStatus {
  readonly overtime: boolean;
  readonly text: string;
}

export function overtimeStatus(ticks: number, lineRunning: boolean): OvertimeStatus {
  if (ticks > SHIFT_TICKS) {
    return { overtime: true, text: `Overtime: +${formatDuration(ticks - SHIFT_TICKS)} past shift end` };
  }
  if (ticks === SHIFT_TICKS) {
    return { overtime: false, text: lineRunning ? "At shift end (not overtime)" : "At shift end, line not running" };
  }
  return { overtime: false, text: `Within shift time (${formatDuration(SHIFT_TICKS - ticks)} remaining)` };
}

export interface StatusBarProps {
  processed: number;
  accepted: number;
  /** Text label for the Line state, for example "Line running". */
  lineLabel: string;
  lineRunning: boolean;
  displayedTicks: number;
  runState: string;
  connection?: string;
  /** The Run has ended; the Line state card shows a neutral completed state. */
  finished?: boolean;
  /** Show the progress bar inside the cards (default). The Live Floor shows it as a footer instead. */
  showProgress?: boolean;
}

export function ProgressFooter({ processed }: { processed: number }) {
  const pct = Math.min(100, Math.floor((processed / PACKAGE_COUNT) * 100));
  return (
    <div className="progress-footer" data-testid="progress-footer">
      <label htmlFor="live-progress">Progress: {pct}% of packages processed</label>
      <progress id="live-progress" value={processed} max={PACKAGE_COUNT} aria-valuetext={`${pct} percent`} />
      <p className="muted small">
        Overtime status is a presentation of simulated time and Line state. Final figures are on the Results view.
      </p>
    </div>
  );
}

export function StatusBar(props: StatusBarProps) {
  const { processed, accepted, lineLabel, lineRunning, displayedTicks, runState, connection, showProgress = true, finished = false } = props;
  const ot = overtimeStatus(displayedTicks, lineRunning);
  return (
    <section aria-label="Run status" data-testid="status-bar" className="status-bar">
      <dl className="status-cards">
        <div className="status-card">
          <dt>Processed packages</dt>
          <dd data-testid="status-processed">
            {processed} of {PACKAGE_COUNT}
          </dd>
        </div>
        <div className="status-card">
          <dt>Accepted packages</dt>
          <dd data-testid="status-accepted">{accepted}</dd>
        </div>
        <div className="status-card" data-state={finished ? "done" : lineRunning ? "ok" : "warn"}>
          <dt>Line state</dt>
          <dd data-testid="status-line">{lineLabel}</dd>
        </div>
        <div className="status-card status-card-time">
          <dt>Simulated time</dt>
          <dd data-testid="status-time">
            {formatDuration(displayedTicks)} of {formatDuration(SHIFT_TICKS)} shift
          </dd>
        </div>
        <div className="status-card">
          <dt>Run state</dt>
          <dd data-testid="status-run-state">{runState}</dd>
        </div>
        <div className="status-card status-card-wide" data-state={ot.overtime ? "warn" : "ok"}>
          <dt>Overtime status</dt>
          <dd data-testid="status-overtime" data-overtime={ot.overtime ? "true" : "false"}>
            {ot.text}
          </dd>
        </div>
        {connection !== undefined && (
          <div className="status-card" data-state={connection === "live" ? "ok" : "warn"}>
            <dt>Connection</dt>
            <dd data-testid="status-connection">{connection}</dd>
          </div>
        )}
      </dl>
      {showProgress && <ProgressFooter processed={processed} />}
    </section>
  );
}

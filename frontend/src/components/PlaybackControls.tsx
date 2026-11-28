// Playback toolbar (Requirements 17.5, 17.12, 17.13, 30.3 to 30.6; DDR-17): Pause, Resume, Finish now,
// a labeled speed select, and the Demo (500x) preset. Speed is presentation only; the Backend owns the
// Run_State. Controls stay visible under reduced motion, and the Demo button exposes aria-pressed.
import type { PlaybackSpeed } from "../api/types";

/** Speed s = s simulated seconds per wall-second. Matches the Backend SPEEDS. */
export const SPEEDS: readonly PlaybackSpeed[] = [1, 2, 4, 8, 16, 60, 120, 250, 500];
export const DEMO_SPEED: PlaybackSpeed = 500;

/** Live Floor playback status line (Requirement 31.12): a paused Run says so and keeps its speed. */
export function speedStatusText(runState: string, speed: number, doneLabel?: string): string {
  if (doneLabel) return `${doneLabel}: playback finished.`;
  if (runState === "paused") return `Paused (${speed}x selected)`;
  return `Playing at ${speedLabel(speed)}`;
}

export function speedLabel(s: number): string {
  return s === DEMO_SPEED ? `${s}x (Demo)` : `${s}x`;
}

export interface PlaybackControlsProps {
  /** Run_State: running, paused, completed, cancelled, ... */
  runState: string;
  speed: number;
  busy?: boolean;
  onPause: () => void;
  onResume: () => void;
  onSpeed: (speed: PlaybackSpeed) => void;
  onFinish: () => void;
  /** Resume gets the primary style while paused (default). The Warehouse banner owns that emphasis instead. */
  emphasizeResume?: boolean;
}

export function PlaybackControls(props: PlaybackControlsProps) {
  const { runState, speed, busy = false, onPause, onResume, onSpeed, onFinish, emphasizeResume = true } = props;
  const running = runState === "running";
  const paused = runState === "paused";
  const live = running || paused;
  const known = SPEEDS.includes(speed as PlaybackSpeed);
  return (
    <div role="toolbar" aria-label="Playback controls" data-testid="playback-controls" className="playback-toolbar">
      <button
        type="button"
        className={`btn ${running ? "btn-primary" : ""}`}
        onClick={onPause}
        disabled={!running || busy}
        aria-label="Pause"
      >
        <span className="btn-icon icon-pause" aria-hidden="true" />
        Pause
      </button>
      <button
        type="button"
        className={`btn ${paused && emphasizeResume ? "btn-primary" : ""}`}
        onClick={onResume}
        disabled={!paused || busy}
        aria-label="Resume"
      >
        <span className="btn-icon icon-play" aria-hidden="true" />
        Resume
      </button>
      <button
        type="button"
        className="btn"
        onClick={onFinish}
        disabled={!running || busy}
        aria-disabled={!running || busy}
        aria-label="Finish immediately"
      >
        <span className="btn-icon icon-stop" aria-hidden="true" />
        Finish now
      </button>
      <span className="toolbar-sep" aria-hidden="true" />
      <label className="toolbar-field">
        <span>Playback speed</span>
        <select
          aria-label="Playback speed"
          value={String(speed)}
          disabled={!live || busy}
          onChange={(e) => onSpeed(Number(e.target.value) as PlaybackSpeed)}
        >
          {!known && <option value={String(speed)}>{speed}x</option>}
          {SPEEDS.map((s) => (
            <option key={s} value={String(s)}>
              {speedLabel(s)}
            </option>
          ))}
        </select>
      </label>
      <button
        type="button"
        className="btn btn-demo"
        onClick={() => onSpeed(DEMO_SPEED)}
        disabled={!live || busy}
        aria-pressed={speed === DEMO_SPEED}
      >
        Demo (500x)
      </button>
      {paused && (
        <p data-testid="finish-paused-note" className="toolbar-note">
          Resume to finish immediately.
        </p>
      )}
    </div>
  );
}

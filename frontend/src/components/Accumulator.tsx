// Live accumulator: the eight category counts, total affected packages, corrective work discovered and
// completed, correction queue size and interruption count. All values come from the counter fold.
// Each category has a shape and a text label next to its color (Requirement 18.4).
import { CATEGORY_STYLES, svgPoints } from "../animation/ghostStyles";
import type { SnapshotCounters } from "../api/types";

export interface AccumulatorProps {
  counters: SnapshotCounters;
  queueSize: number;
  /** Optional category names from /api/config, keyed "1".."8". */
  categoryNames?: Record<string, string>;
}

export function Accumulator({ counters, queueSize, categoryNames }: AccumulatorProps) {
  return (
    <section aria-label="Accumulator" data-testid="accumulator" className="accumulator">
      <h3>Affected packages by category</h3>
      <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {CATEGORY_STYLES.map((s) => {
          const name = categoryNames?.[String(s.category)];
          return (
            <li key={s.category} data-testid={`category-${s.category}`} style={{ display: "flex", gap: "0.5rem" }}>
              <svg width={16} height={16} viewBox="0 0 24 24" aria-hidden="true">
                <polygon points={svgPoints(s.shape, 12, 12, 10)} fill={s.color} stroke="#fff" strokeWidth={1.5} />
              </svg>
              <span>
                {s.label}
                {name ? `: ${name}` : ""}
              </span>
              <strong data-testid={`category-count-${s.category}`}>{counters.by_category[String(s.category)] ?? 0}</strong>
            </li>
          );
        })}
      </ul>
      <dl style={{ margin: "0.5rem 0 0" }}>
        <div>
          <dt>Total affected packages</dt>
          <dd data-testid="acc-affected">{counters.defects_detected}</dd>
        </div>
        <div>
          <dt>Corrective work discovered</dt>
          <dd data-testid="acc-discovered">{counters.defects_detected}</dd>
        </div>
        <div>
          <dt>Corrective work completed</dt>
          <dd data-testid="acc-completed">{counters.corrections_completed}</dd>
        </div>
        <div>
          <dt>Correction queue size</dt>
          <dd data-testid="acc-queue">{queueSize}</dd>
        </div>
        <div>
          <dt>Interruptions</dt>
          <dd data-testid="acc-interruptions">{counters.interruptions_started}</dd>
        </div>
      </dl>
    </section>
  );
}

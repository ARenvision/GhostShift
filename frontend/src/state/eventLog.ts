// Revealed-event log keyed by (epoch, seq). Pure and immutable (DDR-13, Requirements 17.8, 27.4).
import type { PlaybackSnapshot, RunEvent } from "../api/types";

export interface EventLog {
  /** null until the first snapshot reset. */
  readonly epoch: number | null;
  /** Highest stored seq of `epoch`. */
  readonly lastSeq: number;
  readonly events: readonly RunEvent[];
}

export interface SequenceGap {
  /** The seq that should have come next (lastSeq + 1). */
  readonly expectedSeq: number;
  /** The first seq actually received beyond the contiguous run. */
  readonly receivedSeq: number;
}

export interface AppendResult {
  readonly log: EventLog;
  /** Set when a seq beyond lastSeq + 1 arrived; events after the gap are not stored. */
  readonly gap: SequenceGap | null;
  /** Number of events ignored as duplicates (seq <= lastSeq). */
  readonly duplicates: number;
  /** True when the batch belongs to another epoch and was ignored; needs resetFromSnapshot. */
  readonly epochMismatch: boolean;
}

export function emptyEventLog(): EventLog {
  return { epoch: null, lastSeq: 0, events: [] };
}

/** Replaces the log with the snapshot's recent events (reconciliation roll back). */
export function resetFromSnapshot(snapshot: PlaybackSnapshot): EventLog {
  const events = [...snapshot.recent_events]
    .filter((e) => e.seq <= snapshot.event_cursor)
    .sort((a, b) => a.seq - b.seq);
  return { epoch: snapshot.epoch, lastSeq: snapshot.event_cursor, events };
}

/**
 * Appends events in seq order. Events arriving out of order within one batch are sorted first.
 * An event with seq <= lastSeq is a duplicate and is ignored. A seq beyond lastSeq + 1 is a gap:
 * storing stops there and the gap is reported.
 */
export function appendEvents(
  log: EventLog,
  epoch: number,
  incoming: readonly RunEvent[],
): AppendResult {
  if (log.epoch === null || epoch !== log.epoch) {
    return { log, gap: null, duplicates: 0, epochMismatch: true };
  }
  const sorted = [...incoming].sort((a, b) => a.seq - b.seq);
  const added: RunEvent[] = [];
  let lastSeq = log.lastSeq;
  let duplicates = 0;
  let gap: SequenceGap | null = null;
  for (const ev of sorted) {
    if (ev.seq <= lastSeq) {
      duplicates += 1;
      continue;
    }
    if (ev.seq > lastSeq + 1) {
      gap = { expectedSeq: lastSeq + 1, receivedSeq: ev.seq };
      break;
    }
    added.push(ev);
    lastSeq = ev.seq;
  }
  if (added.length === 0) {
    return { log, gap, duplicates, epochMismatch: false };
  }
  return {
    log: { epoch: log.epoch, lastSeq, events: [...log.events, ...added] },
    gap,
    duplicates,
    epochMismatch: false,
  };
}

// Reconciliation (DDR-13 item 5; Requirements 27.2, 27.3, 27.4, 17.11).
// Runs on page load, SSE reconnect, `reset`, CURSOR_AHEAD and sequence gap. Fetches the snapshot
// first, then either rolls back to it or appends the missing events. Pure over an injected fetcher.
import { isApiError } from "../api/client";
import type {
  EventsPage,
  PlaybackSnapshot,
  RunEvent,
  SnapshotCounters,
  SnapshotWorker,
} from "../api/types";
import { clockReducer, initialClockState, type ClockState } from "./clock";
import { fold } from "./countersFold";
import { appendEvents, emptyEventLog, resetFromSnapshot, type EventLog } from "./eventLog";
import { emptySampleStore, type SampleStore } from "./samples";

export interface ReconcileFetcher {
  snapshot(runId: string): Promise<PlaybackSnapshot | null>;
  events(runId: string, after: number, limit: number): Promise<EventsPage>;
}

export interface ReconcileDeps {
  readonly runId: string;
  readonly fetcher: ReconcileFetcher;
  /** Page size for `events` (default 500). */
  readonly pageLimit?: number;
}

export interface LocalState {
  readonly eventLog: EventLog;
  readonly samples: SampleStore;
  readonly clock: ClockState;
  /** Snapshot that the counter fold starts from; null for a planned Run or before the first load. */
  readonly base: PlaybackSnapshot | null;
  readonly counters: SnapshotCounters;
  readonly queue: readonly number[];
  readonly workers: readonly SnapshotWorker[];
  readonly line: PlaybackSnapshot["line"];
  /** Events the scene is rebuilt from after a rollback (snapshot recent_events). */
  readonly sceneEvents: readonly RunEvent[];
  /** Bumped on every rollback: animations must be cleared and rebuilt (task 18.8 consumes it). */
  readonly sceneEpoch: number;
  readonly displayedTicks: number;
}

export type ReconcileKind = "rollback" | "append" | "noop";

export type ReconcileReason =
  | "initial"
  | "planned"
  | "epoch_changed"
  | "cursor_behind"
  | "clock_behind"
  | "cursor_ahead"
  | "sequence_gap"
  | "incomplete_events"
  | "fold_mismatch"
  | "events_appended"
  | "up_to_date";

export interface ReconcileOutcome {
  readonly kind: ReconcileKind;
  readonly reason: ReconcileReason;
  /** Set for fold_mismatch and other anomalies. */
  readonly diagnostic?: string;
}

export interface ReconcileResult {
  readonly state: LocalState;
  readonly outcome: ReconcileOutcome;
}

const ZERO_COUNTERS: SnapshotCounters = {
  awaiting_inspection: 0,
  accepted: 0,
  queued: 0,
  in_service: 0,
  processed: 0,
  defects_detected: 0,
  corrections_completed: 0,
  interruptions_started: 0,
  by_category: {},
};

const IDLE_LINE: PlaybackSnapshot["line"] = { mode: "running", interruption_event_id: null };

export function emptyLocalState(sceneEpoch = 0): LocalState {
  return {
    eventLog: emptyEventLog(),
    samples: emptySampleStore(),
    clock: initialClockState(),
    base: null,
    counters: ZERO_COUNTERS,
    queue: [],
    workers: [],
    line: IDLE_LINE,
    sceneEvents: [],
    sceneEpoch,
    displayedTicks: 0,
  };
}

function rollbackTo(
  local: LocalState,
  snap: PlaybackSnapshot | null,
): LocalState {
  const sceneEpoch = local.sceneEpoch + 1;
  if (snap === null) return emptyLocalState(sceneEpoch);
  const eventLog = resetFromSnapshot(snap);
  return {
    eventLog,
    samples: emptySampleStore(),
    clock: clockReducer(initialClockState(), { type: "snapshot", snapshot: snap }),
    base: snap,
    counters: snap.counters,
    queue: snap.queue,
    workers: snap.workers,
    line: snap.line,
    sceneEvents: eventLog.events,
    sceneEpoch,
    displayedTicks: snap.clock_ticks,
  };
}

export function countersEqual(a: SnapshotCounters, b: SnapshotCounters): boolean {
  const scalar: (keyof Omit<SnapshotCounters, "by_category">)[] = [
    "awaiting_inspection",
    "accepted",
    "queued",
    "in_service",
    "processed",
    "defects_detected",
    "corrections_completed",
    "interruptions_started",
  ];
  for (const k of scalar) if (a[k] !== b[k]) return false;
  const keys = new Set([...Object.keys(a.by_category), ...Object.keys(b.by_category)]);
  for (const k of keys) if ((a.by_category[k] ?? 0) !== (b.by_category[k] ?? 0)) return false;
  return true;
}

function rollbackReason(local: LocalState, s: PlaybackSnapshot): ReconcileReason | null {
  if (local.eventLog.epoch === null) return "initial";
  if (s.epoch !== local.eventLog.epoch) return "epoch_changed";
  if (s.event_cursor < local.eventLog.lastSeq) return "cursor_behind";
  if (s.clock_ticks < local.clock.latestCommittedClock) return "clock_behind";
  return null;
}

export async function reconcile(local: LocalState, deps: ReconcileDeps): Promise<ReconcileResult> {
  const { runId, fetcher } = deps;
  const limit = deps.pageLimit ?? 500;

  const s = await fetcher.snapshot(runId);
  if (s === null) {
    return { state: rollbackTo(local, null), outcome: { kind: "rollback", reason: "planned" } };
  }
  const why = rollbackReason(local, s);
  if (why !== null) {
    return { state: rollbackTo(local, s), outcome: { kind: "rollback", reason: why } };
  }

  // Append path: fetch events after lastSeq up to S.event_cursor.
  let log = local.eventLog;
  let appended = 0;
  while (log.lastSeq < s.event_cursor) {
    let page: EventsPage;
    try {
      page = await fetcher.events(runId, log.lastSeq, limit);
    } catch (e) {
      if (isApiError(e, "CURSOR_AHEAD")) {
        const snap = (e.details.snapshot ?? null) as PlaybackSnapshot | null;
        return {
          state: rollbackTo(local, snap),
          outcome: { kind: "rollback", reason: "cursor_ahead" },
        };
      }
      throw e;
    }
    if (page.epoch !== s.epoch) {
      return {
        state: rollbackTo(local, s),
        outcome: { kind: "rollback", reason: "epoch_changed", diagnostic: "events page epoch differs" },
      };
    }
    const batch = page.events.filter((ev) => ev.seq <= s.event_cursor);
    const r = appendEvents(log, s.epoch, batch);
    if (r.gap !== null) {
      return {
        state: rollbackTo(local, s),
        outcome: {
          kind: "rollback",
          reason: "sequence_gap",
          diagnostic: `expected seq ${r.gap.expectedSeq}, received ${r.gap.receivedSeq}`,
        },
      };
    }
    appended += r.log.events.length - log.events.length;
    const progressed = r.log.lastSeq > log.lastSeq;
    log = r.log;
    if (!progressed || !page.has_more) break;
  }

  const base = local.base;
  if (base === null || log.lastSeq < s.event_cursor) {
    return {
      state: rollbackTo(local, s),
      outcome: {
        kind: "rollback",
        reason: "incomplete_events",
        diagnostic: `reached seq ${log.lastSeq} of ${s.event_cursor}`,
      },
    };
  }

  const folded = fold(base, log.events, s.clock_ticks);
  if (!countersEqual(folded, s.counters)) {
    return {
      state: rollbackTo(local, s),
      outcome: {
        kind: "rollback",
        reason: "fold_mismatch",
        diagnostic: `fold ${JSON.stringify(folded)} != snapshot ${JSON.stringify(s.counters)}`,
      },
    };
  }

  const clock = clockReducer(local.clock, { type: "snapshot", snapshot: s });
  const displayedTicks = Math.min(local.displayedTicks, s.clock_ticks);
  const state: LocalState = {
    ...local,
    eventLog: log,
    clock,
    counters: fold(base, log.events, displayedTicks),
    queue: s.queue,
    workers: s.workers,
    line: s.line,
    displayedTicks,
  };
  return {
    state,
    outcome:
      appended > 0
        ? { kind: "append", reason: "events_appended" }
        : { kind: "noop", reason: "up_to_date" },
  };
}

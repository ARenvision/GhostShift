// Counter fold: snapshot counters plus revealed events after the snapshot cursor whose time is
// at or before the displayed time. Counting only (Requirements 17.8, 17.10, 27.4).
//
// Kind mapping (backend: persistence/timeline_mapping.py KIND_MAP, engine/snapshot.py):
//   release_inspect   clean package accepted at release:
//                     awaiting -1, accepted +1, processed +1
//   defect_detected   awaiting -1, queued +1, processed +1, defects_detected +1,
//                     by_category[ev.category] +1  (category is set only on this kind)
//   correction_start  queued -1, in_service +1
//   correction_end    in_service -1, accepted +1, corrections_completed +1
//   interruption_start interruptions_started +1
//   interruption_end  no counter
import type { PlaybackSnapshot, RunEvent, SnapshotCounters } from "../api/types";

export function fold(
  snapshot: Pick<PlaybackSnapshot, "counters" | "event_cursor">,
  events: readonly RunEvent[],
  displayedTicks: number,
): SnapshotCounters {
  const c = { ...snapshot.counters, by_category: { ...snapshot.counters.by_category } };
  for (const ev of events) {
    if (ev.seq <= snapshot.event_cursor || ev.time_ticks > displayedTicks) continue;
    switch (ev.kind) {
      case "release_inspect":
        c.awaiting_inspection -= 1;
        c.accepted += 1;
        c.processed += 1;
        break;
      case "defect_detected": {
        c.awaiting_inspection -= 1;
        c.queued += 1;
        c.processed += 1;
        c.defects_detected += 1;
        if (ev.category !== null) {
          const key = String(ev.category);
          c.by_category[key] = (c.by_category[key] ?? 0) + 1;
        }
        break;
      }
      case "correction_start":
        c.queued -= 1;
        c.in_service += 1;
        break;
      case "correction_end":
        c.in_service -= 1;
        c.accepted += 1;
        c.corrections_completed += 1;
        break;
      case "interruption_start":
        c.interruptions_started += 1;
        break;
      default:
        break;
    }
  }
  return c;
}

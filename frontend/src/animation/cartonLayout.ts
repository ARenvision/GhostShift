// Carton layout on the warehouse scene (Requirements 17.7, 30.10, 30.12; DDR-17 item 6). Pure: from a
// Scene (derived from revealed events) to carton positions in scene pixels. Presentation only:
// - the Inspection gate shows one carton (the newest being inspected), so cartons never stack there;
// - the Correction_Queue shows at most QUEUE_CAPACITY slots; when more packages wait, the last slot
//   becomes an explicit "+N" overflow marker, and the count comes from the counter fold;
// - every counter still counts every event.
import { INSPECT_X, QUEUE_X, WORKER_X, type Scene, type ScenePackage } from "./deriveScene";
import {
  DIVERT,
  GATE,
  MAIN_EXIT,
  QUEUE_BACK,
  QUEUE_STEP,
  RETURN,
  TO_DESK,
  pathLength,
  pointAt,
  pointAtDistance,
  type Pt,
} from "./warehouseScene";

/** Queue slots that fit on the drawn queue belt and chute. */
export const QUEUE_CAPACITY = Math.floor(pathLength(QUEUE_BACK) / QUEUE_STEP) + 1;

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

export function queueSlot(i: number): Pt {
  return pointAtDistance(QUEUE_BACK, i * QUEUE_STEP) ?? QUEUE_BACK[QUEUE_BACK.length - 1];
}

/** Scene-pixel position of a package that is not waiting in the queue. */
export function placePackage(p: ScenePackage, reduced: boolean): Pt {
  switch (p.stage) {
    case "inspecting":
      return GATE;
    case "diverted":
      return pointAt(DIVERT, (p.x - INSPECT_X) / (QUEUE_X - INSPECT_X));
    case "queued":
      return queueSlot(0);
    case "correcting":
      return pointAt(TO_DESK, reduced ? 1 : (p.x - QUEUE_X) / (WORKER_X - QUEUE_X));
    case "accepted":
      return p.category === null
        ? pointAt(MAIN_EXIT, reduced ? 0.6 : clamp01((p.x - INSPECT_X) / (1 - INSPECT_X)))
        : pointAt(RETURN, reduced ? 0.6 : clamp01((p.x - WORKER_X) / (1 - WORKER_X)));
  }
}

export interface CartonItem {
  p: ScenePackage;
  at: Pt;
}

export interface CartonLayout {
  /** Cartons in painter's order (farther, higher in the image, first). */
  items: CartonItem[];
  /** Waiting packages not drawn in a queue slot (0 when all fit). */
  queueOverflow: number;
  /** Where the overflow marker sits (the slot after the last drawn queue carton), or null. */
  overflowAt: Pt | null;
}

const byArrival = (a: ScenePackage, b: ScenePackage) => a.sinceTicks - b.sinceTicks || a.packageId - b.packageId;

/**
 * Layout of the drawn cartons. queueSize is the Correction_Queue size from the counter fold (packages
 * detected and not yet in correction, including those still travelling down the chute); it decides
 * the overflow count even when the Scene holds only a subset of the waiting packages.
 */
export function layoutCartons(scene: Scene, reduced: boolean, queueSize?: number): CartonLayout {
  const items: CartonItem[] = [];
  let gate: ScenePackage | null = null;
  const queued: ScenePackage[] = [];
  const diverted: ScenePackage[] = [];
  for (const p of scene.packages) {
    if (p.stage === "inspecting") {
      if (gate === null || byArrival(p, gate) > 0) gate = p;
    } else if (p.stage === "queued") {
      queued.push(p);
    } else if (p.stage === "diverted") {
      diverted.push(p);
    } else {
      items.push({ p, at: placePackage(p, reduced) });
    }
  }
  if (gate) items.push({ p: gate, at: GATE });
  // Under reduced motion diverted packages snap straight into the queue; otherwise they ride the chute.
  const waiting = (reduced ? [...queued, ...diverted] : queued).sort(byArrival);
  if (!reduced) for (const p of diverted) items.push({ p, at: placePackage(p, reduced) });
  const onChute = reduced ? 0 : diverted.length;
  const real = Math.max(waiting.length, (queueSize ?? waiting.length) - onChute);
  // Every slot is used when all fit; otherwise the last slot holds the overflow marker.
  const slots = real > QUEUE_CAPACITY ? QUEUE_CAPACITY - 1 : QUEUE_CAPACITY;
  const shown = Math.min(waiting.length, slots);
  waiting.slice(0, shown).forEach((p, i) => items.push({ p, at: queueSlot(i) }));
  const queueOverflow = Math.max(0, real - shown);
  items.sort((m, n) => m.at[1] - n.at[1] || m.at[0] - n.at[0]);
  return { items, queueOverflow, overflowAt: queueOverflow > 0 ? queueSlot(shown) : null };
}

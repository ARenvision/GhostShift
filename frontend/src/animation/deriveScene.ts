// Pure scene derivation: (revealed events, simTime) -> scene (Requirements 17.1, 17.2, 17.7, 17.10).
//
// Kind -> stage mapping (backend persistence/timeline_mapping.py KIND_MAP):
//   release_inspect    inspecting for INSPECT_TICKS, then accepted (exit travel), then gone
//   defect_detected    diverted (travel to the correction queue), then queued; also starts a ghost
//   correction_start   correcting (travel to worker, then at worker)
//   correction_end     accepted (exit travel from the worker), then gone
//   interruption_start / interruption_end   line state only
// The event stream has no "entering" event, so a package first appears when its inspection
// event is revealed.
//
// Coordinates are normalized to 0..1, so the scene never depends on the canvas size.
// The scene holds no counters. Counters come from all elapsed events (`stageCounts`, countersFold).
import type { RunEvent } from "../api/types";
import { TICKS_PER_SECOND, minutesToTicks } from "../units";

export const MAX_MOVING = 60;
export const MAX_GHOSTS = 16;

/** Presentation windows in simulated ticks (1x playback is one simulated minute per wall second). */
export const INSPECT_TICKS = minutesToTicks(1);
export const DIVERT_TICKS = minutesToTicks(1.5);
export const EXIT_TICKS = minutesToTicks(3);
export const GHOST_TICKS = minutesToTicks(5);

/** Presentation windows in simulated ticks for the stages above and the ghost effect. */
export interface PresentationWindows {
  readonly inspect: number;
  readonly divert: number;
  readonly exit: number;
  readonly ghost: number;
}

export const DEFAULT_WINDOWS: PresentationWindows = {
  inspect: INSPECT_TICKS,
  divert: DIVERT_TICKS,
  exit: EXIT_TICKS,
  ghost: GHOST_TICKS,
};

/** DDR-17 item 5: wall-seconds each stage stays on screen at any speed (presentation only). */
export const WALL_SECONDS = { inspect: 0.3, divert: 0.8, exit: 1.6, ghost: 2.5 } as const;
/** Floor of each window in line intervals, so slow speeds still show a populated belt. */
export const FLOOR_INTERVALS = { inspect: 1, divert: 4, exit: 12, ghost: 16 } as const;
/** About this many clean packages are drawn on the exit stretch at once. */
export const TARGET_CLEAN_DRAWN = 12;

/** Windows for a playback speed (simulated seconds per wall-second) and the line interval. */
export function presentationWindows(speed: number, lineIntervalTicks: number): PresentationWindows {
  const s = Math.max(1, speed);
  const li = Math.max(1, lineIntervalTicks);
  const w = (k: keyof typeof WALL_SECONDS) =>
    Math.max(Math.round(WALL_SECONDS[k] * s * TICKS_PER_SECOND), FLOOR_INTERVALS[k] * li);
  return { inspect: w("inspect"), divert: w("divert"), exit: w("exit"), ghost: w("ghost") };
}

/** Draw every k-th clean package (by Package ID) so about TARGET_CLEAN_DRAWN are on screen. */
export function cleanStride(windows: PresentationWindows, lineIntervalTicks: number): number {
  const li = Math.max(1, lineIntervalTicks);
  return Math.max(1, Math.ceil(windows.exit / (li * TARGET_CLEAN_DRAWN)));
}

export const INSPECT_X = 0.4;
export const QUEUE_X = 0.55;
export const WORKER_X = 0.75;
export const LANE_Y = { main: 0.3, queue: 0.6, correction: 0.85 } as const;

export type Stage = "inspecting" | "diverted" | "queued" | "correcting" | "accepted";
export type LineMode = "running" | "stopped" | "slowed" | "interrupted";

export interface ScenePackage {
  packageId: number;
  stage: Stage;
  x: number;
  y: number;
  workerId: number | null;
  /** Error_Category 1..8 for packages that were affected, otherwise null. */
  category: number | null;
  /** Time of the event that put the package in its current stage. */
  sinceTicks: number;
}

export interface SceneGhost {
  packageId: number;
  category: number | null;
  startTicks: number;
  /** simTime - startTicks, within 0 <= age < GHOST_TICKS. */
  ageTicks: number;
}

export interface Scene {
  simTime: number;
  line: { mode: LineMode; interruptionEventId: number | null };
  /** At most MAX_MOVING packages, ordered by package id. */
  packages: ScenePackage[];
  /** At most MAX_GHOSTS active ghosts, ordered by start time then package id. */
  ghosts: SceneGhost[];
  /** The presentation windows used for this scene. */
  windows: PresentationWindows;
}

export interface SceneOptions {
  /** Optional map from interruption event id to its kind, when the caller knows it. */
  interruptionModes?: ReadonlyMap<number, "stopped" | "slowed">;
  /** Presentation windows (default: DEFAULT_WINDOWS). */
  windows?: PresentationWindows;
  /** Draw only clean packages whose ID is a multiple of this (default 1). Counters are unaffected. */
  cleanStride?: number;
}

function lerp(a: number, b: number, p: number): number {
  return a + (b - a) * p;
}

function isOrdered(events: readonly RunEvent[]): boolean {
  for (let i = 1; i < events.length; i++) {
    const a = events[i - 1];
    const b = events[i];
    if (a.time_ticks > b.time_ticks || (a.time_ticks === b.time_ticks && a.seq > b.seq)) return false;
  }
  return true;
}

function ordered(events: readonly RunEvent[]): readonly RunEvent[] {
  if (isOrdered(events)) return events;
  return [...events].sort((a, b) => a.time_ticks - b.time_ticks || a.seq - b.seq);
}

interface PackageTrack {
  kind: string;
  at: number;
  workerId: number | null;
  category: number | null;
}

function place(id: number, t: PackageTrack, simTime: number, w: PresentationWindows): ScenePackage | null {
  const dt = simTime - t.at;
  const base = { packageId: id, workerId: t.workerId, category: t.category, sinceTicks: t.at };
  switch (t.kind) {
    case "release_inspect": {
      if (dt < w.inspect) return { ...base, stage: "inspecting", x: INSPECT_X, y: LANE_Y.main };
      const p = (dt - w.inspect) / w.exit;
      if (p >= 1) return null;
      return { ...base, stage: "accepted", x: lerp(INSPECT_X, 1, p), y: LANE_Y.main };
    }
    case "defect_detected": {
      const p = Math.min(1, dt / w.divert);
      return {
        ...base,
        stage: p < 1 ? "diverted" : "queued",
        x: lerp(INSPECT_X, QUEUE_X, p),
        y: lerp(LANE_Y.main, LANE_Y.queue, p),
      };
    }
    case "correction_start": {
      const p = Math.min(1, dt / w.divert);
      return {
        ...base,
        stage: "correcting",
        x: lerp(QUEUE_X, WORKER_X, p),
        y: lerp(LANE_Y.queue, LANE_Y.correction, p),
      };
    }
    case "correction_end": {
      const p = dt / w.exit;
      if (p >= 1) return null;
      return { ...base, stage: "accepted", x: lerp(WORKER_X, 1, p), y: lerp(LANE_Y.correction, LANE_Y.main, p) };
    }
    default:
      return null;
  }
}

export function deriveScene(events: readonly RunEvent[], simTime: number, options?: SceneOptions): Scene {
  const win = options?.windows ?? DEFAULT_WINDOWS;
  const stride = Math.max(1, Math.floor(options?.cleanStride ?? 1));
  const tracks = new Map<number, PackageTrack>();
  const ghostStarts: SceneGhost[] = [];
  const open = new Map<number, number>(); // interruption id -> start time (insertion order = open order)

  for (const ev of ordered(events)) {
    if (ev.time_ticks > simTime) break;
    switch (ev.kind) {
      case "release_inspect":
      case "defect_detected":
      case "correction_start":
      case "correction_end": {
        if (ev.package_id === null) break;
        const prev = tracks.get(ev.package_id);
        const category = ev.kind === "defect_detected" ? ev.category : (prev?.category ?? null);
        tracks.set(ev.package_id, {
          kind: ev.kind,
          at: ev.time_ticks,
          workerId: ev.worker_id ?? prev?.workerId ?? null,
          category,
        });
        if (ev.kind === "defect_detected" && simTime - ev.time_ticks < win.ghost) {
          ghostStarts.push({
            packageId: ev.package_id,
            category: ev.category,
            startTicks: ev.time_ticks,
            ageTicks: simTime - ev.time_ticks,
          });
        }
        break;
      }
      case "interruption_start":
        if (ev.interruption_event_id !== null) open.set(ev.interruption_event_id, ev.time_ticks);
        break;
      case "interruption_end":
        if (ev.interruption_event_id !== null) open.delete(ev.interruption_event_id);
        break;
      default:
        break;
    }
  }

  const candidates: ScenePackage[] = [];
  for (const [id, track] of tracks) {
    // Representative subset of clean packages at high speed (DDR-17 item 5); affected ones are always drawn.
    if (stride > 1 && track.category === null && track.kind === "release_inspect" && id % stride !== 0) continue;
    const placed = place(id, track, simTime, win);
    if (placed) candidates.push(placed);
  }
  candidates.sort((a, b) => b.sinceTicks - a.sinceTicks || b.packageId - a.packageId);
  const packages = candidates.slice(0, MAX_MOVING).sort((a, b) => a.packageId - b.packageId);

  const ghosts = ghostStarts
    .sort((a, b) => a.startTicks - b.startTicks || a.packageId - b.packageId)
    .slice(-MAX_GHOSTS);

  let interruptionEventId: number | null = null;
  for (const id of open.keys()) interruptionEventId = id;
  const mode: LineMode =
    interruptionEventId === null ? "running" : (options?.interruptionModes?.get(interruptionEventId) ?? "interrupted");

  return { simTime, line: { mode, interruptionEventId }, packages, ghosts, windows: win };
}

export interface StageCounts {
  /** Packages inspected so far (clean accepted plus affected). */
  inspected: number;
  accepted: number;
  /** Affected packages waiting in the Correction_Queue. */
  queued: number;
  /** Affected packages currently being corrected. */
  inCorrection: number;
  /** Affected packages detected. */
  affected: number;
  interruptions: number;
}

/** Counts every elapsed event, whether or not its package is drawn (Requirement 17.8). */
export function stageCounts(events: readonly RunEvent[], simTime: number): StageCounts {
  let clean = 0, detected = 0, started = 0, ended = 0, interruptions = 0;
  for (const ev of events) {
    if (ev.time_ticks > simTime) continue;
    switch (ev.kind) {
      case "release_inspect": clean++; break;
      case "defect_detected": detected++; break;
      case "correction_start": started++; break;
      case "correction_end": ended++; break;
      case "interruption_start": interruptions++; break;
      default: break;
    }
  }
  return {
    inspected: clean + detected,
    accepted: clean + ended,
    queued: detected - started,
    inCorrection: started - ended,
    affected: detected,
    interruptions,
  };
}

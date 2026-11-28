import { describe, expect, it } from "vitest";
import type { RunEvent } from "../api/types";
import { TICKS_PER_MINUTE } from "../units";
import { DIVERT_TICKS, GHOST_TICKS, MAX_MOVING, deriveScene, stageCounts } from "./deriveScene";

let seq = 0;
function ev(kind: string, time_ticks: number, package_id: number | null, extra: Partial<RunEvent> = {}): RunEvent {
  return {
    seq: seq++,
    time_ticks,
    phase: "a",
    kind,
    package_id,
    worker_id: null,
    interruption_event_id: null,
    category: null,
    ...extra,
  };
}

describe("deriveScene", () => {
  it("is pure and deterministic and does not mutate its input", () => {
    const events = [ev("release_inspect", 10, 1), ev("defect_detected", 20, 2, { category: 3 })];
    const copy = JSON.stringify(events);
    const a = deriveScene(events, 100);
    const b = deriveScene(events, 100);
    expect(a).toEqual(b);
    expect(JSON.stringify(events)).toBe(copy);
  });

  it("caps moving packages at MAX_MOVING, keeps the most recent, and counters still count all", () => {
    const n = 200;
    const events: RunEvent[] = [];
    for (let i = 1; i <= n; i++) events.push(ev("defect_detected", i, i, { category: 1 }));
    const scene = deriveScene(events, n);
    expect(scene.packages.length).toBe(MAX_MOVING);
    const ids = scene.packages.map((p) => p.packageId);
    expect(Math.min(...ids)).toBe(n - MAX_MOVING + 1);
    expect(Math.max(...ids)).toBe(n);
    expect(stageCounts(events, n).affected).toBe(n);
    expect(stageCounts(events, n).queued).toBe(n);
  });

  it("starts a ghost exactly at defect_detected with its category", () => {
    const t = TICKS_PER_MINUTE;
    const events = [ev("defect_detected", t, 7, { category: 5 })];
    expect(deriveScene(events, t - 1).ghosts).toEqual([]);
    const at = deriveScene(events, t);
    expect(at.ghosts).toHaveLength(1);
    expect(at.ghosts[0]).toMatchObject({ packageId: 7, category: 5, startTicks: t, ageTicks: 0 });
    expect(deriveScene(events, t + GHOST_TICKS).ghosts).toEqual([]);
  });

  it("derives line mode from interruption events", () => {
    const events = [
      ev("interruption_start", 10, null, { interruption_event_id: 4 }),
      ev("interruption_end", 50, null, { interruption_event_id: 4 }),
    ];
    expect(deriveScene(events, 5).line.mode).toBe("running");
    expect(deriveScene(events, 20).line.mode).toBe("interrupted");
    const stopped = deriveScene(events, 20, { interruptionModes: new Map([[4, "stopped"]]) });
    expect(stopped.line.mode).toBe("stopped");
    expect(deriveScene(events, 50).line.mode).toBe("running");
  });

  it("moves packages forward as simTime increases", () => {
    const events = [ev("defect_detected", 0, 1, { category: 2 })];
    const xs = [0, DIVERT_TICKS / 2, DIVERT_TICKS].map((t) => deriveScene(events, t).packages[0].x);
    expect(xs[0]).toBeLessThan(xs[1]);
    expect(xs[1]).toBeLessThan(xs[2]);
    expect(deriveScene(events, DIVERT_TICKS).packages[0].stage).toBe("queued");
  });

  it("does not depend on canvas size (scene has no size input and is size-free)", () => {
    const events = [ev("defect_detected", 0, 1, { category: 2 })];
    const scene = deriveScene(events, 100);
    for (const p of scene.packages) {
      expect(p.x).toBeGreaterThanOrEqual(0);
      expect(p.x).toBeLessThanOrEqual(1);
      expect(p.y).toBeGreaterThanOrEqual(0);
      expect(p.y).toBeLessThanOrEqual(1);
    }
    expect(deriveScene.length).toBeLessThanOrEqual(3);
    expect(JSON.stringify(scene)).toBe(JSON.stringify(deriveScene(events, 100)));
  });
});

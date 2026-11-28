import { describe, expect, it } from "vitest";
import { QUEUE_CAPACITY, layoutCartons, queueSlot } from "./cartonLayout";
import { DEFAULT_WINDOWS, type Scene, type ScenePackage, type Stage } from "./deriveScene";
import { GATE } from "./warehouseScene";

function pkg(packageId: number, stage: Stage, sinceTicks: number, category: number | null = null): ScenePackage {
  return { packageId, stage, x: 0.4, y: 0.3, workerId: null, category, sinceTicks };
}

function scene(packages: ScenePackage[]): Scene {
  return { simTime: 0, line: { mode: "running", interruptionEventId: null }, packages, ghosts: [], windows: DEFAULT_WINDOWS };
}

describe("layoutCartons", () => {
  it("draws one carton at the gate: the newest being inspected", () => {
    const l = layoutCartons(scene([pkg(1, "inspecting", 10), pkg(2, "inspecting", 58), pkg(3, "inspecting", 34)]), false);
    const atGate = l.items.filter((i) => i.at === GATE);
    expect(atGate).toHaveLength(1);
    expect(atGate[0].p.packageId).toBe(2);
  });

  it("fills the queue head first, oldest first, with no overflow when it fits", () => {
    const waiting = [pkg(7, "queued", 30, 1), pkg(5, "queued", 10, 2), pkg(6, "queued", 20, 3)];
    const l = layoutCartons(scene(waiting), false, 3);
    expect(l.queueOverflow).toBe(0);
    expect(l.overflowAt).toBeNull();
    const head = l.items.find((i) => i.at[0] === queueSlot(0)[0] && i.at[1] === queueSlot(0)[1]);
    expect(head?.p.packageId).toBe(5);
  });

  it("replaces the last slot with an explicit overflow count when more packages wait", () => {
    const waiting = Array.from({ length: QUEUE_CAPACITY + 4 }, (_, i) => pkg(100 + i, "queued", i, 1));
    const l = layoutCartons(scene(waiting), false, QUEUE_CAPACITY + 4);
    expect(l.items).toHaveLength(QUEUE_CAPACITY - 1);
    expect(l.queueOverflow).toBe(5);
    expect(l.overflowAt).toEqual(queueSlot(QUEUE_CAPACITY - 1));
  });

  it("takes the overflow count from the counter fold when the scene holds fewer packages", () => {
    const waiting = [pkg(1, "queued", 1, 1), pkg(2, "queued", 2, 1)];
    const l = layoutCartons(scene(waiting), false, QUEUE_CAPACITY + 10);
    expect(l.items).toHaveLength(2);
    expect(l.queueOverflow).toBe(QUEUE_CAPACITY + 8);
  });

  it("does not count packages still on the chute as queue overflow", () => {
    const l = layoutCartons(scene([pkg(1, "diverted", 5, 2), pkg(2, "queued", 1, 1)]), false, 2);
    expect(l.items).toHaveLength(2);
    expect(l.queueOverflow).toBe(0);
  });
});

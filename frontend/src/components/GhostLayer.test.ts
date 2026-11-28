import { describe, expect, it } from "vitest";
import { GHOST_SLOTS, assignGhostSlots } from "./GhostLayer";
import type { SceneGhost } from "../animation/deriveScene";

const g = (packageId: number, startTicks: number): SceneGhost => ({ packageId, category: 1, startTicks, ageTicks: 0 });

describe("assignGhostSlots", () => {
  it("gives the newest ghosts distinct columns, so labels never share a column", () => {
    const ghosts = Array.from({ length: 16 }, (_, i) => g(6 * i + 3, i)); // all prefer the same column
    const placed = assignGhostSlots(ghosts);
    expect(placed).toHaveLength(GHOST_SLOTS);
    expect(new Set(placed.map((p) => p.slot)).size).toBe(GHOST_SLOTS);
    expect(placed.map((p) => p.ghost.startTicks).sort((a, b) => a - b)).toEqual(Array.from({ length: GHOST_SLOTS }, (_, i) => 16 - GHOST_SLOTS + i));
  });

  it("keeps a ghost in its column when a newer ghost arrives", () => {
    const before = assignGhostSlots([g(7, 0), g(14, 1)]);
    const after = assignGhostSlots([g(7, 0), g(14, 1), g(9, 2)]);
    const slotOf = (xs: typeof before, id: number) => xs.find((p) => p.ghost.packageId === id)!.slot;
    expect(slotOf(after, 7)).toBe(slotOf(before, 7));
    expect(slotOf(after, 14)).toBe(slotOf(before, 14));
  });
});

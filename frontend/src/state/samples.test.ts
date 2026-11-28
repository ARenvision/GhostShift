import { describe, expect, it } from "vitest";
import { appendSample, emptySampleStore, pruneSamples, type CommittedSample } from "./samples";

const s = (epoch: number, id: number, arrivedAt: number): CommittedSample => ({
  epoch,
  sample_id: id,
  clock_ticks: id * 100,
  event_cursor: id,
  state: "running",
  speed: 1,
  arrivedAt,
});

const build = (n: number) => {
  let st = emptySampleStore();
  for (let i = 1; i <= n; i++) st = appendSample(st, s(1, i, i));
  return st;
};

describe("samples", () => {
  it("appends with arrival times and ignores duplicates or older ids", () => {
    let st = build(3);
    st = appendSample(st, s(1, 3, 9));
    st = appendSample(st, s(1, 2, 9));
    expect(st.samples.map((x) => x.sample_id)).toEqual([1, 2, 3]);
    expect(st.samples[2]!.arrivedAt).toBe(3);
  });

  it("ignores older epochs and restarts on a newer epoch", () => {
    let st = appendSample(build(2), s(0, 9, 5));
    expect(st.samples).toHaveLength(2);
    st = appendSample(st, s(2, 1, 6));
    expect(st.epoch).toBe(2);
    expect(st.samples).toHaveLength(1);
  });

  it("prunes before the bracketing sample but keeps the latest two", () => {
    const st = build(6);
    expect(pruneSamples(st, 4.5).samples.map((x) => x.sample_id)).toEqual([4, 5, 6]);
    expect(pruneSamples(st, 100).samples.map((x) => x.sample_id)).toEqual([5, 6]);
    expect(pruneSamples(st, 0).samples).toHaveLength(6);
    expect(pruneSamples(build(1), 100).samples).toHaveLength(1);
  });
});

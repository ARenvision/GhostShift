// Shared e2e helpers: plan and run setup through the API (viewport.spec.ts, playback.spec.ts).
import type { APIRequestContext } from "@playwright/test";

export async function createPlan(request: APIRequestContext): Promise<{ plan_id: string; run_id: string }> {
  for (const basis of ["neural", "baseline"]) {
    const res = await request.post("/api/plans", { data: { window_length: 5, basis } });
    if (res.status() === 201) return res.json();
  }
  throw new Error("Could not create a plan with the neural or baseline basis from the seeded history.");
}

const ACTIVE_STATES = new Set(["planned", "running", "paused"]);

/**
 * Never leave an Active_Run behind (only one may exist). Resume if paused, finish if running,
 * then cancel if still active. Every response is checked; failures are reported, and the helper
 * throws if the run is still active afterwards.
 */
export async function cleanupRun(request: APIRequestContext, id: string): Promise<void> {
  const notes: string[] = [];
  const state = async (): Promise<string> => {
    const r = await request.get(`/api/runs/${id}`);
    if (!r.ok()) throw new Error(`cleanupRun: GET /api/runs/${id} returned ${r.status()}: ${await r.text()}`);
    return (await r.json()).state as string;
  };
  const post = async (action: string): Promise<void> => {
    const r = await request.post(`/api/runs/${id}/${action}`);
    if (!r.ok()) notes.push(`${action} returned ${r.status()}: ${await r.text()}`);
  };
  if ((await state()) === "paused") await post("resume");
  if ((await state()) === "running") await post("finish");
  if (ACTIVE_STATES.has(await state())) await post("cancel");
  const final = await state();
  if (notes.length > 0) console.warn(`cleanupRun ${id} ended ${final}; ${notes.join("; ")}`);
  if (ACTIVE_STATES.has(final)) throw new Error(`cleanupRun: run ${id} is still ${final}; ${notes.join("; ")}`);
}

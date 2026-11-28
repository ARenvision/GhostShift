import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, isApiError, streamUrl } from "./client";

const fetchMock = vi.fn();

function ok(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

function lastCall(): [string, RequestInit] {
  return fetchMock.mock.calls.at(-1) as [string, RequestInit];
}

describe("URL and method per endpoint", () => {
  const cases: Array<[string, () => Promise<unknown>, string, string]> = [
    ["health", () => api.health(), "GET", "/api/health"],
    ["config", () => api.config(), "GET", "/api/config"],
    ["history", () => api.history(7), "GET", "/api/history?window=7"],
    ["getPlan", () => api.getPlan("p1"), "GET", "/api/plans/p1"],
    ["refreshPlan", () => api.refreshPlan("p1"), "POST", "/api/plans/p1/refresh"],
    ["listRuns", () => api.listRuns(), "GET", "/api/runs"],
    ["listRuns state", () => api.listRuns("completed"), "GET", "/api/runs?state=completed"],
    ["activeRun", () => api.activeRun(), "GET", "/api/runs/active"],
    ["getRun", () => api.getRun("r1"), "GET", "/api/runs/r1"],
    ["start", () => api.startRun("r1"), "POST", "/api/runs/r1/start"],
    ["pause", () => api.pauseRun("r1"), "POST", "/api/runs/r1/pause"],
    ["resume", () => api.resumeRun("r1"), "POST", "/api/runs/r1/resume"],
    ["cancel", () => api.cancelRun("r1"), "POST", "/api/runs/r1/cancel"],
    ["finish", () => api.finishRun("r1"), "POST", "/api/runs/r1/finish"],
    ["snapshot", () => api.snapshot("r1"), "GET", "/api/runs/r1/snapshot"],
    ["events", () => api.events("r1", 12, 50), "GET", "/api/runs/r1/events?after=12&limit=50"],
    ["summary", () => api.summary("r1"), "GET", "/api/runs/r1/summary"],
    ["staffing", () => api.staffing("r1"), "GET", "/api/runs/r1/staffing"],
    ["replay", () => api.replay("r1"), "POST", "/api/runs/r1/replay"],
    ["evaluation", () => api.evaluation(), "GET", "/api/evaluation"],
    ["evaluation raw", () => api.evaluation("raw"), "GET", "/api/evaluation?basis=raw"],
    ["walk-forward", () => api.walkForward(9), "GET", "/api/evaluation/walk-forward?window=9"],
  ];

  it.each(cases)("%s", async (_name, call, method, url) => {
    fetchMock.mockResolvedValueOnce(ok({}));
    await call();
    const [u, init] = lastCall();
    expect(u).toBe(url);
    expect(init.method).toBe(method);
    expect(init.body).toBeUndefined();
  });

  it("streamUrl", () => {
    expect(streamUrl("r1")).toBe("/api/runs/r1/stream");
  });
});

describe("JSON bodies", () => {
  it("createPlan posts the body", async () => {
    fetchMock.mockResolvedValueOnce(ok({ plan_id: "p" }, 201));
    await api.createPlan({ window_length: 5, basis: "entered", target_values: { defect_count: 10 } });
    const [u, init] = lastCall();
    expect(u).toBe("/api/plans");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(init.body as string)).toEqual({
      window_length: 5,
      basis: "entered",
      target_values: { defect_count: 10 },
    });
  });

  it("changePlan posts to /changes", async () => {
    fetchMock.mockResolvedValueOnce(ok({}));
    await api.changePlan("p1", { basis: "baseline" });
    const [u, init] = lastCall();
    expect(u).toBe("/api/plans/p1/changes");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ basis: "baseline" });
  });

  it("setPlayback posts speed", async () => {
    fetchMock.mockResolvedValueOnce(ok({}));
    await api.setPlayback("r1", { speed: 8 });
    const [u, init] = lastCall();
    expect(u).toBe("/api/runs/r1/playback");
    expect(JSON.parse(init.body as string)).toEqual({ speed: 8 });
  });

  it("returns parsed JSON, including null", async () => {
    fetchMock.mockResolvedValueOnce(ok(null));
    expect(await api.activeRun()).toBeNull();
  });
});

describe("ApiError mapping", () => {
  it.each([
    [409, "PLAN_FROZEN", { plan_id: "p1" }],
    [409, "ACTIVE_RUN_EXISTS", { active_run_id: "r9" }],
    [404, "RUN_NOT_FOUND", {}],
    [422, "VALIDATION_ERROR", { errors: [{ loc: ["body", "speed"], type: "literal_error", msg: "bad" }] }],
  ])("%i %s keeps code and details", async (status, code, details) => {
    fetchMock.mockResolvedValueOnce(ok({ code, message: "m", details }, status));
    const err = await api.startRun("r1").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    const e = err as ApiError;
    expect(e.status).toBe(status);
    expect(e.code).toBe(code);
    expect(e.message).toBe("m");
    expect(e.details).toEqual(details);
    expect(isApiError(e, code)).toBe(true);
    expect(isApiError(e, "OTHER")).toBe(false);
    expect(isApiError(new Error("x"))).toBe(false);
  });

  it("keeps CURSOR_AHEAD snapshot details", async () => {
    const snapshot = { run_id: "r1" };
    fetchMock.mockResolvedValueOnce(ok({ code: "CURSOR_AHEAD", message: "m", details: { snapshot } }, 409));
    const e = (await api.events("r1", 99).catch((x: unknown) => x)) as ApiError;
    expect(e.details.snapshot).toEqual(snapshot);
  });

  it("falls back for a non-JSON error body", async () => {
    fetchMock.mockResolvedValueOnce(new Response("oops", { status: 500, statusText: "Server Error" }));
    const e = (await api.health().catch((x: unknown) => x)) as ApiError;
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(500);
    expect(e.code).toBe("HTTP_500");
    expect(e.details).toEqual({});
  });
});

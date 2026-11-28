// Typed fetch wrapper over relative `/api/...` paths. Fetches only; computes no operational results.

import type {
  ApiErrorBody,
  ConfigResponse,
  CreatePlanRequest,
  EvaluationBasis,
  EvaluationResponse,
  EventsPage,
  HealthResponse,
  HistoryResponse,
  PlaybackRequest,
  PlaybackSnapshot,
  Plan,
  PlanChangeRequest,
  ReplayResponse,
  RunListResponse,
  RunResultSummary,
  RunView,
  StaffingResponse,
  WalkForwardResponse,
  WorkspaceResponse,
  WorkspaceSwitchResponse,
} from "./types";

/** Thrown for every non-2xx response. `details` is preserved as sent by the backend. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: ApiErrorBody["details"];

  constructor(status: number, code: string, message: string, details: ApiErrorBody["details"] = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

/** True for an ApiError, optionally narrowed to one code. */
export function isApiError(e: unknown, code?: string): e is ApiError {
  return e instanceof ApiError && (code === undefined || e.code === code);
}

async function toApiError(res: Response): Promise<ApiError> {
  let body: Partial<ApiErrorBody> | null = null;
  try {
    body = (await res.json()) as Partial<ApiErrorBody>;
  } catch {
    body = null;
  }
  return new ApiError(
    res.status,
    typeof body?.code === "string" ? body.code : `HTTP_${res.status}`,
    typeof body?.message === "string" ? body.message : res.statusText || `HTTP ${res.status}`,
    body?.details && typeof body.details === "object" ? body.details : {},
  );
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method };
  if (body !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(body);
  }
  const res = await fetch(path, init);
  if (!res.ok) throw await toApiError(res);
  return (await res.json()) as T;
}

const get = <T>(path: string) => request<T>("GET", path);
const post = <T>(path: string, body?: unknown) => request<T>("POST", path, body);
const seg = (id: string) => encodeURIComponent(id);

export const api = {
  health: () => get<HealthResponse>("/api/health"),
  config: () => get<ConfigResponse>("/api/config"),
  history: (window?: number) =>
    get<HistoryResponse>(window === undefined ? "/api/history" : `/api/history?window=${window}`),

  createPlan: (body: CreatePlanRequest) => post<Plan>("/api/plans", body),
  getPlan: (planId: string) => get<Plan>(`/api/plans/${seg(planId)}`),
  changePlan: (planId: string, body: PlanChangeRequest) =>
    post<Plan>(`/api/plans/${seg(planId)}/changes`, body),
  refreshPlan: (planId: string) => post<Plan>(`/api/plans/${seg(planId)}/refresh`),

  listRuns: (state?: string) =>
    get<RunListResponse>(state === undefined ? "/api/runs" : `/api/runs?state=${encodeURIComponent(state)}`),
  /** Null when no Run is active. */
  activeRun: () => get<RunView | null>("/api/runs/active"),
  getRun: (runId: string) => get<RunView>(`/api/runs/${seg(runId)}`),
  startRun: (runId: string) => post<RunView>(`/api/runs/${seg(runId)}/start`),
  pauseRun: (runId: string) => post<RunView>(`/api/runs/${seg(runId)}/pause`),
  resumeRun: (runId: string) => post<RunView>(`/api/runs/${seg(runId)}/resume`),
  cancelRun: (runId: string) => post<RunView>(`/api/runs/${seg(runId)}/cancel`),
  finishRun: (runId: string) => post<RunView>(`/api/runs/${seg(runId)}/finish`),
  setPlayback: (runId: string, body: PlaybackRequest) =>
    post<RunView>(`/api/runs/${seg(runId)}/playback`, body),

  /** Null for a planned Run. */
  snapshot: (runId: string) => get<PlaybackSnapshot | null>(`/api/runs/${seg(runId)}/snapshot`),
  events: (runId: string, after = 0, limit = 500) =>
    get<EventsPage>(`/api/runs/${seg(runId)}/events?after=${after}&limit=${limit}`),
  summary: (runId: string) => get<RunResultSummary>(`/api/runs/${seg(runId)}/summary`),
  staffing: (runId: string) => get<StaffingResponse>(`/api/runs/${seg(runId)}/staffing`),
  replay: (runId: string) => post<ReplayResponse>(`/api/runs/${seg(runId)}/replay`),

  workspace: () => get<WorkspaceResponse>("/api/workspace"),
  startFresh: () => post<WorkspaceSwitchResponse>("/api/workspace/fresh"),
  restoreArchive: (archiveId: string) =>
    post<WorkspaceSwitchResponse>("/api/workspace/restore", { archive_id: archiveId }),

  evaluation: (basis?: EvaluationBasis) =>
    get<EvaluationResponse>(basis === undefined ? "/api/evaluation" : `/api/evaluation?basis=${basis}`),
  walkForward: (window?: number) =>
    get<WalkForwardResponse>(
      window === undefined ? "/api/evaluation/walk-forward" : `/api/evaluation/walk-forward?window=${window}`,
    ),
};

/** SSE endpoint URL. EventSource wiring lives elsewhere (task 18.11). */
export function streamUrl(runId: string): string {
  return `/api/runs/${seg(runId)}/stream`;
}

// TanStack Query hooks. They fetch and cache only; no operational value is computed here.

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { api, isApiError } from "./client";
import type {
  CreatePlanRequest,
  EvaluationBasis,
  PlaybackRequest,
  PlanChangeRequest,
} from "./types";

export const qk = {
  health: ["health"] as const,
  config: ["config"] as const,
  history: (window?: number) => ["history", window ?? null] as const,
  plan: (planId: string) => ["plan", planId] as const,
  runs: (state?: string) => ["runs", "list", state ?? null] as const,
  activeRun: ["runs", "active"] as const,
  run: (runId: string) => ["runs", "detail", runId] as const,
  snapshot: (runId: string) => ["runs", "snapshot", runId] as const,
  events: (runId: string, after: number, limit: number) => ["runs", "events", runId, after, limit] as const,
  summary: (runId: string) => ["runs", "summary", runId] as const,
  staffing: (runId: string) => ["runs", "staffing", runId] as const,
  evaluation: (basis?: EvaluationBasis) => ["evaluation", basis ?? null] as const,
  walkForward: (window?: number) => ["evaluation", "walk-forward", window ?? null] as const,
  workspace: ["workspace"] as const,
};

/**
 * Shared 409 handling: PLAN_FROZEN refetches the plan (its frozen state), STALE_FORECAST
 * refetches the plan (its stale flag). ACTIVE_RUN_EXISTS is not retried; callers read
 * `error.details.active_run_id` (see `activeRunIdOf`).
 */
export function handlePlanConflict(qc: QueryClient, planId: string, error: unknown): void {
  if (isApiError(error, "PLAN_FROZEN") || isApiError(error, "STALE_FORECAST")) {
    void qc.invalidateQueries({ queryKey: qk.plan(planId) });
  }
}

/** The active run id carried by an ACTIVE_RUN_EXISTS error, else null. */
export function activeRunIdOf(error: unknown): string | null {
  if (!isApiError(error, "ACTIVE_RUN_EXISTS")) return null;
  const id = error.details.active_run_id;
  return typeof id === "string" ? id : null;
}

// ---- Queries ---------------------------------------------------------------

export const useHealth = () => useQuery({ queryKey: qk.health, queryFn: api.health });
export const useConfig = () => useQuery({ queryKey: qk.config, queryFn: api.config, staleTime: Infinity });
export const useHistory = (window?: number) =>
  useQuery({ queryKey: qk.history(window), queryFn: () => api.history(window) });

export const usePlan = (planId: string | null | undefined) =>
  useQuery({ queryKey: qk.plan(planId ?? ""), queryFn: () => api.getPlan(planId as string), enabled: !!planId });

export const useRuns = (state?: string) =>
  useQuery({ queryKey: qk.runs(state), queryFn: () => api.listRuns(state) });
export const useActiveRun = () => useQuery({ queryKey: qk.activeRun, queryFn: api.activeRun });
export const useRun = (runId: string | null | undefined) =>
  useQuery({ queryKey: qk.run(runId ?? ""), queryFn: () => api.getRun(runId as string), enabled: !!runId });
export const useSnapshot = (runId: string | null | undefined) =>
  useQuery({
    queryKey: qk.snapshot(runId ?? ""),
    queryFn: () => api.snapshot(runId as string),
    enabled: !!runId,
  });
export const useEvents = (runId: string | null | undefined, after = 0, limit = 500) =>
  useQuery({
    queryKey: qk.events(runId ?? "", after, limit),
    queryFn: () => api.events(runId as string, after, limit),
    enabled: !!runId,
  });
export const useSummary = (runId: string | null | undefined) =>
  useQuery({
    queryKey: qk.summary(runId ?? ""),
    queryFn: () => api.summary(runId as string),
    enabled: !!runId,
    retry: false,
  });
export const useStaffing = (runId: string | null | undefined) =>
  useQuery({
    queryKey: qk.staffing(runId ?? ""),
    queryFn: () => api.staffing(runId as string),
    enabled: !!runId,
    retry: false,
  });
export const useEvaluation = (basis?: EvaluationBasis) =>
  useQuery({ queryKey: qk.evaluation(basis), queryFn: () => api.evaluation(basis) });
export const useWalkForward = (window?: number, enabled = true) =>
  useQuery({ queryKey: qk.walkForward(window), queryFn: () => api.walkForward(window), enabled });

export const useWorkspace = () => useQuery({ queryKey: qk.workspace, queryFn: api.workspace });

// ---- Mutations -------------------------------------------------------------

export function useCreatePlan() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CreatePlanRequest) => api.createPlan(body),
    onSuccess: (plan) => {
      qc.setQueryData(qk.plan(plan.plan_id), plan);
      void qc.invalidateQueries({ queryKey: ["runs"] });
    },
  });
}

export function useChangePlan(planId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PlanChangeRequest) => api.changePlan(planId, body),
    onSuccess: (plan) => qc.setQueryData(qk.plan(planId), plan),
    onError: (e) => handlePlanConflict(qc, planId, e),
  });
}

export function useRefreshPlan(planId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.refreshPlan(planId),
    onSuccess: (plan) => {
      qc.setQueryData(qk.plan(plan.plan_id), plan);
      void qc.invalidateQueries({ queryKey: qk.plan(planId) });
      void qc.invalidateQueries({ queryKey: ["runs"] });
    },
    onError: (e) => handlePlanConflict(qc, planId, e),
  });
}

type RunAction = "start" | "pause" | "resume" | "cancel" | "finish";

function useRunAction(action: RunAction, planId?: string) {
  const qc = useQueryClient();
  const fn = {
    start: api.startRun,
    pause: api.pauseRun,
    resume: api.resumeRun,
    cancel: api.cancelRun,
    finish: api.finishRun,
  }[action];
  return useMutation({
    mutationFn: (runId: string) => fn(runId),
    onSuccess: (run) => {
      qc.setQueryData(qk.run(run.run_id), run);
      void qc.invalidateQueries({ queryKey: ["runs"] });
      void qc.invalidateQueries({ queryKey: ["plan", run.plan_id] });
      if (action === "finish" || action === "cancel") {
        void qc.invalidateQueries({ queryKey: ["history"] });
        void qc.invalidateQueries({ queryKey: ["evaluation"] });
        void qc.invalidateQueries({ queryKey: qk.workspace });
      }
    },
    onError: (e) => {
      if (planId) handlePlanConflict(qc, planId, e);
      if (isApiError(e, "ACTIVE_RUN_EXISTS")) void qc.invalidateQueries({ queryKey: qk.activeRun });
    },
  });
}

/** For `start`, pass the plan id so PLAN_FROZEN / STALE_FORECAST refetch that plan. */
export const useStartRun = (planId?: string) => useRunAction("start", planId);
export const usePauseRun = () => useRunAction("pause");
export const useResumeRun = () => useRunAction("resume");
export const useCancelRun = () => useRunAction("cancel");
export const useFinishRun = () => useRunAction("finish");

export function useSetPlayback(runId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PlaybackRequest) => api.setPlayback(runId, body),
    onSuccess: (run) => {
      qc.setQueryData(qk.run(runId), run);
      void qc.invalidateQueries({ queryKey: qk.activeRun });
    },
  });
}

export function useReplay(runId: string) {
  return useMutation({ mutationFn: () => api.replay(runId) });
}

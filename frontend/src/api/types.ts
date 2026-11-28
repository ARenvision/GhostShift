// Public API types. Must match backend `ghostshift.api.snapshot_view.public_snapshot`
// and design.md "Playback_Snapshot payload" exactly.

export interface SnapshotCounters {
  awaiting_inspection: number;
  accepted: number;
  queued: number;
  in_service: number;
  processed: number;
  defects_detected: number;
  corrections_completed: number;
  interruptions_started: number;
  /** Keys "1".."8" (category numbers). */
  by_category: Record<string, number>;
}

export interface RunEvent {
  seq: number;
  time_ticks: number;
  phase: string;
  kind: string;
  package_id: number | null;
  worker_id: number | null;
  interruption_event_id: number | null;
  /** Error_Category 1..8; set only on defect_detected events, null on all others. */
  category: number | null;
}

export interface SnapshotWorker {
  worker_id: number;
  package_id: number | null;
  start_ticks: number;
  duration_ticks: number;
}

export interface PlaybackSnapshot {
  run_id: string;
  state: string;
  epoch: number;
  sample_id: number;
  clock_ticks: number;
  event_cursor: number;
  speed: number;
  counters: SnapshotCounters;
  line: { mode: string; interruption_event_id: number | null };
  queue: number[];
  workers: SnapshotWorker[];
  recent_events: RunEvent[];
}

/** `GET /api/runs/{id}/events` */
export interface EventsPage {
  epoch: number;
  sample_id: number;
  clock_ticks: number;
  event_cursor: number;
  events: RunEvent[];
  has_more: boolean;
}

/** Every error response; CURSOR_AHEAD carries `details.snapshot` (null for a planned Run). */
export interface ApiErrorBody {
  code: string;
  message: string;
  details: { snapshot?: PlaybackSnapshot | null; active_run_id?: string; [key: string]: unknown };
}

// ---- Shared ----------------------------------------------------------------

export type Basis = "neural" | "baseline" | "entered";
/** Provenance of stored plan targets (backend plan view). "stored" means the records do not show who supplied them. */
export type TargetOrigin = "forecast" | "script_generated" | "stored";
/** Speed s = s simulated seconds per wall-second (DDR-17). 500 is the Demo preset. */
export type PlaybackSpeed = 1 | 2 | 4 | 8 | 16 | 60 | 120 | 250 | 500;
export type RunState = "planned" | "running" | "paused" | "completed" | "cancelled" | string;

/** Exact minutes as a fraction (analysis router `_minutes`). */
export interface MinutesFraction {
  numerator: number;
  denominator: number;
}

/** 409 / 404 / 422 codes from backend `STATUS_BY_CODE`. */
export type ApiErrorCode =
  | "PLAN_NOT_FOUND"
  | "RUN_NOT_FOUND"
  | "NOT_FOUND"
  | "PLAN_FROZEN"
  | "NOT_PLANNED"
  | "BASIS_UNAVAILABLE"
  | "ACTIVE_RUN_EXISTS"
  | "STALE_FORECAST"
  | "ALREADY_STARTED"
  | "ILLEGAL_TRANSITION"
  | "RUN_NOT_COMPLETED"
  | "CURSOR_AHEAD"
  | "INVALID_WINDOW"
  | "INVALID_BASIS"
  | "INVALID_TARGET"
  | "VALIDATION_ERROR";

// ---- Workspace (Requirement 31, DDR-18) -----------------------------------

export interface WorkspaceCounts {
  plans: number;
  runs: number;
  completed_runs: number;
  planned_runs: number;
}

export interface WorkspaceArchive extends WorkspaceCounts {
  archive_id: string;
  created_at: string;
  size_bytes: number;
}

export interface WorkspaceResponse {
  current: WorkspaceCounts;
  active_run: unknown;
  can_switch: boolean;
  blocked_reason: string | null;
  archives: WorkspaceArchive[];
}

export interface WorkspaceSwitchResponse {
  archived: WorkspaceArchive | Record<string, unknown> | null;
  current: WorkspaceCounts;
  restored?: WorkspaceArchive | Record<string, unknown> | null;
}

// ---- Health / config -------------------------------------------------------

export interface HealthResponse {
  status: string;
}

export interface ConfigResponse {
  engine_version: string;
  scenario: {
    name: string;
    package_count: number;
    line_interval_ticks: number;
    line_operators: number;
    correction_workers: number;
    shift_ticks: number;
    ideal_line_ticks: number;
    ticks_per_second: number;
    slowdown_speed: [number, number];
  };
  history_window: { min: number; max: number };
  /** Fewest comparable runs each forecast needs (backend constants). */
  forecast_requirements?: { baseline_min_runs: number; neural_min_runs: number };
  /** Keys "1".."8". */
  error_categories: Record<string, string>;
  distributions_text: string[];
  labor_label: string;
}

// ---- History ---------------------------------------------------------------

export interface HistoryRunSummary {
  run_id: string;
  origin: string;
  completion_seq: number;
  defect_count: number;
  t_line_ticks: number;
  t_finish_ticks: number;
  finish_min: number;
  correction_effort_min: number;
  full_stop_min: number;
  slowdown_loss_min: number;
  interruption_count: number;
}

export interface HistoryResponse {
  window_length: number;
  used_count: number;
  /** Oldest first. */
  run_ids: string[];
  runs: HistoryRunSummary[];
}

// ---- Plans / forecasts -----------------------------------------------------

export interface ForecastValue {
  outcome: string;
  raw_value: number | null;
  adjusted_value: number | null;
  unit: string;
  adjustments: unknown[];
}

export interface ForecastCategory {
  category: number;
  share: number;
  expected_count: number;
}

export interface Forecast {
  id: string;
  method: string;
  status: string;
  unavailable_reason: string | null;
  fallback_identity: string | null;
  warnings: unknown[];
  training_example_count: number | null;
  values: ForecastValue[];
  categories: ForecastCategory[];
}

export interface PlanChange {
  change_seq: number;
  changed_at: string;
  field: string;
  old_value: string | null;
  new_value: string | null;
}

export interface Plan {
  plan_id: string;
  run_id: string | null;
  run_state: RunState | null;
  window_length: number;
  eligible_count: number;
  history_run_ids: string[];
  forecast_fingerprint: string | null;
  basis: Basis;
  target_values: Record<string, number>;
  initial_basis: Basis;
  initial_target_values: Record<string, number>;
  /** interactive or generated; null when the plan has no run. */
  run_origin?: string | null;
  /** Provenance of the current and the original targets, derived by the backend. */
  target_origin?: TargetOrigin;
  initial_target_origin?: TargetOrigin;
  changes: PlanChange[];
  forecasts: Forecast[];
  stale: boolean;
  frozen: boolean;
  created_at: string;
}

export interface CreatePlanRequest {
  window_length: number;
  basis: Basis;
  /** Only for basis "entered": one value per outcome. */
  target_values?: Record<string, number> | null;
}

export interface PlanChangeRequest {
  basis?: Basis | null;
  target_values?: Record<string, number> | null;
}

// ---- Runs ------------------------------------------------------------------

export interface RunSummary {
  run_id: string;
  plan_id: string;
  origin: string;
  state: RunState;
  playback_speed: number;
  created_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  ended_at: string | null;
}

/** `GET /api/runs/{id}` and every run action. `snapshot` is null for a planned Run. */
export interface RunView extends RunSummary {
  snapshot: PlaybackSnapshot | null;
}

export interface RunListResponse {
  runs: RunSummary[];
}

export interface PlaybackRequest {
  speed: PlaybackSpeed;
}

// ---- Summary / staffing / replay ------------------------------------------

/** Exact backend Fraction as `{numerator, denominator}` (hours, minutes, or a ratio). */
export type ExactFraction = MinutesFraction;

/** Backend `RunMetrics.to_json` ratio: value plus the numerator and denominator it came from. */
export interface MetricRatio {
  value: ExactFraction;
  numerator: ExactFraction;
  denominator: ExactFraction;
}

/** `run_summary.metrics_json` (backend `RunMetrics.to_json`). Hours are modeled assigned employee-hours. */
export interface SummaryMetrics {
  labor_label: string;
  t_line_ticks: number;
  t_finish_ticks: number;
  correction_load_ticks: number;
  correction_effort_hours: ExactFraction;
  line_labor_hours: ExactFraction;
  correction_labor_hours: ExactFraction;
  idle_hours: ExactFraction;
  elapsed_overtime_hours: ExactFraction;
  employee_overtime_hours: ExactFraction;
  accepted_at_shift_end: number;
  throughput_per_hour: MetricRatio;
  line_availability: MetricRatio;
  schedule_efficiency: MetricRatio;
  correction_utilization: MetricRatio;
  empty_schedule: boolean;
  /** "no corrections scheduled" when no corrections were scheduled, else null. */
  utilization_label: string | null;
  queue_peak: number;
  full_stop_ticks: number;
  slowdown_elapsed_ticks: number;
  slowdown_loss_ticks: number;
}

/** Actual outcomes joined to the saved Plan (backend `build_staffing_row`, `plan_vs_actual`). */
export interface PlanComparison {
  plan_id: string;
  basis: Basis;
  /** The saved Plan targets. Minute values are numbers; `defect_count` is a count. */
  target_values: Record<string, number>;
  actual: {
    defect_count: number;
    correction_effort_min: ExactFraction;
    full_stop_min: ExactFraction;
    slowdown_loss_min: ExactFraction;
    finish_min: ExactFraction;
  };
  /**
   * Actual minus plan per outcome, computed by the backend at read time. Minute outcomes
   * are exact `{numerator, denominator}` pairs; `defect_count` is an integer. An outcome
   * missing on either side has no entry.
   */
  variance?: Partial<Record<string, number | ExactFraction>>;
}

export interface RunResultSummary {
  run_id: string;
  labor_label: string;
  t_line_ticks: number;
  t_finish_ticks: number;
  finish_min: MinutesFraction;
  correction_work_ticks: number;
  correction_effort_min: MinutesFraction;
  defect_count: number;
  category_totals: Record<string, number>;
  full_stop_ticks: number;
  full_stop_min: MinutesFraction;
  slowdown_loss_ticks: number;
  slowdown_loss_min: MinutesFraction;
  interruption_count: number;
  queue_peak: number;
  accepted_at_shift_end: number;
  empty_schedule: boolean;
  metrics: SummaryMetrics;
  plan_comparison: PlanComparison | null;
}

export type StaffingConstraintKind = "line_overrun" | "late_arrival";

/** Backend `LatePackage`. Arrival, duration and finish are ticks. */
export interface LatePackage {
  package_id: number;
  arrival: number;
  duration: number;
  finish_at_earliest: number;
}

/** `staffing_analysis.result_json` (backend `StaffingResult` plus `plan_vs_actual`). */
export interface StaffingAnalysis {
  constraint: StaffingConstraintKind | null;
  r_min: number | null;
  additional_employees: number | null;
  total_workforce: number | null;
  reason: string | null;
  t_line: number;
  t_finish: number | null;
  completes_within_shift: boolean | null;
  late_packages: LatePackage[];
  first_late_package: LatePackage | null;
  n_defects: number;
  correction_load_ticks: number;
  capacity_reference: number;
  capacity_reference_label: string;
  labor_label: string;
  line_labor_hours: ExactFraction | null;
  correction_labor_hours: ExactFraction | null;
  total_labor_hours: ExactFraction | null;
  correction_utilization: ExactFraction | null;
  correction_utilization_num: ExactFraction | null;
  correction_utilization_den: ExactFraction | null;
  empty_schedule: boolean;
  utilization_label: string | null;
  plan_vs_actual?: PlanComparison;
}

export interface StaffingResponse {
  run_id: string;
  labor_label: string;
  /** Null when neither constraint applies. */
  constraint_kind: StaffingConstraintKind | null;
  min_workers: number | null;
  additional_employees: number | null;
  /** ceil(L / shift ticks): a capacity reference, not the staffing result. */
  capacity_reference: number;
  /** Null when no constraint applies; empty for a Line overrun. */
  late_packages: LatePackage[] | null;
  analysis: StaffingAnalysis;
}

/** `POST /api/runs/{id}/replay`: stored-versus-recomputed comparison (backend `ReplayService.replay`). */
export interface ReplayResponse {
  id: string;
  run_id: string;
  matches_original: boolean;
  summary_matches: boolean;
  summary_differences: string[];
  event_log_matches: boolean;
  event_count: number;
  realization_hash_matches: boolean;
  seed_replay_matches_hash: boolean;
  /** "not part of production history". */
  label: string;
}

// ---- Evaluation ------------------------------------------------------------

export type EvaluationBasis = "bounded" | "raw";

/** [run_id, predicted, actual, signed, abs] */
export type EvaluationErrorRow = [string, number, number, number, number];

export interface EvaluationMethodResult {
  n_scored: number;
  mae: number | null;
  rmse: number | null;
  unit: string;
  errors: EvaluationErrorRow[];
}

export interface EvaluationOutcome {
  methods: { neural: EvaluationMethodResult; baseline: EvaluationMethodResult };
  better_method: string | null;
}

export interface EvaluationResponse {
  basis: EvaluationBasis;
  primary: boolean;
  label: string;
  target_run_ids: string[];
  n_scored: number;
  small_sample: boolean;
  experimental: boolean;
  outcomes: Record<string, EvaluationOutcome>;
  [key: string]: unknown;
}

/** Mean and root-mean-square error with the number of steps scored (backend `walkforward._stats`). */
export interface WalkForwardStats {
  mae: number | null;
  rmse: number | null;
  n: number;
}

export interface WalkForwardMethodStats extends WalkForwardStats {
  unit: string;
}

/** One retrospective step; `neural` / `baseline` are bounded predictions keyed by outcome code, or null. */
export interface WalkForwardStep {
  index: number;
  train_size: number;
  actual: Record<string, number>;
  neural: Record<string, number> | null;
  baseline: Record<string, number> | null;
}

export interface WalkForwardOutcome {
  methods: { neural: WalkForwardMethodStats; baseline: WalkForwardMethodStats };
  better_method: string | null;
  /** Baseline over every step where it is available; not a method comparison. */
  baseline_all_available_steps: WalkForwardMethodStats;
}

/** `GET /api/evaluation/walk-forward` (backend `walkforward.walk_forward_from_db`). Writes nothing. */
export interface WalkForwardResponse {
  /** "walk-forward (retrospective), not live saved forecasts". */
  label: string;
  retrospective: boolean;
  live: boolean;
  experimental: boolean;
  min_train: number;
  n_runs: number;
  evaluated_indices: number[];
  baseline_indices: number[];
  target_indices: number[];
  /** Steps where both methods were available, scored on the same targets. */
  n_scored: number;
  steps: WalkForwardStep[];
  outcomes: Record<string, WalkForwardOutcome>;
  run_ids: string[];
  comparable_key: string;
  window: number;
}

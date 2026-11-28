-- GhostShift initial schema (migration 0001). Design: "Data Models".
-- Engine-domain time columns hold integer ticks (_ticks). Forecast-domain
-- columns hold minutes (_min). Connection pragmas (WAL, foreign_keys) are set
-- by the connection factory, not here.
-- Included now from the design: tables, foreign keys, CHECKs, the
-- run_event_time index, and the one_active_run unique index (task 11.4 adds
-- the comparable-history query and tests it). Triggers (task 11.3) are NOT
-- included here.

CREATE TABLE schema_migration (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);

CREATE TABLE ledger (n INTEGER PRIMARY KEY AUTOINCREMENT);

CREATE TABLE config_snapshot (
  id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL,
  config_fingerprint TEXT NOT NULL,
  comparable_key TEXT NOT NULL,
  config_json TEXT NOT NULL, engine_version TEXT NOT NULL, created_at TEXT NOT NULL,
  UNIQUE (config_fingerprint));

CREATE TABLE plan (
  id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL,
  config_id TEXT NOT NULL REFERENCES config_snapshot(id),
  window_length INTEGER NOT NULL CHECK (window_length BETWEEN 5 AND 20),
  eligible_count INTEGER NOT NULL,
  history_run_ids_json TEXT NOT NULL,
  forecast_fingerprint TEXT NOT NULL,
  basis TEXT NOT NULL CHECK (basis IN ('neural','baseline','entered')),
  target_values_json TEXT NOT NULL,
  initial_basis TEXT NOT NULL,
  initial_target_values_json TEXT NOT NULL,
  frozen_seq INTEGER,
  commit_seq INTEGER NOT NULL, created_at TEXT NOT NULL);

CREATE TABLE plan_change (
  id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES plan(id),
  change_seq INTEGER NOT NULL,
  changed_at TEXT NOT NULL, field TEXT NOT NULL, old_value TEXT, new_value TEXT);

CREATE TABLE forecast (
  id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL,
  plan_id TEXT NOT NULL REFERENCES plan(id),
  method TEXT NOT NULL CHECK (method IN ('neural','baseline')),
  status TEXT NOT NULL CHECK (status IN ('available','unavailable')),
  unavailable_reason TEXT, fallback_identity TEXT, warnings_json TEXT,
  model_params_json TEXT, scaling_json TEXT, training_run_ids_json TEXT,
  library_versions_json TEXT, training_example_count INTEGER,
  commit_seq INTEGER NOT NULL, created_at TEXT NOT NULL,
  UNIQUE (plan_id, method));

CREATE TABLE forecast_value (
  forecast_id TEXT NOT NULL REFERENCES forecast(id),
  outcome TEXT NOT NULL CHECK (outcome IN
    ('defect_count','correction_effort_min','full_stop_min','slowdown_loss_min','finish_min')),
  raw_value REAL NOT NULL, adjusted_value REAL NOT NULL,
  unit TEXT NOT NULL CHECK (unit IN ('count','minutes')),
  adjustments_json TEXT NOT NULL,
  PRIMARY KEY (forecast_id, outcome));

CREATE TABLE forecast_category (
  forecast_id TEXT NOT NULL REFERENCES forecast(id),
  category INTEGER NOT NULL CHECK (category BETWEEN 1 AND 8),
  share REAL NOT NULL, expected_count REAL NOT NULL,
  PRIMARY KEY (forecast_id, category));

CREATE TABLE run (
  id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL,
  plan_id TEXT NOT NULL UNIQUE REFERENCES plan(id),
  config_id TEXT NOT NULL REFERENCES config_snapshot(id),
  kind TEXT NOT NULL DEFAULT 'production' CHECK (kind = 'production'),
  origin TEXT NOT NULL DEFAULT 'interactive' CHECK (origin IN ('interactive','generated')),
  state TEXT NOT NULL CHECK (state IN
    ('planned','running','paused','completed','cancelled','failed')),
  failure_reason TEXT,
  root_seed TEXT,
  rng_details_json TEXT,
  engine_version TEXT NOT NULL,
  realization_hash TEXT,
  clock_ticks INTEGER NOT NULL DEFAULT 0,
  event_cursor INTEGER NOT NULL DEFAULT 0,
  sample_id INTEGER NOT NULL DEFAULT 0,
  recovery_epoch INTEGER NOT NULL DEFAULT 0,
  playback_speed INTEGER NOT NULL DEFAULT 1,
  started_seq INTEGER, started_at TEXT,
  completion_seq INTEGER UNIQUE, completed_at TEXT, ended_at TEXT,
  created_at TEXT NOT NULL);

CREATE UNIQUE INDEX one_active_run ON run((1)) WHERE state IN ('running','paused');

CREATE TABLE package (
  run_id TEXT NOT NULL REFERENCES run(id),
  package_id INTEGER NOT NULL CHECK (package_id BETWEEN 1 AND 5000),
  release_ticks INTEGER NOT NULL,
  category INTEGER CHECK (category BETWEEN 1 AND 8),
  duration_ticks INTEGER CHECK (duration_ticks BETWEEN 1200 AND 3000),
  worker_id INTEGER, start_ticks INTEGER, finish_ticks INTEGER,
  PRIMARY KEY (run_id, package_id),
  CHECK ((category IS NULL) = (duration_ticks IS NULL)));

CREATE TABLE interruption (
  run_id TEXT NOT NULL REFERENCES run(id), event_id INTEGER NOT NULL,
  checkpoint_package INTEGER NOT NULL CHECK (checkpoint_package IN (1000,2000,3000,4000)),
  kind TEXT NOT NULL CHECK (kind IN ('conveyor_jam','scanner_outage','equipment_stoppage','production_slowdown')),
  duration_ticks INTEGER NOT NULL, start_ticks INTEGER NOT NULL, end_ticks INTEGER NOT NULL,
  delay_ticks INTEGER NOT NULL,
  PRIMARY KEY (run_id, event_id));

CREATE TABLE run_event (
  run_id TEXT NOT NULL REFERENCES run(id), seq INTEGER NOT NULL,
  time_ticks INTEGER NOT NULL, phase TEXT NOT NULL CHECK (phase IN ('a','b','c','d')),
  kind TEXT NOT NULL CHECK (kind IN
    ('release_inspect','defect_detected','correction_start','correction_end',
     'interruption_start','interruption_end')),
  package_id INTEGER, worker_id INTEGER, interruption_event_id INTEGER, payload_json TEXT,
  PRIMARY KEY (run_id, seq));
CREATE INDEX run_event_time ON run_event(run_id, time_ticks);

CREATE TABLE run_summary (
  run_id TEXT PRIMARY KEY REFERENCES run(id),
  schema_version INTEGER NOT NULL,
  t_line_ticks INTEGER NOT NULL, t_finish_ticks INTEGER NOT NULL, correction_work_ticks INTEGER NOT NULL,
  defect_count INTEGER NOT NULL, category_totals_json TEXT NOT NULL,
  full_stop_ticks INTEGER NOT NULL, slowdown_loss_ticks INTEGER NOT NULL, interruption_count INTEGER NOT NULL,
  queue_peak INTEGER NOT NULL,
  accepted_at_shift_end INTEGER NOT NULL,
  empty_schedule INTEGER NOT NULL DEFAULT 0 CHECK (empty_schedule IN (0,1)),
  metrics_json TEXT NOT NULL,
  created_at TEXT NOT NULL);

CREATE TABLE staffing_analysis (
  run_id TEXT PRIMARY KEY REFERENCES run(id),
  constraint_kind TEXT CHECK (constraint_kind IN ('line_overrun','late_arrival')),
  late_packages_json TEXT, min_workers INTEGER, additional_employees INTEGER,
  capacity_reference INTEGER NOT NULL,
  result_json TEXT NOT NULL);

CREATE TABLE whatif_result (
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES run(id),
  kind TEXT NOT NULL CHECK (kind IN ('what_if','replay')),
  workers INTEGER, matches_original INTEGER, result_json TEXT NOT NULL, created_at TEXT NOT NULL);

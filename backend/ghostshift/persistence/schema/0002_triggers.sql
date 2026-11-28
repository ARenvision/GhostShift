-- GhostShift triggers (migration 0002, task 11.3). Design: "Constraints, triggers,
-- and transactions", Requirements 11.2, 11.3, 11.5, 11.6, 11.14, 11.20, 15.2, 28.
-- Raise messages: IMMUTABLE, ILLEGAL_TRANSITION, SUMMARY_REQUIRED,
-- RUN_NOT_RUNNING, PLAN_FROZEN, PLAN_NOT_FROZEN.

-- Immutable archive tables: no UPDATE and no DELETE.
CREATE TRIGGER forecast_no_update BEFORE UPDATE ON forecast
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;
CREATE TRIGGER forecast_no_delete BEFORE DELETE ON forecast
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

CREATE TRIGGER forecast_value_no_update BEFORE UPDATE ON forecast_value
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;
CREATE TRIGGER forecast_value_no_delete BEFORE DELETE ON forecast_value
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

CREATE TRIGGER forecast_category_no_update BEFORE UPDATE ON forecast_category
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;
CREATE TRIGGER forecast_category_no_delete BEFORE DELETE ON forecast_category
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

CREATE TRIGGER package_no_update BEFORE UPDATE ON package
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;
CREATE TRIGGER package_no_delete BEFORE DELETE ON package
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

CREATE TRIGGER interruption_no_update BEFORE UPDATE ON interruption
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;
CREATE TRIGGER interruption_no_delete BEFORE DELETE ON interruption
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

CREATE TRIGGER run_event_no_update BEFORE UPDATE ON run_event
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;
CREATE TRIGGER run_event_no_delete BEFORE DELETE ON run_event
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

CREATE TRIGGER run_summary_no_update BEFORE UPDATE ON run_summary
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;
CREATE TRIGGER run_summary_no_delete BEFORE DELETE ON run_summary
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

-- Protected run columns. root_seed and realization_hash may go NULL -> value once.
CREATE TRIGGER run_root_seed_immutable BEFORE UPDATE OF root_seed ON run
WHEN OLD.root_seed IS NOT NULL AND NEW.root_seed IS NOT OLD.root_seed
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

CREATE TRIGGER run_realization_hash_immutable BEFORE UPDATE OF realization_hash ON run
WHEN OLD.realization_hash IS NOT NULL AND NEW.realization_hash IS NOT OLD.realization_hash
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

CREATE TRIGGER run_plan_id_immutable BEFORE UPDATE OF plan_id ON run
WHEN NEW.plan_id IS NOT OLD.plan_id
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

-- Run_State transition table. Terminal states have no transitions out.
CREATE TRIGGER run_state_transition BEFORE UPDATE OF state ON run
WHEN NEW.state <> OLD.state
 AND NOT (
      (OLD.state = 'planned' AND NEW.state IN ('running', 'cancelled'))
   OR (OLD.state = 'running' AND NEW.state IN ('paused', 'completed', 'cancelled', 'failed'))
   OR (OLD.state = 'paused'  AND NEW.state IN ('running', 'cancelled', 'failed'))
 )
BEGIN SELECT RAISE(ABORT, 'ILLEGAL_TRANSITION'); END;

-- Completion needs a summary, and a summary exists only for a running Run.
CREATE TRIGGER run_completion_requires_summary BEFORE UPDATE OF state ON run
WHEN NEW.state = 'completed' AND OLD.state <> 'completed'
 AND NOT EXISTS (SELECT 1 FROM run_summary WHERE run_id = OLD.id)
BEGIN SELECT RAISE(ABORT, 'SUMMARY_REQUIRED'); END;

CREATE TRIGGER run_summary_only_for_running BEFORE INSERT ON run_summary
WHEN NOT EXISTS (SELECT 1 FROM run WHERE id = NEW.run_id AND state = 'running')
BEGIN SELECT RAISE(ABORT, 'RUN_NOT_RUNNING'); END;

-- Plan freeze (Requirement 28, DDR-14).
CREATE TRIGGER plan_freeze_insert_change BEFORE INSERT ON plan_change
WHEN NOT EXISTS (SELECT 1 FROM run WHERE plan_id = NEW.plan_id AND state = 'planned')
BEGIN SELECT RAISE(ABORT, 'PLAN_FROZEN'); END;

-- frozen_seq NULL -> value is allowed while the Run is still planned (start sets
-- frozen_seq first, then moves the Run to running).
CREATE TRIGGER plan_freeze_update BEFORE UPDATE ON plan
WHEN EXISTS (SELECT 1 FROM run WHERE plan_id = OLD.id AND state <> 'planned')
  OR OLD.frozen_seq IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'PLAN_FROZEN'); END;

CREATE TRIGGER plan_immutable_columns BEFORE UPDATE ON plan
WHEN NEW.config_id IS NOT OLD.config_id
  OR NEW.window_length IS NOT OLD.window_length
  OR NEW.eligible_count IS NOT OLD.eligible_count
  OR NEW.history_run_ids_json IS NOT OLD.history_run_ids_json
  OR NEW.forecast_fingerprint IS NOT OLD.forecast_fingerprint
  OR NEW.initial_basis IS NOT OLD.initial_basis
  OR NEW.initial_target_values_json IS NOT OLD.initial_target_values_json
  OR NEW.commit_seq IS NOT OLD.commit_seq
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

CREATE TRIGGER plan_change_append_only_update BEFORE UPDATE ON plan_change
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;
CREATE TRIGGER plan_change_append_only_delete BEFORE DELETE ON plan_change
BEGIN SELECT RAISE(ABORT, 'IMMUTABLE'); END;

CREATE TRIGGER plan_frozen_at_start BEFORE UPDATE OF state ON run
WHEN OLD.state = 'planned' AND NEW.state = 'running'
 AND NOT EXISTS (SELECT 1 FROM plan WHERE id = NEW.plan_id AND frozen_seq IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'PLAN_NOT_FROZEN'); END;

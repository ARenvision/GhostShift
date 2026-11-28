-- GhostShift derived view (migration 0003, task 13.7). Design: "Derived views",
-- Requirements 15.3-15.7, 15.9, 15.11, 14.13.
-- One row per (run, method, outcome) for a Target_Run that is scored: the Run is
-- completed, BOTH the neural and the baseline forecast of its Plan are available,
-- and both were saved before execution (forecast.commit_seq < run.started_seq).
-- Because both methods must qualify, every scored run has rows for both methods.
-- Unit decision: minute outcomes are converted in this view with "/ 600.0"
-- (10 ticks per second * 60 = 600 ticks per minute, the single factor in
-- ghostshift.engine.units.TICKS_PER_MINUTE). The Python lint scans only .py
-- files; evaluate.py reads the view and contains no conversion.
-- Signed error = actual - predicted. Bounded = adjusted_value (primary);
-- raw = raw_value (secondary).

CREATE VIEW v_forecast_error AS
WITH scored AS (
  SELECT r.id AS run_id, r.plan_id AS plan_id, r.started_seq AS started_seq
  FROM run r
  WHERE r.state = 'completed'
    AND r.started_seq IS NOT NULL
    AND EXISTS (SELECT 1 FROM run_summary s WHERE s.run_id = r.id)
    AND (SELECT COUNT(DISTINCT f.method) FROM forecast f
         WHERE f.plan_id = r.plan_id AND f.status = 'available'
           AND f.commit_seq < r.started_seq) = 2
),
actuals AS (
  SELECT run_id, 'defect_count' AS outcome, CAST(defect_count AS REAL) AS actual, 'count' AS unit
    FROM run_summary
  UNION ALL
  SELECT run_id, 'correction_effort_min', correction_work_ticks / 600.0, 'minutes' FROM run_summary
  UNION ALL
  SELECT run_id, 'full_stop_min', full_stop_ticks / 600.0, 'minutes' FROM run_summary
  UNION ALL
  SELECT run_id, 'slowdown_loss_min', slowdown_loss_ticks / 600.0, 'minutes' FROM run_summary
  UNION ALL
  SELECT run_id, 'finish_min', t_finish_ticks / 600.0, 'minutes' FROM run_summary
)
SELECT
  sc.run_id AS run_id,
  f.method AS method,
  fv.outcome AS outcome,
  fv.unit AS unit,
  fv.adjusted_value AS predicted_bounded,
  fv.raw_value AS predicted_raw,
  a.actual AS actual,
  a.actual - fv.adjusted_value AS signed_error_bounded,
  ABS(a.actual - fv.adjusted_value) AS abs_error_bounded,
  a.actual - fv.raw_value AS signed_error_raw,
  ABS(a.actual - fv.raw_value) AS abs_error_raw
FROM scored sc
JOIN forecast f ON f.plan_id = sc.plan_id
  AND f.status = 'available' AND f.commit_seq < sc.started_seq
JOIN forecast_value fv ON fv.forecast_id = f.id
JOIN actuals a ON a.run_id = sc.run_id AND a.outcome = fv.outcome;

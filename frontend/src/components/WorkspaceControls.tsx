// Workspace controls: current counts, Start fresh, and archive restore (Requirements 31.2, 31.7, 31.9, 32.22).
// Start fresh and restore are confirmed here; the Backend decides whether a switch is allowed.
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api, isApiError } from "../api/client";
import { useWorkspace } from "../api/hooks";
import type { WorkspaceArchive } from "../api/types";
import { usePlanner } from "../state/plannerContext";

type Confirm = { kind: "fresh" } | { kind: "restore"; archive: WorkspaceArchive };

/** Names the failed step from `details.step`, else the error code (Requirement 31.8). */
export function switchErrorText(e: unknown): string {
  if (isApiError(e)) {
    const step = typeof e.details.step === "string" ? e.details.step : null;
    return step
      ? `The ${step} step failed (${e.code}). ${e.message}`
      : `${e.code}: ${e.message}`;
  }
  return e instanceof Error ? e.message : "The request failed.";
}

function formatCreated(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export function WorkspaceControls({ onSwitched, onPendingChange }: {
  onSwitched: () => void;
  onPendingChange?: (pending: boolean) => void;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const planner = usePlanner();
  const workspace = useWorkspace();
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (confirm) cancelRef.current?.focus();
  }, [confirm]);

  useEffect(() => { onPendingChange?.(pending); }, [pending, onPendingChange]);

  const ws = workspace.data;
  // Do not offer a switch using stale cached permission while a fresh workspace check is in flight.
  const canSwitch = ws?.can_switch === true && !workspace.isFetching;

  async function doSwitch(c: Confirm) {
    setPending(true);
    setError(null);
    try {
      if (c.kind === "fresh") await api.startFresh();
      else await api.restoreArchive(c.archive.archive_id);
    } catch (e) {
      setPending(false);
      setConfirm(null);
      setError(switchErrorText(e));
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      return;
    }
    // Requirement 31.9: nothing from the previous workspace may remain visible.
    qc.clear();
    planner.reset();
    onSwitched();
    navigate("/warehouse");
  }

  return (
    <div className="workspace-section" aria-label="Workspace controls">
      {workspace.isError && <p role="alert">The workspace state could not be loaded.</p>}
      {ws && (
        <p className="muted">
          Current workspace: {ws.current.plans} plans, {ws.current.runs} runs, {ws.current.completed_runs}{" "}
          completed.
        </p>
      )}
      {ws && !canSwitch && (
        <p role="status" className="workspace-blocked">
          A run is running or paused. It must first finish or be cancelled before you can start fresh or
          restore an archive.
          {ws.blocked_reason ? ` (${ws.blocked_reason})` : ""}
        </p>
      )}
      {error && <p role="alert">{error}</p>}

      {confirm ? (
        <div className="confirm-box" role="group" aria-label="Confirm workspace change">
          {confirm.kind === "fresh" ? (
            <p>
              <strong>Start fresh?</strong> The current workspace is archived first, so you can restore it
              later. Then plans, runs, forecasts, and evaluation history are cleared. The fixed scenario,
              settings, and artwork are kept.
            </p>
          ) : (
            <p>
              <strong>Restore the archive from {formatCreated(confirm.archive.created_at)}?</strong> The
              current workspace is archived first. Then the workspace is replaced by that archive (
              {confirm.archive.plans} plans, {confirm.archive.runs} runs, {confirm.archive.completed_runs}{" "}
              completed).
            </p>
          )}
          {pending && <p role="status">Switching workspace…</p>}
          <div className="action-row">
            <button
              type="button"
              className="btn btn-danger"
              disabled={pending || !canSwitch}
              onClick={() => void doSwitch(confirm)}
            >
              {confirm.kind === "fresh" ? "Confirm start fresh" : "Confirm restore"}
            </button>
            <button type="button" ref={cancelRef} disabled={pending} onClick={() => setConfirm(null)}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <>
          <p>
            <button
              type="button"
              className="btn-danger"
              disabled={!canSwitch || pending}
              onClick={() => setConfirm({ kind: "fresh" })}
            >
              Start fresh
            </button>
          </p>
          <h4>Archives</h4>
          {ws && ws.archives.length === 0 && <p className="muted">No archives yet.</p>}
          {ws && ws.archives.length > 0 && (
            <ul className="archive-list" aria-label="Archives">
              {ws.archives.map((a) => (
                <li key={a.archive_id}>
                  <span>
                    <time dateTime={a.created_at}>{formatCreated(a.created_at)}</time>: {a.plans} plans,{" "}
                    {a.runs} runs, {a.completed_runs} completed
                  </span>
                  <button
                    type="button"
                    disabled={!canSwitch || pending}
                    aria-label={`Restore archive from ${formatCreated(a.created_at)}`}
                    onClick={() => setConfirm({ kind: "restore", archive: a })}
                  >
                    Restore
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

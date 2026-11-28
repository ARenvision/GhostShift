// Live Floor (Requirements 17.1 to 17.6, 17.12, 17.13, 18.4, 27.2, 30.5, 30.10 to 30.13; DDR-17): status
// cards, the playback toolbar directly below them, the warehouse scene with the category panel, and the
// progress footer. All numbers come from the counter fold and snapshot, never from local operational
// formulas. The scene's presentation windows use the playback speed from the Backend sample and the line
// interval from /api/config. Final figures come from the backend summary on the Results view.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { deriveScene, type LineMode } from "../animation/deriveScene";
import { LINE_LABEL } from "../animation/renderer";
import { useActiveRun, useConfig, useFinishRun, usePauseRun, useResumeRun, useSetPlayback } from "../api/hooks";
import type { PlaybackSpeed } from "../api/types";
import { Accumulator } from "../components/Accumulator";
import { ConveyorCanvas, PackageLegend } from "../components/ConveyorCanvas";
import { PlaybackControls, speedLabel, speedStatusText } from "../components/PlaybackControls";
import { ProgressFooter, StatusBar } from "../components/StatusBar";
import { useReducedMotion } from "../hooks/useReducedMotion";
import { useLivePlayback, type LivePlaybackDeps } from "../live/useLivePlayback";

const SNAPSHOT_MODE: Record<string, LineMode> = { running: "running", slowdown: "slowed", stopped: "stopped" };
const RUN_DONE_LABEL: Record<string, string> = { completed: "Run completed", cancelled: "Run cancelled" };

export function LiveFloorView({ deps }: { deps?: LivePlaybackDeps } = {}) {
  const active = useActiveRun();

  // Keep showing the Run after it completes (the Active_Run query then returns null).
  const [remembered, setRemembered] = useState<string | null>(null);
  const activeId = active.data?.run_id ?? null;
  useEffect(() => {
    if (activeId !== null) setRemembered(activeId);
  }, [activeId]);
  const runId = activeId ?? remembered;

  if (runId === null) {
    if (active.isPending) return <p role="status">Loading the active run...</p>;
    return (
      <section aria-label="Live Floor" className="live-floor">
        <h2 className="view-title">Live Floor</h2>
        <p className="panel">
          No active run. <Link to="/warehouse">Go to the Warehouse</Link> to plan a shift and start a run.
        </p>
      </section>
    );
  }
  return <LiveFloorRun runId={runId} deps={deps} />;
}

export interface LiveFloorRunProps {
  runId: string;
  deps?: LivePlaybackDeps;
  /** Replaces the default "View results" and "Create next run" links once the Run has ended. */
  endedActions?: ReactNode;
  /** Hide the section heading (the Warehouse page has its own). */
  hideTitle?: boolean;
  /** Rendered directly above the status cards, with the run state and the existing resume and finish handlers. */
  banner?: (ctx: { runState: string; busy: boolean; onResume: () => void; onFinish: () => void }) => ReactNode;
}

/** Scene, status cards, playback controls, and category legend for one Run (reused by WarehouseView). */
export function LiveFloorRun({ runId, deps, endedActions, hideTitle = false, banner }: LiveFloorRunProps) {
  const config = useConfig();
  const reducedMotion = useReducedMotion();
  const live = useLivePlayback(runId, { reducedMotion, deps });
  const { view } = live;
  const pause = usePauseRun();
  const resume = useResumeRun();
  const finishRun = useFinishRun();
  const playback = useSetPlayback(runId ?? "");
  const [requested, setRequested] = useState<PlaybackSpeed | null>(null);
  // Banner "Finish shift now": the ref blocks a second click in the same tick, the state disables the buttons.
  const finishingRef = useRef(false);
  const [finishing, setFinishing] = useState(false);
  const qc = useQueryClient();
  const terminal = view.runState === "completed" || view.runState === "cancelled";
  const doneLabel = terminal ? (RUN_DONE_LABEL[view.runState] ?? "Run ended") : undefined;
  useEffect(() => {
    if (!terminal) return;
    // A Run can complete on its own at T_finish, without a run action that refreshes the caches.
    // Refresh the run lists (including the Active_Run), plans, history, and evaluation so Planning
    // never shows a finished Run as active.
    for (const key of [["runs"], ["plan"], ["history"], ["evaluation"], ["workspace"]]) void qc.invalidateQueries({ queryKey: key });
  }, [terminal, qc]);

  const lineMode = useMemo<LineMode>(() => {
    const m = deriveScene(view.events, view.displayedTicks).line.mode;
    if (m === "running" && !view.hasLiveEvents) return SNAPSHOT_MODE[view.snapshotLineMode] ?? "running";
    return m;
  }, [view.events, view.displayedTicks, view.hasLiveEvents, view.snapshotLineMode]);

  if (view.planned) {
    return (
      <section aria-label="Live Floor" className="live-floor">
        {!hideTitle && <h2 className="view-title">Live Floor</h2>}
        <p className="panel">
          This run has not started. <Link to="/warehouse">Go to the Warehouse</Link> to start it.
        </p>
      </section>
    );
  }

  const finished = view.runState === "completed" || view.runState === "cancelled";
  const errors = [pause.error, resume.error, finishRun.error, playback.error].filter((e): e is Error => e instanceof Error);
  const busy = pause.isPending || resume.isPending || finishRun.isPending || playback.isPending || finishing;

  // The Backend allows /finish only from running: a paused Run is resumed first, and /finish is sent only
  // after /resume succeeds. If resume fails, finish is not sent and the resume error is shown below.
  const bannerFinish = () => {
    if (finishingRef.current) return;
    finishingRef.current = true;
    setFinishing(true);
    void live
      .finish(async () => {
        if (view.runState === "paused") await resume.mutateAsync(runId);
        await finishRun.mutateAsync(runId);
      })
      .catch(() => undefined)
      .finally(() => {
        finishingRef.current = false;
        setFinishing(false);
      });
  };

  return (
    <section aria-label="Live Floor" className="live-floor">
      {!hideTitle && <h2 className="view-title">Live Floor</h2>}
      {!view.ready && <p role="status">Waiting for the first snapshot...</p>}
      {banner?.({
        runState: view.runState,
        busy,
        onResume: () => resume.mutate(runId),
        onFinish: bannerFinish,
      })}
      <StatusBar
        processed={view.counters.processed}
        accepted={view.counters.accepted}
        lineLabel={doneLabel ?? LINE_LABEL[lineMode]}
        lineRunning={!terminal && lineMode === "running"}
        finished={terminal}
        displayedTicks={view.displayedTicks}
        runState={view.runState}
        connection={view.connection}
        showProgress={false}
      />
      {/* Requirement 30.5: the toolbar sits directly below the status cards, visible without scrolling. */}
      <div className="toolbar-row">
        <PlaybackControls
          runState={view.runState}
          speed={view.speed}
          busy={busy}
          emphasizeResume={!banner}
          onPause={() => pause.mutate(runId)}
          onResume={() => resume.mutate(runId)}
          onSpeed={(s) => {
            setRequested(s);
            playback.mutate({ speed: s });
          }}
          onFinish={() => void live.finish(() => finishRun.mutateAsync(runId)).catch(() => undefined)}
        />
        <p className="toolbar-status" role="status" data-testid="speed-status">
          {speedStatusText(view.runState, view.speed, doneLabel)}
          {requested !== null && requested !== view.speed && !finished ? ` (${speedLabel(requested)} requested)` : ""}
        </p>
        {finished &&
          (endedActions ?? (
            <span className="run-done-links">
              <Link to={view.runState === "completed" ? `/results/${encodeURIComponent(runId)}` : "/results"}>View results</Link>
              <Link to="/warehouse" className="btn btn-primary">
                Create next run
              </Link>
            </span>
          ))}
      </div>
      {errors.map((e, i) => (
        <p key={i} role="alert">
          {e.message}
        </p>
      ))}
      <div className="live-grid">
        <div className="live-canvas panel panel-flush">
          <ConveyorCanvas
            events={view.events}
            simTime={view.displayedTicks}
            reducedMotion={reducedMotion}
            speed={view.speed}
            lineIntervalTicks={config.data?.scenario.line_interval_ticks}
            finishedLabel={doneLabel}
            runCompleted={view.runState === "completed"}
            queueSize={view.queueSize}
            inCorrection={view.counters.in_service}
          />
        </div>
        <div className="live-side">
          <Accumulator counters={view.counters} queueSize={view.queueSize} categoryNames={config.data?.error_categories} />
          <PackageLegend />
        </div>
      </div>
      <ProgressFooter processed={view.counters.processed} />
    </section>
  );
}

// Warehouse page (Requirement 32; DDR-19). One page for planning and the live floor. The page state is
// derived from the Backend and the planner context, never stored:
//   Running or Paused: an Active_Run exists.   Planning: the Planner opened the panel.
//   Ready: a planned Run exists.               Completed: the remembered Run ended and no newer plan exists.
//   Idle: otherwise.
// Opening the page issues only GET requests. PlanningPanel and LiveFloorRun are the one planning and the one
// live-floor implementation; nothing operational is computed here.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useActiveRun, useConfig, useRun, useRuns } from "../api/hooks";
import { WorkspaceControls } from "../components/WorkspaceControls";
import sceneUrl from "../assets/warehouse-scene.png";
import { usePlanner } from "../state/plannerContext";
import "../styles/warehouse.css";
import { LiveFloorRun } from "./LiveFloorView";
import { PlanningPanel } from "./PlanningPanel";

export type WarehouseState = "running" | "planning" | "ready" | "completed" | "idle";

export interface WarehouseStateInput {
  hasActiveRun: boolean;
  panelOpen: boolean;
  hasPlannedRun: boolean;
  rememberedEnded: boolean;
}

/** Pure derivation of the page state (DDR-19 item 2). Running covers Paused. */
export function deriveWarehouseState(i: WarehouseStateInput): WarehouseState {
  if (i.hasActiveRun) return "running";
  if (i.panelOpen) return "planning";
  if (i.hasPlannedRun) return "ready";
  if (i.rememberedEnded) return "completed";
  return "idle";
}

export type BannerVariant = "paused" | "running" | "completed" | "cancelled" | "ready" | "planning" | "idle";

const BANNER_TEXT: Record<BannerVariant, { title: string; text: string }> = {
  paused: {
    title: "You have a paused shift",
    text: "Resume this shift, or finish it to plan the next.",
  },
  running: {
    title: "Shift in progress",
    text: "Planning the next shift opens when it finishes. Use the controls below.",
  },
  completed: { title: "Shift complete", text: "" },
  cancelled: { title: "Shift cancelled", text: "" },
  ready: { title: "Your plan is saved", text: "Review the targets below, choose a speed, and start the shift." },
  planning: { title: "Plan a shift", text: "Fill in or choose targets, then save the plan." },
  idle: { title: "No shift is planned", text: "Plan a shift to choose targets and start the line." },
};

/** One status banner per page state: says where the Planner is and what the next step is. */
export function WarehouseBanner({ variant, children }: { variant: BannerVariant; children?: ReactNode }) {
  const { title, text } = BANNER_TEXT[variant];
  return (
    <div role="status" className="warehouse-banner" data-state={variant} data-testid="warehouse-banner">
      <h3>{title}</h3>
      {text && <p className="muted">{text}</p>}
      {children && <div className="warehouse-banner-actions">{children}</div>}
    </div>
  );
}

export function WarehouseView({ onSwitched }: { onSwitched?: () => void } = {}) {
  const [workspaceOpen, setWorkspaceOpen] = useState(false);
  const [workspaceBusy, setWorkspaceBusy] = useState(false);
  const workspaceToggle = useRef<HTMLButtonElement>(null);
  const closeWorkspace = () => {
    if (workspaceBusy) return;
    setWorkspaceOpen(false);
    workspaceToggle.current?.focus();
  };
  const pageRef = useRef<HTMLElement>(null);
  const planner = usePlanner();
  const active = useActiveRun();
  const planned = useRuns("planned");
  const config = useConfig();
  const activeId = active.data?.run_id ?? null;
  const remembered = useRun(activeId === null ? planner.rememberedRunId : null);

  const { rememberedRunId, setRememberedRunId } = planner;
  useEffect(() => {
    // A Run shown as active is the remembered Run, so it survives a visit to the guide.
    if (activeId !== null && activeId !== rememberedRunId) setRememberedRunId(activeId);
  }, [activeId, rememberedRunId, setRememberedRunId]);

  const hasPlannedRun = (planned.data?.runs ?? []).some((r) => r.state === "planned");
  const rememberedState = remembered.data?.state;
  const rememberedEnded = rememberedState === "completed" || rememberedState === "cancelled";
  const state = deriveWarehouseState({
    hasActiveRun: activeId !== null,
    panelOpen: planner.panelOpen,
    hasPlannedRun,
    rememberedEnded,
  });

  const loading = active.isPending || planned.isPending;
  const shownRunId = state === "running" ? activeId : state === "completed" ? planner.rememberedRunId : null;
  const shownPlanId = state === "running" ? active.data?.plan_id : remembered.data?.plan_id;

  useEffect(() => {
    const page = pageRef.current;
    if (!page || typeof window.requestAnimationFrame !== "function") return;
    let frame = 0;
    let disposed = false;
    const measure = () => {
      if (disposed) return;
      if (workspaceOpen || window.innerWidth < 1100) {
        page.style.removeProperty("--warehouse-max-width");
        return;
      }
      const grid = page.querySelector<HTMLElement>(".live-grid, .warehouse-idle");
      const main = page.parentElement;
      if (!grid || !main) {
        page.style.removeProperty("--warehouse-max-width");
        return;
      }
      const mainStyle = getComputedStyle(main);
      const availableWidth = main.clientWidth - parseFloat(mainStyle.paddingLeft) - parseFloat(mainStyle.paddingRight);
      if (availableWidth <= 0 || grid.getBoundingClientRect().width <= 0) return;
      const rowGap = parseFloat(getComputedStyle(page).rowGap) || 8;
      const footer = page.querySelector<HTMLElement>(".progress-footer");
      const summary = page.querySelector<HTMLElement>(".warehouse-plan-summary > summary");
      // Expanded plan details may scroll. Reserve the collapsed summary, progress and real chrome;
      // never crop the artwork or reduce its height independently of its width.
      const below = 12 + parseFloat(mainStyle.paddingBottom)
        + (footer ? footer.getBoundingClientRect().height + rowGap : 0)
        + (summary ? summary.getBoundingClientRect().height + rowGap + 4 : 0);
      const sceneHeight = Math.max(160, window.innerHeight - grid.getBoundingClientRect().top - below);
      const gridGap = parseFloat(getComputedStyle(grid).columnGap) || 12;
      const width = Math.min(availableWidth, Math.max(960, sceneHeight * 2 / 0.72 + gridGap));
      const current = parseFloat(page.style.getPropertyValue("--warehouse-max-width"));
      if (!Number.isFinite(current) || Math.abs(current - width) > 0.5) {
        page.style.setProperty("--warehouse-max-width", `${Math.floor(width)}px`);
      }
    };
    const schedule = () => {
      window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(measure);
    };
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(schedule);
    observer?.observe(page);
    if (page.parentElement) observer?.observe(page.parentElement);
    for (const element of page.querySelectorAll(".warehouse-banner, .status-bar, .toolbar-row, .progress-footer, .warehouse-plan-summary > summary")) {
      observer?.observe(element);
    }
    window.addEventListener("resize", schedule);
    void document.fonts?.ready.then(() => { if (!disposed) schedule(); });
    schedule();
    return () => {
      disposed = true;
      observer?.disconnect();
      window.removeEventListener("resize", schedule);
      window.cancelAnimationFrame(frame);
    };
  }, [state, loading, shownRunId, workspaceOpen]);

  return (
    <section ref={pageRef} aria-label="Warehouse" className="warehouse-page" data-state={state}>
      <h2 className="view-title">Warehouse</h2>
      <button
        ref={workspaceToggle}
        type="button"
        className="btn warehouse-workspace-toggle"
        aria-expanded={workspaceOpen}
        aria-controls="warehouse-workspace-panel"
        disabled={workspaceBusy}
        onClick={() => workspaceOpen ? closeWorkspace() : setWorkspaceOpen(true)}
      >
        Start fresh / Restore
      </button>
      {workspaceOpen && (
        <aside id="warehouse-workspace-panel" className="panel warehouse-workspace-panel" aria-label="Start fresh and restore">
          <div className="warehouse-workspace-heading">
            <h3>Workspace controls</h3>
            <button type="button" className="btn" disabled={workspaceBusy} onClick={closeWorkspace}>Close workspace controls</button>
          </div>
          <p>Start fresh archives this workspace and opens an empty one. Restore brings back a saved archive. Both ask for confirmation.</p>
          <WorkspaceControls
            onPendingChange={setWorkspaceBusy}
            onSwitched={() => {
              setWorkspaceOpen(false);
              setWorkspaceBusy(false);
              onSwitched?.();
            }}
          />
        </aside>
      )}
      {loading && <p role="status">Loading the warehouse...</p>}

      {!loading && shownRunId !== null && (
        <>
          <LiveFloorRun
            runId={shownRunId}
            hideTitle
            endedActions={<></>}
            banner={(ctx) => {
              if (ctx.runState === "paused")
                return (
                  <WarehouseBanner variant="paused">
                    <button type="button" className="btn btn-primary" disabled={ctx.busy} onClick={ctx.onResume}>
                      Resume shift
                    </button>
                    <button type="button" className="btn" disabled={ctx.busy} onClick={ctx.onFinish}>
                      Finish shift now
                    </button>
                    <Link to="/guide#operating">What do these do?</Link>
                  </WarehouseBanner>
                );
              if (ctx.runState === "running") return <WarehouseBanner variant="running" />;
              if (ctx.runState === "completed" || ctx.runState === "cancelled")
                return (
                  <WarehouseBanner variant={ctx.runState}>
                    <button type="button" className="btn btn-primary" onClick={() => planner.setPanelOpen(true)}>
                      Plan next shift
                    </button>
                    <Link to={ctx.runState === "cancelled" ? "/results" : `/results/${encodeURIComponent(shownRunId)}`}>
                      View results
                    </Link>
                  </WarehouseBanner>
                );
              return null;
            }}
          />
          {shownPlanId && (
            <details className="details warehouse-plan-summary">
              <summary>Saved plan for this shift</summary>
              <PlanningPanel planId={shownPlanId} summary />
            </details>
          )}
        </>
      )}

      {!loading && (state === "planning" || state === "ready") && (
        <>
          <WarehouseBanner variant={state} />
          <PlanningPanel
            onStarted={(runId) => {
              planner.setRememberedRunId(runId);
              planner.setPanelOpen(false);
            }}
          />
        </>
      )}

      {!loading && state === "idle" && (
        <div className="warehouse-idle">
          <div className="warehouse-idle-art panel panel-flush">
            <img src={sceneUrl} alt="Warehouse line, idle" className="warehouse-idle-img" />
            <span className="warehouse-idle-label">Idle preview</span>
          </div>
          <div className="warehouse-idle-actions">
            <WarehouseBanner variant="idle">
              <button type="button" className="btn btn-primary" onClick={() => planner.setPanelOpen(true)}>
                Plan a shift
              </button>
            </WarehouseBanner>
            {config.data && (
              <p className="muted">
                {config.data.scenario.package_count.toLocaleString("en-US")} packages per shift.
              </p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

export default WarehouseView;

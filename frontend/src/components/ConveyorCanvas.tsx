// Warehouse scene (Requirements 17.1, 17.2, 17.7, 30.10 to 30.12; DDR-17): canvas drawing of the derived
// scene, ghost overlay, stage labels, a legend, and a text alternative. Speed only sets presentation
// windows and the drawn subset; counters always include every revealed event. Under reduced motion there
// is no animation loop; the canvas redraws on each step update.
import { useEffect, useMemo, useRef, useState } from "react";
import type { RunEvent } from "../api/types";
import {
  MAX_MOVING,
  cleanStride,
  deriveScene,
  presentationWindows,
  stageCounts,
  type Scene,
} from "../animation/deriveScene";
import { LINE_LABEL, drawScene, spriteUrl, whenAssetsReady } from "../animation/renderer";
import { SCENE_H, SCENE_W, SPRITE_CROP, STAGE_LABELS } from "../animation/warehouseScene";
import { layoutCartons } from "../animation/cartonLayout";
import { GhostLayer } from "./GhostLayer";

export interface ConveyorCanvasProps {
  events: readonly RunEvent[];
  simTime: number;
  reducedMotion: boolean;
  /** Playback speed and line interval select the presentation windows (DDR-17 item 5). */
  speed?: number;
  lineIntervalTicks?: number;
  /** Set when the Run has ended (for example "Run completed"): the scene stops and shows this label. */
  finishedLabel?: string;
  /** The Run completed: once nothing waits or is in correction, the scene is cleared. */
  runCompleted?: boolean;
  /** Authoritative Correction_Queue size and in-correction count (counter fold); the local event log may start at a snapshot. */
  queueSize?: number;
  inCorrection?: number;
}

const HIDDEN: React.CSSProperties = {
  position: "absolute",
  width: 1,
  height: 1,
  overflow: "hidden",
  clip: "rect(0 0 0 0)",
  whiteSpace: "nowrap",
};

const pct = (f: number) => `${(f * 100).toFixed(2)}%`;

/** Legend carton cut from the same sprite (package-sprite.png is 1536 x 1024; SPRITE_CROP is the carton). */
const LEGEND_W = 30;
const SPRITE_PX = { w: 1536, h: 1024 } as const;

function LegendCarton({ kind }: { kind: "normal" | "affected" | "correcting" | "corrected" }) {
  const k = LEGEND_W / SPRITE_CROP.w;
  return (
    <span
      aria-hidden="true"
      className={`legend-carton legend-${kind}`}
      style={{
        width: LEGEND_W,
        height: Math.round(SPRITE_CROP.h * k),
        backgroundImage: `url(${spriteUrl})`,
        backgroundSize: `${SPRITE_PX.w * k}px ${SPRITE_PX.h * k}px`,
        backgroundPosition: `${-SPRITE_CROP.x * k}px ${-SPRITE_CROP.y * k}px`,
      }}
    />
  );
}

export function ConveyorCanvas({ events, simTime, reducedMotion, speed, lineIntervalTicks, finishedLabel, runCompleted = false, queueSize, inCorrection }: ConveyorCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 640, height: 320 });
  // Repaint once the background and the carton sprite have loaded.
  const [assetTick, setAssetTick] = useState(0);
  useEffect(() => whenAssetsReady(() => setAssetTick((n) => n + 1)), []);

  const windows = useMemo(
    () => (speed !== undefined && lineIntervalTicks !== undefined ? presentationWindows(speed, lineIntervalTicks) : undefined),
    [speed, lineIntervalTicks],
  );
  const stride = windows && lineIntervalTicks !== undefined ? cleanStride(windows, lineIntervalTicks) : 1;
  const scene = useMemo(
    () => deriveScene(events, simTime, { windows, cleanStride: stride }),
    [events, simTime, windows, stride],
  );
  const counts = useMemo(() => stageCounts(events, simTime), [events, simTime]);
  const sceneRef = useRef<Scene>(scene);
  sceneRef.current = scene;
  // Completed with every package accepted: no carton is left on a belt (presentation of the final state).
  const waitingNow = queueSize ?? counts.queued;
  const cleared = runCompleted && waitingNow === 0 && (inCorrection ?? counts.inCorrection) === 0;
  const lineLabel = cleared ? "Run completed: all packages accepted" : finishedLabel;
  const drawRef = useRef({ queueSize: waitingNow, cleared, lineLabel });
  drawRef.current = { queueSize: waitingNow, cleared, lineLabel };

  // Resize changes drawing only.
  useEffect(() => {
    const el = wrapRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      const r = entries[0]?.contentRect;
      if (r && r.width > 0 && r.height > 0) setSize({ width: r.width, height: r.height });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext?.("2d") ?? null;
    if (!canvas || !ctx) return;
    const dpr = (typeof window !== "undefined" && window.devicePixelRatio) || 1;
    canvas.width = Math.round(size.width * dpr);
    canvas.height = Math.round(size.height * dpr);
    const paint = (wallMs: number) => {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      drawScene(ctx, sceneRef.current, { width: size.width, height: size.height, reducedMotion, wallMs, still: finishedLabel !== undefined, ...drawRef.current });
    };
    if (reducedMotion || finishedLabel !== undefined) {
      paint(0);
      return;
    }
    let raf = 0;
    const loop = (t: number) => {
      paint(t);
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
    // The loop reads the latest scene through sceneRef. Depending on scene here would cancel each
    // pending frame on every re-render (playback re-renders every frame) and the canvas would never paint.
  }, [size, reducedMotion, finishedLabel, assetTick]);

  // Reduced motion has no loop: redraw on each step update.
  useEffect(() => {
    if (!reducedMotion && finishedLabel === undefined) return;
    const ctx = canvasRef.current?.getContext?.("2d") ?? null;
    if (!ctx) return;
    const dpr = (typeof window !== "undefined" && window.devicePixelRatio) || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    drawScene(ctx, scene, { width: size.width, height: size.height, reducedMotion, wallMs: 0, still: finishedLabel !== undefined, ...drawRef.current });
  }, [scene, size, reducedMotion, finishedLabel, assetTick]);

  return (
    // The legend sits outside the fixed-aspect scene box: over the scene on wide screens, below it on narrow ones.
    <div className="scene-wrap">
    <div
      ref={wrapRef}
      data-testid="conveyor"
      data-reduced-motion={reducedMotion ? "true" : "false"}
      data-drawn-packages={cleared ? 0 : scene.packages.length}
      data-cleared={cleared ? "true" : "false"}
      data-queue-overflow={cleared ? 0 : layoutCartons(scene, reducedMotion, waitingNow).queueOverflow}
      className="scene"
    >
      <canvas ref={canvasRef} aria-hidden="true" className="scene-canvas" />
      <GhostLayer ghosts={cleared ? [] : scene.ghosts} reducedMotion={reducedMotion} ghostTicks={scene.windows.ghost} />
      {STAGE_LABELS.map((l) => (
        <span key={l.text} className="scene-label" style={{ left: pct(l.x / SCENE_W), top: pct(l.y / SCENE_H) }}>
          {l.text}
        </span>
      ))}
    <ul data-testid="conveyor-text-alt" aria-label="Conveyor status" style={{ ...HIDDEN, margin: 0, padding: 0, listStyle: "none" }}>
        <li>{finishedLabel ?? LINE_LABEL[scene.line.mode]}</li>
        <li>Inspected packages: {counts.inspected}</li>
        <li>Accepted packages: {counts.accepted}</li>
        <li>Affected packages waiting in the correction queue: {counts.queued}</li>
        <li>Affected packages in correction: {counts.inCorrection}</li>
        <li>Affected packages detected: {counts.affected}</li>
        <li>Interruptions started: {counts.interruptions}</li>
        <li>
          Drawn moving packages: {scene.packages.length} (at most {MAX_MOVING}; counts above include all packages)
        </li>
      </ul>
    </div>
    </div>
  );
}

/** Package legend as plain DOM, rendered outside the scene box (DDR-19 item 4). */
export function PackageLegend() {
  return (
    <ul className="package-legend" aria-label="Package legend">
      <li><LegendCarton kind="normal" /> Normal package</li>
      <li><LegendCarton kind="affected" /> Affected package (category shape)</li>
      <li><LegendCarton kind="correcting" /> In correction</li>
      <li><LegendCarton kind="corrected" /> Corrected, accepted</li>
    </ul>
  );
}

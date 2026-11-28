// Warehouse scene drawing (Requirements 17.1, 17.7, 30.10, 30.11; DDR-17 item 6). The supplied background
// (warehouse-scene.png) is drawn in its own 1774 x 887 pixel space; cartons (package-sprite.png, cropped
// to the carton) follow paths traced on that image, and foreground equipment is redrawn from the image
// over the cartons so they pass behind it. Every carton comes from the Scene, which is derived from
// revealed events; nothing here is data. Resizing changes drawing only (17.11).
import sceneUrl from "../assets/warehouse-scene.png";
import spriteUrl from "../assets/package-sprite.png";
import type { LineMode, Scene } from "./deriveScene";
import { layoutCartons } from "./cartonLayout";
import { SHAPE_POLYGONS, styleFor } from "./ghostStyles";
import {
  MAIN_BELT,
  OCCLUDERS,
  SCANNER,
  SCENE_H,
  SCENE_W,
  SPRITE_CROP,
  cartonWidth,
  type Pt,
} from "./warehouseScene";

export { spriteUrl };

export interface DrawOptions {
  width: number;
  height: number;
  /** Step updates: packages snap to stage positions and nothing animates. */
  reducedMotion: boolean;
  /** Wall time in ms, used only for the scanner light. */
  wallMs?: number;
  /** The Run has ended: the scanner stops. */
  still?: boolean;
  /** Badge text that replaces the Line state, for example "Run completed". */
  lineLabel?: string;
  /** Correction_Queue size from the counter fold (sets the overflow count). */
  queueSize?: number;
  /** Draw no cartons: a completed Run with every package accepted. */
  cleared?: boolean;
}

export const LINE_LABEL: Record<LineMode, string> = {
  running: "Line running",
  stopped: "Line stopped",
  slowed: "Line slowed",
  interrupted: "Line interrupted",
};

const BADGE: Record<LineMode, string> = {
  running: "rgba(54, 210, 107, 0.9)",
  stopped: "rgba(214, 69, 69, 0.92)",
  slowed: "rgba(232, 168, 32, 0.92)",
  interrupted: "rgba(214, 69, 69, 0.92)",
};

// ---- Assets: loaded once; the carton is pre-rendered (cropped and scaled) in two variants. ----

interface Assets {
  scene: HTMLImageElement;
  normal: HTMLCanvasElement;
  affected: HTMLCanvasElement;
}

let assets: Assets | null = null;
let loading = false;
const waiters = new Set<() => void>();
const VARIANT_W = 192;

function variant(sprite: HTMLImageElement, tint: string | null): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = VARIANT_W;
  c.height = Math.round((VARIANT_W * SPRITE_CROP.h) / SPRITE_CROP.w);
  const x = c.getContext?.("2d") ?? null;
  if (!x) return c;
  x.drawImage(sprite, SPRITE_CROP.x, SPRITE_CROP.y, SPRITE_CROP.w, SPRITE_CROP.h, 0, 0, c.width, c.height);
  if (tint) {
    // Tint only the carton's own pixels (source-atop keeps the transparent margin clear).
    x.globalCompositeOperation = "source-atop";
    x.fillStyle = tint;
    x.fillRect(0, 0, c.width, c.height);
  }
  return c;
}

function load(): void {
  if (loading || typeof Image === "undefined" || typeof document === "undefined") return;
  loading = true;
  const scene = new Image();
  const sprite = new Image();
  let pending = 2;
  const done = () => {
    pending -= 1;
    if (pending > 0) return;
    assets = { scene, normal: variant(sprite, null), affected: variant(sprite, "rgba(118, 74, 214, 0.62)") };
    for (const cb of [...waiters]) cb();
    waiters.clear();
  };
  scene.onload = done;
  sprite.onload = done;
  scene.src = sceneUrl;
  sprite.src = spriteUrl;
}

export function assetsReady(): boolean {
  return assets !== null;
}

/** Calls cb once both images are loaded (immediately if they already are). Returns an unsubscribe. */
export function whenAssetsReady(cb: () => void): () => void {
  if (assets) {
    cb();
    return () => undefined;
  }
  waiters.add(cb);
  load();
  return () => waiters.delete(cb);
}

// Package placement lives in cartonLayout.ts (pure, unit-tested).
export { placePackage } from "./cartonLayout";

// ---- Drawing ----

function addPoly(ctx: CanvasRenderingContext2D, pts: readonly Pt[]): void {
  pts.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
  ctx.closePath();
}

type CartonKind = "normal" | "affected" | "correcting" | "corrected";

/** Bottom of the drawn carton below the path point, as a fraction of its height (seats it on the rollers). */
const SEAT = 0.3;

function drawCarton(ctx: CanvasRenderingContext2D, a: Assets, at: Pt, kind: CartonKind, category: number | null): void {
  const [x, y] = at;
  const w = cartonWidth(y);
  const h = (w * SPRITE_CROP.h) / SPRITE_CROP.w;
  const left = x - w / 2;
  const top = y + SEAT * h - h;
  const violet = kind === "affected" || kind === "correcting";
  ctx.save();
  if (kind === "correcting") {
    ctx.shadowColor = "#b48cff";
    ctx.shadowBlur = w * 0.45;
  }
  ctx.drawImage(violet ? a.affected : a.normal, left, top, w, h);
  ctx.restore();
  if (violet && category !== null) {
    // Category marker on the front face: shape and color (never color alone).
    const st = styleFor(category);
    const cx = left + w * 0.33;
    const cy = top + h * 0.6;
    const r = w * 0.12;
    ctx.beginPath();
    SHAPE_POLYGONS[st.shape].forEach(([px, py], i) => (i === 0 ? ctx.moveTo(cx + px * r, cy + py * r) : ctx.lineTo(cx + px * r, cy + py * r)));
    ctx.closePath();
    ctx.fillStyle = st.color;
    ctx.fill();
    ctx.lineWidth = Math.max(1, w * 0.025);
    ctx.strokeStyle = "#ffffff";
    ctx.stroke();
  }
  if (kind === "correcting") {
    ctx.save();
    ctx.strokeStyle = "#e3d4ff";
    ctx.lineWidth = Math.max(1.5, w * 0.035);
    ctx.setLineDash([w * 0.08, w * 0.05]);
    ctx.strokeRect(left - 2, top - 2, w + 4, h + 4);
    ctx.restore();
  }
  if (kind === "corrected") {
    // Corrected and accepted: a violet seal over the tape.
    ctx.fillStyle = "rgba(124, 82, 230, 0.95)";
    ctx.fillRect(left + w * 0.42, top + h * 0.08, w * 0.09, h * 0.32);
  }
}

/** Explicit queue overflow: "+N waiting" in the slot after the last drawn queue carton. */
function overflowMarker(ctx: CanvasRenderingContext2D, at: Pt, n: number): void {
  const text = "+" + n + " waiting";
  ctx.save();
  ctx.font = "700 26px Barlow, sans-serif";
  const w = ctx.measureText(text).width + 24;
  const h = 36;
  const x = at[0] - w / 2;
  const y = at[1] - h;
  ctx.fillStyle = "rgba(43, 26, 92, 0.94)";
  ctx.strokeStyle = "#b48cff";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.roundRect?.(x, y, w, h, 8);
  if (!ctx.roundRect) ctx.rect(x, y, w, h);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#f1ebff";
  ctx.textBaseline = "middle";
  ctx.textAlign = "center";
  ctx.fillText(text, at[0], y + h / 2);
  ctx.restore();
}

function badge(ctx: CanvasRenderingContext2D, o: DrawOptions, label: string, color: string): void {
  ctx.font = "600 13px Barlow, sans-serif";
  const tw = ctx.measureText(label).width;
  const x = o.width - tw - 32;
  ctx.fillStyle = color;
  ctx.fillRect(x, 12, tw + 20, 24);
  ctx.fillStyle = "#0b0d10";
  ctx.textBaseline = "middle";
  ctx.fillText(label, x + 10, 24);
}

export function drawScene(ctx: CanvasRenderingContext2D, scene: Scene, o: DrawOptions): void {
  const mode = scene.line.mode;
  const label = o.lineLabel ?? LINE_LABEL[mode];
  const badgeColor = o.lineLabel ? "rgba(170, 178, 190, 0.92)" : BADGE[mode];
  ctx.clearRect(0, 0, o.width, o.height);
  const a = assets;
  if (!a) {
    load();
    ctx.fillStyle = "#111318";
    ctx.fillRect(0, 0, o.width, o.height);
    badge(ctx, o, label, badgeColor);
    return;
  }
  // One transform for the image, the paths, and the occluders: scene pixels to canvas pixels.
  const s = Math.max(o.width / SCENE_W, o.height / SCENE_H);
  const ox = (o.width - SCENE_W * s) / 2;
  const oy = (o.height - SCENE_H * s) / 2;
  const moving = !o.reducedMotion && !o.still && mode !== "stopped" && mode !== "interrupted";
  const pulse = moving ? 0.5 + 0.5 * Math.sin((o.wallMs ?? 0) / 260) : 0;
  ctx.save();
  ctx.translate(ox, oy);
  ctx.scale(s, s);
  ctx.drawImage(a.scene, 0, 0, SCENE_W, SCENE_H);

  ctx.save();
  ctx.globalAlpha = moving ? 0.08 + 0.14 * pulse : 0.04;
  ctx.fillStyle = "#5ee7ff";
  ctx.beginPath();
  addPoly(ctx, SCANNER);
  ctx.fill();
  ctx.restore();

  if (mode !== "running") {
    ctx.save();
    ctx.globalAlpha = 0.3;
    ctx.strokeStyle = mode === "slowed" ? "#e8a820" : "#d64545";
    ctx.lineWidth = 34;
    ctx.lineJoin = "round";
    ctx.beginPath();
    MAIN_BELT.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
    ctx.stroke();
    ctx.restore();
  }

  // Cartons from the layout (one at the gate, a capped queue with an overflow count). A cleared scene
  // (a completed Run with every package accepted) draws no cartons.
  const layout = o.cleared ? { items: [], queueOverflow: 0, overflowAt: null } : layoutCartons(scene, o.reducedMotion, o.queueSize);
  for (const { p, at } of layout.items) {
    const kind: CartonKind =
      p.category === null ? "normal" : p.stage === "correcting" ? "correcting" : p.stage === "accepted" ? "corrected" : "affected";
    drawCarton(ctx, a, at, kind, p.category);
  }

  // Foreground equipment over the cartons: redraw those regions of the background.
  ctx.save();
  ctx.beginPath();
  for (const poly of OCCLUDERS) addPoly(ctx, poly);
  ctx.clip();
  ctx.drawImage(a.scene, 0, 0, SCENE_W, SCENE_H);
  ctx.restore();
  if (layout.overflowAt && layout.queueOverflow > 0) overflowMarker(ctx, layout.overflowAt, layout.queueOverflow);
  ctx.restore();

  badge(ctx, o, label, badgeColor);
}

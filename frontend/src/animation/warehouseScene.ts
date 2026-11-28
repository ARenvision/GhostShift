// Warehouse scene geometry (Requirement 30.10; DDR-17 item 6). Every value is in pixels of the supplied
// background warehouse-scene.png (1774 x 887), so the image, the carton paths, the occluders, and the DOM
// overlays share one coordinate system. Presentation only: positions come from revealed events via
// deriveScene; nothing here is operational data.

export const SCENE_W = 1774;
export const SCENE_H = 887;

export type Pt = readonly [number, number];

/** Visible carton inside package-sprite.png (1536 x 1024); the transparent margin is skipped. */
export const SPRITE_CROP = { x: 237, y: 67, w: 1058, h: 897 } as const;

/** Carton center on the belt inside the Inspection gate opening. */
export const GATE: Pt = [306, 401];
/** Main belt from the gate to the right edge (accepted output). */
export const MAIN_EXIT: readonly Pt[] = [[306, 401], [372, 398], [500, 392], [1000, 366], [1500, 341], [1800, 320]];
/** Main belt across the whole scene (Line state overlay). */
export const MAIN_BELT: readonly Pt[] = [[0, 414], [306, 401], ...MAIN_EXIT.slice(1)];
/** Gate -> along the main belt -> down the diverter chute -> start of the queue belt. */
export const DIVERT: readonly Pt[] = [
  [306, 401], [540, 390], [598, 402], [628, 440], [662, 488], [700, 545], [745, 590], [800, 612],
];
/** Correction_Queue from its head (next to the desk tower) back along the belt and up the chute. */
export const QUEUE_BACK: readonly Pt[] = [[1080, 621], [800, 612], [745, 590], [700, 545], [662, 488], [628, 440]];
/** Queue spacing along QUEUE_BACK. */
export const QUEUE_STEP = 58;
/** Queue head -> behind the desk tower -> onto the desk top (correction). */
export const TO_DESK: readonly Pt[] = [[1080, 621], [1150, 612], [1236, 604]];
/** Desk -> behind the correction worker -> return chute -> main belt -> right edge. */
export const RETURN: readonly Pt[] = [
  [1236, 604], [1330, 605], [1442, 604], [1520, 581], [1556, 524], [1571, 452], [1578, 388], [1604, 340], [1800, 320],
];

/** Foreground equipment redrawn over the cartons, so cartons pass behind it. */
export const OCCLUDERS: readonly (readonly Pt[])[] = [
  [[207, 195], [243, 200], [243, 386], [207, 392]], // gate, left wall
  [[371, 252], [489, 248], [489, 560], [371, 560]], // gate, right cabinet
  [[410, 300], [506, 295], [508, 385], [414, 390]], // gate monitor
  [[1099, 505], [1201, 500], [1201, 646], [1099, 646]], // correction desk tower
  [[1134, 630], [1424, 622], [1424, 782], [1134, 782]], // correction desk front
  [[1288, 600], [1300, 520], [1320, 470], [1345, 466], [1372, 515], [1398, 525], [1405, 640], [1400, 800], [1300, 800], [1295, 640]], // worker
];

/** Gate opening (scanner light while the line runs). */
export const SCANNER: readonly Pt[] = [[243, 262], [372, 282], [372, 386], [243, 389]];

/** Stage labels (DOM), anchored at their top center. */
export const STAGE_LABELS: readonly { text: string; x: number; y: number }[] = [
  { text: "Inspection", x: 300, y: 462 },
  { text: "Correction queue", x: 930, y: 664 },
  // Above the station monitor, clear of the beacon, the worker, and the legend.
  { text: "Correction", x: 1268, y: 420 },
  // Kept clear of the right edge, so a narrow scene does not clip it.
  { text: "Accepted", x: 1580, y: 262 },
];

/** Center of the ghost row (DOM), above the gate. */
export const GHOST_ROW: Pt = [306, 92];

/** Carton width in scene pixels at depth y (nearer belts are lower in the image and drawn larger). */
export function cartonWidth(y: number): number {
  return 56 * (0.8 + (0.5 * (y - 300)) / 400);
}

export function pathLength(path: readonly Pt[]): number {
  let d = 0;
  for (let i = 1; i < path.length; i++) d += Math.hypot(path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1]);
  return d;
}

/** Point at arc length d along the path, or null beyond its end. */
export function pointAtDistance(path: readonly Pt[], d: number): Pt | null {
  if (d < 0) return path[0];
  let left = d;
  for (let i = 1; i < path.length; i++) {
    const [ax, ay] = path[i - 1];
    const [bx, by] = path[i];
    const seg = Math.hypot(bx - ax, by - ay);
    if (left <= seg) {
      const f = seg === 0 ? 0 : left / seg;
      return [ax + (bx - ax) * f, ay + (by - ay) * f];
    }
    left -= seg;
  }
  return null;
}

/** Point at fraction t (0..1, clamped) of the path's arc length. */
export function pointAt(path: readonly Pt[], t: number): Pt {
  const f = Math.min(1, Math.max(0, t));
  return pointAtDistance(path, f * pathLength(path)) ?? path[path.length - 1];
}

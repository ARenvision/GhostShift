// Ghost effects above the Inspection gate. Each ghost comes from a revealed defect_detected event and
// carries its category color, category shape, and text label, so the category is never conveyed by
// color alone (Requirements 17.2, 18.4, 30.11). Ghosts sit in fixed, non-overlapping slots: at most
// GHOST_SLOTS are shown at once (the newest), each in its own column, and a ghost keeps its column for
// its whole lifetime. Presentation only: every category counter still counts every event.
import { GHOST_TICKS, type SceneGhost } from "../animation/deriveScene";
import { styleFor, svgPoints } from "../animation/ghostStyles";
import { GHOST_ROW, SCENE_H, SCENE_W } from "../animation/warehouseScene";

export interface GhostLayerProps {
  ghosts: readonly SceneGhost[];
  reducedMotion: boolean;
  /** Ghost window in ticks (scene.windows.ghost); defaults to GHOST_TICKS. */
  ghostTicks?: number;
}

export const GHOST_SLOTS = 5;
/** Column spacing as a fraction of the scene width (wide enough for a full "Category N" label). */
const SLOT_SPACING = 0.09;

const GHOST_PATH = "M12 2C7 2 4 5.5 4 10v11l2.7-2 2.6 2 2.7-2 2.7 2 2.6-2 2.7 2V10c0-4.5-3-8-8-8z";

/** Newest GHOST_SLOTS ghosts with a stable column each (preferred column by Package ID, then the next free one). */
export function assignGhostSlots(ghosts: readonly SceneGhost[]): Array<{ slot: number; ghost: SceneGhost }> {
  const recent = ghosts.slice(-GHOST_SLOTS); // the scene orders ghosts by start time, then Package ID
  const taken = new Map<number, SceneGhost>();
  for (const g of recent) {
    let s = g.packageId - GHOST_SLOTS * Math.floor(g.packageId / GHOST_SLOTS);
    while (taken.has(s)) s = s + 1 === GHOST_SLOTS ? 0 : s + 1;
    taken.set(s, g);
  }
  return [...taken.entries()].map(([slot, ghost]) => ({ slot, ghost }));
}

export function GhostLayer({ ghosts, reducedMotion, ghostTicks = GHOST_TICKS }: GhostLayerProps) {
  // The ghost row sits above the Inspection gate, in scene pixels like the canvas.
  const gx = GHOST_ROW[0] / SCENE_W;
  const gy = (GHOST_ROW[1] / SCENE_H) * 100;
  // Keep the whole row inside the scene.
  const half = ((GHOST_SLOTS - 1) / 2) * SLOT_SPACING;
  const center = Math.min(Math.max(gx, half + 0.04), 1 - half - 0.04);
  return (
    <div data-testid="ghost-layer" className="ghost-layer">
      {assignGhostSlots(ghosts).map(({ slot, ghost: g }) => {
        const style = styleFor(g.category);
        const progress = Math.min(1, g.ageTicks / Math.max(1, ghostTicks));
        const left = (center + (slot - (GHOST_SLOTS - 1) / 2) * SLOT_SPACING) * 100;
        const top = gy - (reducedMotion ? 0 : progress * 5);
        return (
          <div
            key={`${g.packageId}-${g.startTicks}`}
            data-testid="ghost"
            data-category={g.category ?? ""}
            data-shape={style.shape}
            data-slot={slot}
            className="ghost"
            style={{
              left: `${left}%`,
              top: `${top}%`,
              opacity: reducedMotion ? 1 : 1 - progress * 0.7,
              transition: reducedMotion ? "none" : "top 120ms linear, opacity 120ms linear",
            }}
          >
            <svg width={30} height={30} viewBox="0 0 24 24" aria-hidden="true" className="ghost-body">
              <path d={GHOST_PATH} fill="rgba(214, 200, 255, 0.55)" stroke="#c9b5ff" strokeWidth={0.8} />
              <circle cx={9.5} cy={10} r={1.2} fill="#1b1530" />
              <circle cx={14.5} cy={10} r={1.2} fill="#1b1530" />
              <polygon points={svgPoints(style.shape, 12, 16, 3.6)} fill={style.color} stroke="#fff" strokeWidth={0.8} />
            </svg>
            <div className="ghost-label">{style.label}</div>
          </div>
        );
      })}
    </div>
  );
}

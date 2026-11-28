// Error_Category presentation: one color, one shape and one text label per category 1..8.
// Status is never conveyed by color alone (Requirement 18.4): shape and label always accompany color.

export type GhostShape =
  | "circle"
  | "square"
  | "triangle"
  | "diamond"
  | "pentagon"
  | "hexagon"
  | "star"
  | "cross";

export interface CategoryStyle {
  readonly category: number;
  readonly color: string;
  readonly shape: GhostShape;
  readonly label: string;
}

export const CATEGORY_STYLES: readonly CategoryStyle[] = [
  { category: 1, color: "#E69F00", shape: "circle", label: "Category 1" },
  { category: 2, color: "#56B4E9", shape: "square", label: "Category 2" },
  { category: 3, color: "#009E73", shape: "triangle", label: "Category 3" },
  { category: 4, color: "#F0E442", shape: "diamond", label: "Category 4" },
  { category: 5, color: "#0072B2", shape: "pentagon", label: "Category 5" },
  { category: 6, color: "#D55E00", shape: "hexagon", label: "Category 6" },
  { category: 7, color: "#CC79A7", shape: "star", label: "Category 7" },
  { category: 8, color: "#BBBBBB", shape: "cross", label: "Category 8" },
];

export const UNKNOWN_STYLE: CategoryStyle = {
  category: 0,
  color: "#FFFFFF",
  shape: "circle",
  label: "Unknown category",
};

export function styleFor(category: number | null): CategoryStyle {
  if (category === null) return UNKNOWN_STYLE;
  return CATEGORY_STYLES[category - 1] ?? UNKNOWN_STYLE;
}

export type Point = readonly [number, number];

function regular(n: number, start: number): Point[] {
  const pts: Point[] = [];
  for (let k = 0; k < n; k++) {
    const a = start + (2 * Math.PI * k) / n;
    pts.push([Math.cos(a), Math.sin(a)]);
  }
  return pts;
}

function star(): Point[] {
  const pts: Point[] = [];
  for (let k = 0; k < 10; k++) {
    const a = -Math.PI / 2 + (Math.PI * k) / 5;
    const r = k % 2 === 0 ? 1 : 0.45;
    pts.push([r * Math.cos(a), r * Math.sin(a)]);
  }
  return pts;
}

const A = 0.33;
const CROSS: Point[] = [
  [-A, -1], [A, -1], [A, -A], [1, -A], [1, A], [A, A],
  [A, 1], [-A, 1], [-A, A], [-1, A], [-1, -A], [-A, -A],
];

/** Unit polygons (radius 1, centered on the origin) for every shape. */
export const SHAPE_POLYGONS: Record<GhostShape, readonly Point[]> = {
  circle: regular(24, 0),
  square: regular(4, Math.PI / 4),
  triangle: regular(3, -Math.PI / 2),
  diamond: regular(4, 0),
  pentagon: regular(5, -Math.PI / 2),
  hexagon: regular(6, 0),
  star: star(),
  cross: CROSS,
};

/** SVG `points` attribute for a shape in a box of half-size `r` centered at (cx, cy). */
export function svgPoints(shape: GhostShape, cx: number, cy: number, r: number): string {
  return SHAPE_POLYGONS[shape].map(([x, y]) => `${(cx + x * r).toFixed(2)},${(cy + y * r).toFixed(2)}`).join(" ");
}

import type { NetworkBounds, NetworkEdge, NetworkNode } from "@/lib/types";

export interface ViewportTransform {
  scale: number;
  offsetX: number;
  offsetY: number;
  minX: number;
  maxY: number;
}

export function computeViewportTransform(
  bounds: NetworkBounds,
  width: number,
  height: number,
  paddingPx = 28
): ViewportTransform {
  if (width <= 0 || height <= 0) {
    throw new Error(`Canvas dimensions must be positive, got ${width}x${height}`);
  }
  const spanX = Math.max(bounds.max_x - bounds.min_x, 1e-6);
  const spanY = Math.max(bounds.max_y - bounds.min_y, 1e-6);
  const usableW = Math.max(width - paddingPx * 2, 1);
  const usableH = Math.max(height - paddingPx * 2, 1);

  const scale = Math.min(usableW / spanX, usableH / spanY);
  const drawnW = spanX * scale;
  const drawnH = spanY * scale;

  return {
    scale,
    offsetX: (width - drawnW) / 2,
    offsetY: (height - drawnH) / 2,
    minX: bounds.min_x,
    maxY: bounds.max_y,
  };
}

/** Convert EPANET world coordinates (Y up) to Canvas screen pixels (Y down). */
export function worldToScreen(
  x: number,
  y: number,
  vp: ViewportTransform
): [number, number] {
  const sx = vp.offsetX + (x - vp.minX) * vp.scale;
  const sy = vp.offsetY + (vp.maxY - y) * vp.scale;
  return [sx, sy];
}

/** Exact Euclidean distance from point (px, py) to line segment (x1, y1)-(x2, y2). */
export function pointToSegmentDistance(
  px: number,
  py: number,
  x1: number,
  y1: number,
  x2: number,
  y2: number
): number {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const lenSq = dx * dx + dy * dy;
  if (lenSq <= 1e-12) {
    return Math.hypot(px - x1, py - y1);
  }
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lenSq));
  const projX = x1 + t * dx;
  const projY = y1 + t * dy;
  return Math.hypot(px - projX, py - projY);
}

/** Return the closest pipe within maxDistancePx of a Canvas click/hover point, or null. */
export function findNearestEdge(
  px: number,
  py: number,
  edges: NetworkEdge[],
  nodeCoordsById: Map<string, [number, number]>,
  maxDistancePx = 10
): NetworkEdge | null {
  let bestEdge: NetworkEdge | null = null;
  let bestDist = maxDistancePx;

  for (const edge of edges) {
    const a = nodeCoordsById.get(edge.u);
    const b = nodeCoordsById.get(edge.v);
    if (!a || !b) continue;
    const d = pointToSegmentDistance(px, py, a[0], a[1], b[0], b[1]);
    if (d <= bestDist) {
      bestDist = d;
      bestEdge = edge;
    }
  }
  return bestEdge;
}

export function buildScreenCoordMap(
  nodes: NetworkNode[],
  vp: ViewportTransform
): Map<string, [number, number]> {
  const map = new Map<string, [number, number]>();
  for (const node of nodes) {
    map.set(node.id, worldToScreen(node.x, node.y, vp));
  }
  return map;
}

export function clamp01(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(1, value));
}

/** Map normalized intensity [0, 1] from cool slate/amber to alert crimson. */
export function residualColor(normalized: number): string {
  const t = clamp01(normalized);
  if (t < 0.08) return "hsl(215, 18%, 55%)";
  const hue = Math.round(45 - 45 * t);
  const sat = Math.round(75 + 15 * t);
  const light = Math.round(54 - 6 * t);
  return `hsl(${hue}, ${sat}%, ${light}%)`;
}

/** Map water pressure (m) across typical L-Town range [15 m .. 70 m] from warm amber (low) to deep cyan/blue (high). */
export function pressureColor(pressureM: number, minM = 15, maxM = 70): string {
  if (!Number.isFinite(pressureM)) return "hsl(215, 16%, 50%)";
  const t = clamp01((pressureM - minM) / Math.max(maxM - minM, 1e-6));
  const hue = Math.round(35 + 175 * t);
  return `hsl(${hue}, 72%, 50%)`;
}

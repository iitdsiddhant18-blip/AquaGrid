import { describe, expect, it } from "vitest";
import { normalizeBaseUrl } from "@/lib/config";
import {
  buildScreenCoordMap,
  computeViewportTransform,
  findNearestEdge,
  pointToSegmentDistance,
  pressureColor,
  residualColor,
  worldToScreen,
} from "@/lib/mapMath";
import type { NetworkEdge, NetworkNode } from "@/lib/types";

describe("mapMath & frontend config", () => {
  it("projects world bounds into canvas with preserved aspect ratio and flipped Y-axis", () => {
    const vp = computeViewportTransform(
      { min_x: 0, max_x: 200, min_y: 0, max_y: 100 },
      500,
      300,
      20
    );
    const [blX, blY] = worldToScreen(0, 0, vp);
    const [trX, trY] = worldToScreen(200, 100, vp);

    // North (higher world Y) must render higher on screen (smaller canvas Y)
    expect(trY).toBeLessThan(blY);
    expect(blX).toBeLessThan(trX);
    expect(blX).toBeGreaterThanOrEqual(20);
    expect(trY).toBeGreaterThanOrEqual(20);
  });

  it("rejects non-positive canvas dimensions cleanly", () => {
    expect(() =>
      computeViewportTransform({ min_x: 0, max_x: 10, min_y: 0, max_y: 10 }, 0, 300)
    ).toThrow(/positive/i);
  });

  it("computes exact perpendicular and endpoint-clamped point-to-segment distance", () => {
    expect(pointToSegmentDistance(5, 3, 0, 0, 10, 0)).toBeCloseTo(3, 6);
    expect(pointToSegmentDistance(14, 3, 0, 0, 10, 0)).toBeCloseTo(5, 6);
    expect(pointToSegmentDistance(2, 2, 2, 2, 2, 2)).toBeCloseTo(0, 6);
  });

  it("selects nearest pipe within tolerance and returns null when clicking outside tolerance", () => {
    const nodes: NetworkNode[] = [
      { id: "n1", x: 0, y: 0, node_type: "junction", elevation_m: 0, is_sensor: true, is_depot: true },
      { id: "n2", x: 100, y: 0, node_type: "junction", elevation_m: 0, is_sensor: false, is_depot: false },
      { id: "n3", x: 100, y: 100, node_type: "junction", elevation_m: 0, is_sensor: false, is_depot: false },
    ];
    const edges: NetworkEdge[] = [
      { link_id: "p1", u: "n1", v: "n2", length_m: 100, link_type: "pipe" },
      { link_id: "p2", u: "n2", v: "n3", length_m: 100, link_type: "pipe" },
    ];
    const vp = computeViewportTransform({ min_x: 0, max_x: 100, min_y: 0, max_y: 100 }, 240, 240, 20);
    const coords = buildScreenCoordMap(nodes, vp);

    const p1Start = coords.get("n1")!;
    const p1End = coords.get("n2")!;
    const midX = (p1Start[0] + p1End[0]) / 2;
    const midY = (p1Start[1] + p1End[1]) / 2;

    const hit = findNearestEdge(midX, midY + 4, edges, coords, 8);
    expect(hit?.link_id).toBe("p1");

    // Deliberately click far from both pipes -> MUST return null
    const miss = findNearestEdge(midX, midY - 60, edges, coords, 8);
    expect(miss).toBeNull();
  });

  it("produces valid HSL strings for residualColor and pressureColor even on extreme/NaN inputs", () => {
    expect(residualColor(0)).toMatch(/^hsl\(/);
    expect(residualColor(5)).toMatch(/^hsl\(/);
    expect(residualColor(Number.NaN)).toMatch(/^hsl\(/);
    expect(pressureColor(45)).toMatch(/^hsl\(/);
    expect(pressureColor(-100)).toMatch(/^hsl\(/);
    expect(pressureColor(Number.POSITIVE_INFINITY)).toMatch(/^hsl\(/);
  });

  it("normalizes backend URLs and rejects empty env configuration (zero hardcoding guard)", () => {
    expect(normalizeBaseUrl("http://localhost:8003///", "NEXT_PUBLIC_ALERTING_API_URL")).toBe(
      "http://localhost:8003"
    );
    expect(() => normalizeBaseUrl("   ", "NEXT_PUBLIC_ALERTING_API_URL")).toThrow(
      /NEXT_PUBLIC_ALERTING_API_URL/
    );
  });
});

import { describe, expect, it } from "vitest";
import { normalizeBaseUrl } from "@/lib/config";
import {
  applyCameraTransform,
  buildScreenCoordMap,
  clampCameraPan,
  computeViewportTransform,
  DEFAULT_CAMERA,
  findNearestEdge,
  invertCameraTransform,
  pointToSegmentDistance,
  pressureColor,
  residualColor,
  worldToScreen,
  zoomCameraAtPoint,
} from "@/lib/mapMath";
import type { NetworkEdge, NetworkNode } from "@/lib/types";

describe("mapMath, smooth zoom/pan camera & frontend config", () => {
  it("projects world bounds into canvas with preserved aspect ratio and flipped Y-axis", () => {
    const vp = computeViewportTransform(
      { min_x: 0, max_x: 200, min_y: 0, max_y: 100 },
      500,
      300,
      20
    );
    const [blX, blY] = worldToScreen(0, 0, vp);
    const [trX, trY] = worldToScreen(200, 100, vp);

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

  it("keeps the exact map point under the mouse cursor pinned during smooth wheel zoom", () => {
    const cursorX = 320;
    const cursorY = 190;
    const zoomed = zoomCameraAtPoint(DEFAULT_CAMERA, cursorX, cursorY, 2.0, 900, 580, 1, 8);
    expect(zoomed.zoom).toBeCloseTo(2.0, 6);

    // Base point that was under cursor at zoom=1 is (320, 190); after zoom=2 it must stay at (320, 190)
    const [afterX, afterY] = applyCameraTransform(cursorX, cursorY, zoomed);
    expect(afterX).toBeCloseTo(cursorX, 4);
    expect(afterY).toBeCloseTo(cursorY, 4);
  });

  it("clamps zoom within [minZoom, maxZoom] and snaps pan back to origin at 100%", () => {
    const maxZoomed = zoomCameraAtPoint(DEFAULT_CAMERA, 450, 290, 50, 900, 580, 1, 8);
    expect(maxZoomed.zoom).toBe(8);

    const resetOut = zoomCameraAtPoint(maxZoomed, 450, 290, 0.01, 900, 580, 1, 8);
    expect(resetOut).toEqual({ zoom: 1, panX: 0, panY: 0 });
  });

  it("inverts camera transforms accurately and clamps extreme drag pan offsets", () => {
    const cam = { zoom: 3.0, panX: -240, panY: -120 };
    const [sx, sy] = applyCameraTransform(200, 150, cam);
    const [bx, by] = invertCameraTransform(sx, sy, cam);
    expect(bx).toBeCloseTo(200, 6);
    expect(by).toBeCloseTo(150, 6);

    const bounded = clampCameraPan({ zoom: 3.0, panX: 99999, panY: -99999 }, 900, 580);
    expect(bounded.panX).toBeLessThan(99999);
    expect(bounded.panY).toBeGreaterThan(-99999);
  });

  it("rejects non-positive or non-finite zoom factors cleanly", () => {
    expect(() => zoomCameraAtPoint(DEFAULT_CAMERA, 100, 100, 0, 900, 580)).toThrow(/positive/i);
    expect(() => zoomCameraAtPoint(DEFAULT_CAMERA, 100, 100, Number.NaN, 900, 580)).toThrow(
      /positive/i
    );
  });
});

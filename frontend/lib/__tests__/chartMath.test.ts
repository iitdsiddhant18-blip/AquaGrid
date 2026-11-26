import { describe, expect, it } from "vitest";
import {
  appendRollingHistory,
  buildPolylinePoints,
  computeDomain,
  formatShortTimestamp,
  scaleX,
  scaleY,
  type ChartPadding,
} from "@/lib/chartMath";

const PAD: ChartPadding = { top: 10, right: 10, bottom: 20, left: 40 };

describe("chartMath", () => {
  it("caps rolling history to maxLength while preserving chronological order", () => {
    let buf: number[] = [];
    for (let i = 1; i <= 5; i++) {
      buf = appendRollingHistory(buf, i, 3);
    }
    expect(buf).toEqual([3, 4, 5]);
    expect(() => appendRollingHistory([], 1, 0)).toThrow(/maxLength/);
  });

  it("computes safe domain with padding for normal, flat, and empty series", () => {
    const normal = computeDomain([2, 10], [0, 8], 0);
    expect(normal.min).toBeGreaterThanOrEqual(0);
    expect(normal.max).toBeGreaterThan(10);

    const flat = computeDomain([45, 45, 45]);
    expect(flat.max).toBeGreaterThan(45);
    expect(flat.min).toBeLessThan(45);

    const empty = computeDomain([], [], 0);
    expect(empty).toEqual({ min: 0, max: 1 });
  });

  it("maps higher values to smaller SVG Y pixels and clamps out-of-domain values", () => {
    const domain = { min: 0, max: 10 };
    const yHigh = scaleY(10, domain, 200, PAD);
    const yLow = scaleY(0, domain, 200, PAD);
    const yOver = scaleY(99, domain, 200, PAD);

    expect(yHigh).toBeCloseTo(PAD.top, 6);
    expect(yLow).toBeCloseTo(200 - PAD.bottom, 6);
    expect(yOver).toBeCloseTo(yHigh, 6);
  });

  it("rejects inverted or degenerate domain in scaleY", () => {
    expect(() => scaleY(5, { min: 10, max: 10 }, 200, PAD)).toThrow(/must exceed/);
    expect(() => scaleY(5, { min: 12, max: 4 }, 200, PAD)).toThrow(/must exceed/);
  });

  it("centers single-point X coordinate and builds finite SVG polyline points", () => {
    const midX = scaleX(0, 1, 200, PAD);
    expect(midX).toBeCloseTo(40 + (200 - 50) / 2, 6);

    const pts = buildPolylinePoints([0, Number.NaN, 10], { min: 0, max: 10 }, 200, 100, PAD);
    expect(pts.split(" ")).toHaveLength(2);
    expect(buildPolylinePoints([], { min: 0, max: 10 }, 200, 100, PAD)).toBe("");
  });

  it("formats ISO UTC timestamps into compact chart labels", () => {
    expect(formatShortTimestamp("2019-01-16T01:20:00+00:00")).toBe("01-16 01:20");
    expect(formatShortTimestamp("")).toBe("");
  });
});

import { describe, expect, it } from "vitest";
import {
  BUILD_PHASES,
  computeActivePhaseIndex,
  computeSectionScrollProgress,
} from "@/lib/phasesData";

describe("phasesData & scroll-driven 5-phase timeline math", () => {
  it("contains exactly 5 phases with unique non-repeating titles and steps 01..05", () => {
    expect(BUILD_PHASES).toHaveLength(5);
    const steps = BUILD_PHASES.map((p) => p.step);
    expect(steps).toEqual(["01", "02", "03", "04", "05"]);

    const uniqueTitles = new Set(BUILD_PHASES.map((p) => p.title.toLowerCase()));
    const uniqueSubtitles = new Set(BUILD_PHASES.map((p) => p.subtitle.toLowerCase()));
    expect(uniqueTitles.size).toBe(5);
    expect(uniqueSubtitles.size).toBe(5);
  });

  it("clamps section scroll progress cleanly to [0, 1] across boundaries", () => {
    expect(computeSectionScrollProgress(200, 3000, 900)).toBe(0);
    expect(computeSectionScrollProgress(0, 3000, 900)).toBe(0);
    expect(computeSectionScrollProgress(-1050, 3000, 900)).toBeCloseTo(0.5, 6);
    expect(computeSectionScrollProgress(-2100, 3000, 900)).toBe(1);
    expect(computeSectionScrollProgress(-5000, 3000, 900)).toBe(1);
  });

  it("handles non-scrollable short sections cleanly without division by zero", () => {
    expect(computeSectionScrollProgress(100, 600, 900)).toBe(0);
    expect(computeSectionScrollProgress(-10, 600, 900)).toBe(1);
  });

  it("maps scroll progress monotonically across all 5 phases and rejects invalid phase counts", () => {
    expect(computeActivePhaseIndex(0.0, 5)).toBe(0);
    expect(computeActivePhaseIndex(0.25, 5)).toBe(1);
    expect(computeActivePhaseIndex(0.5, 5)).toBe(2);
    expect(computeActivePhaseIndex(0.75, 5)).toBe(3);
    expect(computeActivePhaseIndex(0.99, 5)).toBe(4);
    expect(computeActivePhaseIndex(1.0, 5)).toBe(4);
    expect(() => computeActivePhaseIndex(0.5, 0)).toThrow(/totalPhases/);
  });

  it("contains zero hardcoded localhost URLs or emojis in terminal build lines", () => {
    const emojiRe = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u;
    for (const phase of BUILD_PHASES) {
      const joined = [
        phase.title,
        phase.subtitle,
        phase.command,
        ...phase.terminalLines.map((l) => l.text),
      ].join(" ");
      expect(emojiRe.test(joined)).toBe(false);
      expect(joined).not.toContain("http://localhost:800");
      expect(joined).not.toContain("ws://localhost:800");
    }
  });
});

"use client";

import { useEffect, useRef, useState } from "react";
import { CheckCircle2, Terminal } from "lucide-react";
import {
  BUILD_PHASES,
  computeActivePhaseIndex,
  computeSectionScrollProgress,
} from "@/lib/phasesData";

export default function PhaseScrollTerminal() {
  const sectionRef = useRef<HTMLElement | null>(null);
  const [progress, setProgress] = useState<number>(0);
  const [activeIndex, setActiveIndex] = useState<number>(0);

  useEffect(() => {
    let rafId = 0;

    const updateFromScroll = () => {
      const el = sectionRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const p = computeSectionScrollProgress(rect.top, rect.height, window.innerHeight);
      setProgress(p);
      setActiveIndex(computeActivePhaseIndex(p, BUILD_PHASES.length));
    };

    const onScroll = () => {
      window.cancelAnimationFrame(rafId);
      rafId = window.requestAnimationFrame(updateFromScroll);
    };

    updateFromScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll, { passive: true });
    return () => {
      window.cancelAnimationFrame(rafId);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, []);

  const jumpToPhase = (index: number) => {
    const el = sectionRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const docTop = window.scrollY + rect.top;
    const scrollable = Math.max(el.offsetHeight - window.innerHeight, 0);
    if (scrollable <= 1) {
      setActiveIndex(index);
      setProgress((index + 0.5) / BUILD_PHASES.length);
      return;
    }
    const targetFrac = (index + 0.15) / BUILD_PHASES.length;
    window.scrollTo({
      top: docTop + scrollable * targetFrac,
      behavior: "smooth",
    });
  };

  const activePhase = BUILD_PHASES[activeIndex];

  return (
    <section
      id="build-pipeline"
      ref={sectionRef}
      className="relative border-b border-white/[0.07] bg-[#070A0F] lg:min-h-[340vh]"
    >
      <div className="mx-auto max-w-[1380px] px-5 py-16 sm:px-8 lg:sticky lg:top-20 lg:py-14">
        {/* Section Header */}
        <div className="mb-10 flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="font-mono text-xs uppercase tracking-[0.18em] text-[#38BDF8]">
              Engineering Progression
            </p>
            <h2 className="mt-2 text-2xl font-bold tracking-tight text-[#F8FAFC] sm:text-3xl">
              Five-Phase Build Architecture
            </h2>
          </div>
          <div className="font-mono text-xs tabular-nums text-[#7D899D]">
            Phase <span className="font-bold text-[#F8FAFC]">{activePhase.step}</span> / 05 ·{" "}
            {Math.round(progress * 100)}% scrolled
          </div>
        </div>

        {/* Split Layout: Side Progress Rail + Terminal Viewport */}
        <div className="grid grid-cols-1 items-start gap-8 lg:grid-cols-[380px_minmax(0,1fr)] lg:gap-10">
          {/* Left Side Line + 5 Phase Milestones */}
          <div className="relative pl-8">
            {/* Vertical background rail */}
            <div
              aria-hidden="true"
              className="absolute bottom-3 left-3 top-3 w-[2px] rounded-full bg-white/[0.10]"
            />
            {/* Continuous scroll-filled side progress line */}
            <div
              aria-hidden="true"
              className="absolute left-3 top-3 w-[2px] rounded-full bg-gradient-to-b from-[#38BDF8] via-[#A78BFA] to-[#34D399] transition-[height] duration-100 ease-out"
              style={{ height: `calc((100% - 24px) * ${progress})` }}
            />

            <div className="space-y-3">
              {BUILD_PHASES.map((phase, idx) => {
                const isActive = idx === activeIndex;
                const isCompleted = idx < activeIndex;

                return (
                  <button
                    key={phase.id}
                    type="button"
                    onClick={() => jumpToPhase(idx)}
                    className={`group relative block w-full rounded-2xl border px-4 py-3.5 text-left transition ${
                      isActive
                        ? "border-white/20 bg-[#101624] shadow-[0_8px_28px_rgba(0,0,0,0.35)]"
                        : "border-white/[0.06] bg-[#0B0F18]/60 hover:border-white/15"
                    }`}
                  >
                    {/* Milestone node dot sitting directly on the vertical side line */}
                    <span
                      aria-hidden="true"
                      className="absolute -left-[25px] top-1/2 flex h-3.5 w-3.5 -translate-y-1/2 items-center justify-center rounded-full border-2 transition"
                      style={{
                        borderColor: isActive || isCompleted ? phase.accentHex : "#334155",
                        backgroundColor: isActive
                          ? phase.accentHex
                          : isCompleted
                          ? "#070A0F"
                          : "#070A0F",
                        boxShadow: isActive ? `0 0 12px ${phase.accentHex}` : "none",
                      }}
                    />

                    <div className="flex items-center justify-between gap-2">
                      <span
                        className="font-mono text-[11px] font-bold"
                        style={{ color: isActive ? phase.accentHex : "#64748B" }}
                      >
                        PHASE {phase.step}
                      </span>
                      <span className="font-mono text-[10px] text-[#7D899D]">
                        {phase.statusTag}
                      </span>
                    </div>
                    <div
                      className={`mt-1 text-sm font-semibold ${
                        isActive ? "text-[#F8FAFC]" : "text-[#94A3B8] group-hover:text-[#E2E8F0]"
                      }`}
                    >
                      {phase.title}
                    </div>
                    <p className="mt-0.5 text-xs text-[#64748B]">{phase.subtitle}</p>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Right Terminal Theme Viewport */}
          <div className="overflow-hidden rounded-[22px] border border-white/[0.12] bg-[#0A0E14] shadow-[0_24px_70px_rgba(0,0,0,0.6)]">
            {/* Terminal Window Chrome */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.08] bg-[#101622] px-4 py-3">
              <div className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-full bg-[#EF4444]/80" />
                <span className="h-2.5 w-2.5 rounded-full bg-[#F59E0B]/80" />
                <span className="h-2.5 w-2.5 rounded-full bg-[#10B981]/80" />
                <span className="ml-2 inline-flex items-center gap-1.5 font-mono text-xs text-[#CBD5E1]">
                  <Terminal className="h-3.5 w-3.5" style={{ color: activePhase.accentHex }} />
                  {activePhase.shellPath}
                </span>
              </div>

              <span
                className="rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-semibold"
                style={{
                  borderColor: `${activePhase.accentHex}55`,
                  color: activePhase.accentHex,
                  backgroundColor: `${activePhase.accentHex}18`,
                }}
              >
                STEP {activePhase.step} · {activePhase.statusTag}
              </span>
            </div>

            {/* Terminal Body */}
            <div className="space-y-5 p-5 font-mono text-xs leading-relaxed sm:p-7 sm:text-[13px]">
              {/* Executed Command */}
              <div className="rounded-xl border border-white/[0.06] bg-[#070A0F] px-4 py-3">
                <span className="text-[#34D399]">aquagrid@ltown</span>
                <span className="text-[#64748B]">:</span>
                <span className="text-[#38BDF8]">{activePhase.shellPath}</span>
                <span className="text-[#64748B]">$ </span>
                <span className="text-[#F8FAFC]">{activePhase.command}</span>
              </div>

              {/* Verified Output Stream */}
              <div className="space-y-2.5">
                {activePhase.terminalLines.map((line, i) => {
                  const colorClass =
                    line.kind === "ok"
                      ? "text-[#34D399]"
                      : line.kind === "alert"
                      ? "text-[#FB7185]"
                      : line.kind === "metric"
                      ? "text-[#7DD3FC]"
                      : "text-[#CBD5E1]";
                  return (
                    <div key={`${activePhase.id}-${i}`} className="flex items-start gap-2.5">
                      <span className="select-none text-[#475569]">
                        {String(i + 1).padStart(2, "0")}
                      </span>
                      <span className={colorClass}>{line.text}</span>
                    </div>
                  );
                })}
              </div>

              {/* Verified Phase Deliverables */}
              <div className="border-t border-white/[0.08] pt-4">
                <div className="mb-2.5 text-[10px] uppercase tracking-[0.16em] text-[#64748B]">
                  Delivered Modules
                </div>
                <div className="flex flex-wrap gap-2">
                  {activePhase.artifacts.map((art) => (
                    <span
                      key={art}
                      className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.10] bg-white/[0.04] px-3 py-1 text-[11px] text-[#E2E8F0]"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" style={{ color: activePhase.accentHex }} />
                      {art}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

"use client";

import { useEffect, useRef, useState } from "react";
import { CheckCircle2, Terminal } from "lucide-react";
import {
  BUILD_PHASES,
  computeActivePhaseIndex,
  computeSectionScrollProgress,
} from "@/lib/phasesData";

interface RailMetrics {
  topPx: number;
  heightPx: number;
}

export default function PhaseScrollTerminal() {
  const sectionRef = useRef<HTMLElement | null>(null);
  const railWrapperRef = useRef<HTMLDivElement | null>(null);
  const dotRefs = useRef<(HTMLSpanElement | null)[]>([]);
  const progressLineRef = useRef<HTMLDivElement | null>(null);
  const progressTipRef = useRef<HTMLDivElement | null>(null);
  const pctTextRef = useRef<HTMLSpanElement | null>(null);
  const railHeightRef = useRef<number>(420);
  const lastIndexRef = useRef<number>(0);

  const [railMetrics, setRailMetrics] = useState<RailMetrics>({
    topPx: 44,
    heightPx: 420,
  });
  const [activeIndex, setActiveIndex] = useState<number>(0);

  // Measure exact Dot 01 center -> Dot 05 center so the side line never breaks or overshoots
  useEffect(() => {
    const wrapper = railWrapperRef.current;
    if (!wrapper) return;

    const measure = () => {
      const firstDot = dotRefs.current[0];
      const lastDot = dotRefs.current[BUILD_PHASES.length - 1];
      if (!firstDot || !lastDot) return;
      const wrapRect = wrapper.getBoundingClientRect();
      const firstRect = firstDot.getBoundingClientRect();
      const lastRect = lastDot.getBoundingClientRect();

      const startY = firstRect.top + firstRect.height / 2 - wrapRect.top;
      const endY = lastRect.top + lastRect.height / 2 - wrapRect.top;
      if (endY > startY) {
        const nextHeight = Math.round(endY - startY);
        railHeightRef.current = nextHeight;
        setRailMetrics({
          topPx: Math.round(startY),
          heightPx: nextHeight,
        });
      }
    };

    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(wrapper);
    window.addEventListener("resize", measure, { passive: true });
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);

  // Zero-rerender scroll sync: Lenis drives smooth scrollY; we mutate GPU transforms directly
  // and only trigger React state when crossing a phase boundary (max 4 updates across full scroll).
  useEffect(() => {
    let rafPending = false;

    const syncVisuals = () => {
      rafPending = false;
      const el = sectionRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const p = computeSectionScrollProgress(rect.top, rect.height, window.innerHeight);

      if (progressLineRef.current) {
        progressLineRef.current.style.transform = `scaleY(${p.toFixed(4)})`;
      }
      if (progressTipRef.current) {
        const yPx = p * railHeightRef.current;
        progressTipRef.current.style.transform = `translate3d(-50%, ${yPx.toFixed(1)}px, 0)`;
        progressTipRef.current.style.opacity = p > 0.005 ? "1" : "0";
      }
      if (pctTextRef.current) {
        pctTextRef.current.textContent = `${Math.round(p * 100)}%`;
      }

      const idx = computeActivePhaseIndex(p, BUILD_PHASES.length);
      if (idx !== lastIndexRef.current) {
        lastIndexRef.current = idx;
        setActiveIndex(idx);
      }
    };

    const scheduleSync = () => {
      if (rafPending) return;
      rafPending = true;
      window.requestAnimationFrame(syncVisuals);
    };

    syncVisuals();
    window.addEventListener("scroll", scheduleSync, { passive: true });
    window.addEventListener("resize", scheduleSync, { passive: true });
    return () => {
      window.removeEventListener("scroll", scheduleSync);
      window.removeEventListener("resize", scheduleSync);
    };
  }, []);

  const jumpToPhase = (index: number) => {
    const el = sectionRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const docTop = window.scrollY + rect.top;
    const scrollable = Math.max(el.offsetHeight - window.innerHeight, 0);
    if (scrollable <= 1) {
      lastIndexRef.current = index;
      setActiveIndex(index);
      return;
    }
    const targetFrac =
      index === BUILD_PHASES.length - 1 ? 0.99 : (index + 0.14) / BUILD_PHASES.length;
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
        <div className="mb-10 flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="font-mono text-xs uppercase tracking-[0.18em] text-[#38BDF8]">
              Engineering Stages
            </p>
            <h2 className="mt-2 text-2xl font-bold tracking-tight text-[#F8FAFC] sm:text-3xl">
              Five-Phase Build Architecture
            </h2>
          </div>
          <div className="font-mono text-xs tabular-nums text-[#7D899D]">
            Stage <span className="font-bold text-[#F8FAFC]">{activePhase.step}</span> / 05 ·{" "}
            <span ref={pctTextRef}>0%</span>
          </div>
        </div>

        <div className="grid grid-cols-1 items-stretch gap-8 lg:grid-cols-[390px_minmax(0,1fr)] lg:gap-10">
          {/* Left Side Progress Rail + 5 Milestone Cards */}
          <div ref={railWrapperRef} className="relative pl-8">
            <div
              aria-hidden="true"
              className="absolute left-3 w-[2px] rounded-full bg-white/[0.12]"
              style={{
                top: `${railMetrics.topPx}px`,
                height: `${railMetrics.heightPx}px`,
              }}
            />
            <div
              ref={progressLineRef}
              aria-hidden="true"
              className="absolute left-3 w-[2px] origin-top rounded-full bg-gradient-to-b from-[#38BDF8] via-[#A78BFA] to-[#34D399] will-change-transform"
              style={{
                top: `${railMetrics.topPx}px`,
                height: `${railMetrics.heightPx}px`,
                transform: "scaleY(0)",
              }}
            />
            <div
              ref={progressTipRef}
              aria-hidden="true"
              className="pointer-events-none absolute left-[13px] h-2.5 w-2.5 rounded-full bg-[#F8FAFC] shadow-[0_0_12px_rgba(56,189,248,0.95)] will-change-transform"
              style={{
                top: `${railMetrics.topPx - 5}px`,
                opacity: 0,
              }}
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
                    className={`group relative block w-full rounded-2xl border px-4 py-3.5 text-left transition-colors duration-200 ${
                      isActive
                        ? "border-white/25 bg-[#101624] shadow-[0_8px_28px_rgba(0,0,0,0.35)]"
                        : "border-white/[0.06] bg-[#0B0F18]/65 hover:border-white/15"
                    }`}
                  >
                    <span
                      ref={(el) => {
                        dotRefs.current[idx] = el;
                      }}
                      aria-hidden="true"
                      className="absolute -left-[25px] top-1/2 flex h-3.5 w-3.5 -translate-y-1/2 items-center justify-center rounded-full border-2 transition-colors duration-200"
                      style={{
                        borderColor: isActive || isCompleted ? phase.accentHex : "#334155",
                        backgroundColor: isActive ? phase.accentHex : "#070A0F",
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

          {/* Right Full-Height Terminal Theme Panel */}
          <div className="flex h-full flex-col overflow-hidden rounded-[22px] border border-white/[0.12] bg-[#0A0E14] shadow-[0_24px_70px_rgba(0,0,0,0.6)]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.08] bg-[#101622] px-5 py-3.5">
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

            <div
              key={activePhase.id}
              className="phase-fade-in flex flex-1 flex-col justify-between gap-6 p-6 font-mono text-xs leading-relaxed sm:p-7 sm:text-[13px]"
            >
              <div className="space-y-5">
                <div className="rounded-xl border border-white/[0.06] bg-[#070A0F] px-4 py-3.5">
                  <span className="text-[#34D399]">aquagrid@ltown</span>
                  <span className="text-[#64748B]">:</span>
                  <span className="text-[#38BDF8]">{activePhase.shellPath}</span>
                  <span className="text-[#64748B]">$ </span>
                  <span className="text-[#F8FAFC]">{activePhase.command}</span>
                </div>

                <div className="space-y-3">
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
                      <div key={`${activePhase.id}-${i}`} className="flex items-start gap-3">
                        <span className="select-none text-[#475569]">
                          {String(i + 1).padStart(2, "0")}
                        </span>
                        <span className={colorClass}>{line.text}</span>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-4 border-t border-white/[0.08] pt-5">
                <div>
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

                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/[0.06] bg-[#070A0F] px-4 py-2.5 text-[11px] text-[#7D899D]">
                  <span>
                    status=<span className="text-[#34D399]">PASS</span> · exit_code=
                    <span className="text-[#F8FAFC]">0</span>
                  </span>
                  <span className="tabular-nums">
                    stage <span className="text-[#F8FAFC]">{activePhase.step}</span> of 05
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

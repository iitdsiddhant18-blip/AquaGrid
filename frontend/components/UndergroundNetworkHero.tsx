"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { ArrowDown, ArrowUpRight, ShieldCheck } from "lucide-react";

interface PipeNode {
  x: number;
  y: number;
  isSensor?: boolean;
  isDepot?: boolean;
  label?: string;
}

interface PipeSegment {
  a: number;
  b: number;
  isLeak?: boolean;
  isRoute?: boolean;
}

const HERO_NODES: PipeNode[] = [
  { x: 0.08, y: 0.34, isDepot: true, label: "DEPOT n1" },
  { x: 0.24, y: 0.34, isSensor: true, label: "S-01" },
  { x: 0.42, y: 0.36 },
  { x: 0.62, y: 0.34, isSensor: true, label: "S-14" },
  { x: 0.80, y: 0.36 },
  { x: 0.93, y: 0.34, isSensor: true, label: "S-28" },
  { x: 0.14, y: 0.60 },
  { x: 0.32, y: 0.58, isSensor: true, label: "S-07" },
  { x: 0.51, y: 0.60 },
  { x: 0.69, y: 0.58 },
  { x: 0.87, y: 0.62, isSensor: true, label: "S-33" },
  { x: 0.22, y: 0.82 },
  { x: 0.44, y: 0.83, isSensor: true, label: "S-19" },
  { x: 0.65, y: 0.82 },
  { x: 0.82, y: 0.83 },
];

const HERO_PIPES: PipeSegment[] = [
  { a: 0, b: 1, isRoute: true },
  { a: 1, b: 2, isRoute: true },
  { a: 2, b: 3 },
  { a: 3, b: 4 },
  { a: 4, b: 5 },
  { a: 0, b: 6 },
  { a: 1, b: 7 },
  { a: 2, b: 8, isRoute: true },
  { a: 3, b: 9 },
  { a: 4, b: 10 },
  { a: 6, b: 7 },
  { a: 7, b: 8 },
  { a: 8, b: 9, isLeak: true },
  { a: 9, b: 10 },
  { a: 6, b: 11 },
  { a: 7, b: 12 },
  { a: 8, b: 12 },
  { a: 9, b: 13 },
  { a: 10, b: 14 },
  { a: 11, b: 12 },
  { a: 12, b: 13 },
  { a: 13, b: 14 },
];

export default function UndergroundNetworkHero() {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    if (!container || !canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let width = 760;
    let height = 430;
    let rafId = 0;

    const resize = () => {
      const rect = container.getBoundingClientRect();
      width = Math.max(320, Math.floor(rect.width));
      height = Math.max(340, Math.min(470, Math.floor(width * 0.56)));
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
    };

    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(container);

    const draw = (ms: number) => {
      const dpr = window.devicePixelRatio || 1;
      ctx.save();
      ctx.scale(dpr, dpr);

      // 1. Subterranean strata backdrop
      const skyLineY = Math.round(height * 0.16);
      ctx.fillStyle = "#090D15";
      ctx.fillRect(0, 0, width, height);

      const earthGrad = ctx.createLinearGradient(0, skyLineY, 0, height);
      earthGrad.addColorStop(0, "#0C121E");
      earthGrad.addColorStop(0.5, "#0A0F19");
      earthGrad.addColorStop(1, "#070A11");
      ctx.fillStyle = earthGrad;
      ctx.fillRect(0, skyLineY, width, height - skyLineY);

      // Subtle engineering coordinate grid underground
      ctx.strokeStyle = "rgba(148, 163, 184, 0.06)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (let gx = 40; gx < width; gx += 44) {
        ctx.moveTo(gx, skyLineY);
        ctx.lineTo(gx, height);
      }
      for (let gy = skyLineY + 40; gy < height; gy += 44) {
        ctx.moveTo(0, gy);
        ctx.lineTo(width, gy);
      }
      ctx.stroke();

      // Ground surface datum line + street silhouette markers
      ctx.strokeStyle = "rgba(56, 189, 248, 0.35)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(0, skyLineY);
      ctx.lineTo(width, skyLineY);
      ctx.stroke();

      ctx.font = "600 10px ui-monospace, SFMono-Regular, monospace";
      ctx.fillStyle = "rgba(148, 163, 184, 0.72)";
      ctx.fillText("SURFACE GRADE · 0.0 m", 16, skyLineY - 8);
      ctx.fillText("SUBTERRANEAN DISTRIBUTION LAYER · -2.4 m", 16, skyLineY + 18);

      // 2. Buried pipe conduits
      const tSec = reducedMotion ? 2.4 : ms / 1000;
      const toPx = (n: PipeNode): [number, number] => [n.x * width, n.y * height];

      for (let i = 0; i < HERO_PIPES.length; i++) {
        const pipe = HERO_PIPES[i];
        const [x1, y1] = toPx(HERO_NODES[pipe.a]);
        const [x2, y2] = toPx(HERO_NODES[pipe.b]);

        // Outer conduit casing
        ctx.strokeStyle = pipe.isLeak
          ? "rgba(244, 63, 94, 0.25)"
          : pipe.isRoute
          ? "rgba(52, 211, 153, 0.22)"
          : "rgba(56, 189, 248, 0.14)";
        ctx.lineWidth = pipe.isLeak ? 10 : 7;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();

        // Inner pressurized pipe line
        ctx.strokeStyle = pipe.isLeak
          ? "#F43F5E"
          : pipe.isRoute
          ? "#34D399"
          : "rgba(56, 189, 248, 0.55)";
        ctx.lineWidth = pipe.isLeak ? 3 : 2;
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();

        // Animated laminar water-flow packets
        const speed = pipe.isLeak ? 0.42 : 0.26;
        const phase = (tSec * speed + i * 0.17) % 1;
        const fx = x1 + (x2 - x1) * phase;
        const fy = y1 + (y2 - y1) * phase;

        ctx.fillStyle = pipe.isLeak ? "#FDA4AF" : pipe.isRoute ? "#A7F3D0" : "#BAE6FD";
        ctx.beginPath();
        ctx.arc(fx, fy, 2.3, 0, Math.PI * 2);
        ctx.fill();
      }

      // 3. Animated underground leak pressure-drop wave & localization lock on pipe p497
      const leakPipe = HERO_PIPES.find((p) => p.isLeak);
      if (leakPipe) {
        const [ax, ay] = toPx(HERO_NODES[leakPipe.a]);
        const [bx, by] = toPx(HERO_NODES[leakPipe.b]);
        const lx = (ax + bx) / 2;
        const ly = (ay + by) / 2;

        for (let ring = 0; ring < 3; ring++) {
          const prog = (tSec * 0.55 + ring * 0.33) % 1;
          const radius = 8 + prog * 44;
          const alpha = (1 - prog) * 0.65;
          ctx.strokeStyle = `rgba(244, 63, 94, ${alpha.toFixed(2)})`;
          ctx.lineWidth = 1.6;
          ctx.beginPath();
          ctx.arc(lx, ly, radius, 0, Math.PI * 2);
          ctx.stroke();
        }

        ctx.fillStyle = "#F43F5E";
        ctx.beginPath();
        ctx.arc(lx, ly, 5, 0, Math.PI * 2);
        ctx.fill();

        const badgeText = "ANOMALY LOCK · PIPE p497 · z = 12.55";
        ctx.font = "600 10px ui-monospace, SFMono-Regular, monospace";
        const bw = ctx.measureText(badgeText).width + 16;
        const bxPos = Math.min(width - bw - 12, Math.max(12, lx - bw / 2));
        const byPos = ly - 32;
        ctx.fillStyle = "rgba(15, 23, 36, 0.92)";
        ctx.strokeStyle = "rgba(244, 63, 94, 0.7)";
        ctx.lineWidth = 1;
        ctx.fillRect(bxPos, byPos, bw, 20);
        ctx.strokeRect(bxPos, byPos, bw, 20);
        ctx.fillStyle = "#FECDD3";
        ctx.fillText(badgeText, bxPos + 8, byPos + 13);
      }

      // 4. Junctions, sensor rings & repair depot
      for (const node of HERO_NODES) {
        const [nx, ny] = toPx(node);
        if (node.isDepot) {
          ctx.fillStyle = "#34D399";
          ctx.beginPath();
          ctx.arc(nx, ny, 5.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.font = "600 10px ui-monospace, SFMono-Regular, monospace";
          ctx.fillStyle = "#6EE7B7";
          ctx.fillText(node.label ?? "DEPOT", nx - 6, ny - 12);
        } else if (node.isSensor) {
          const pulseR = 6.5 + Math.sin(tSec * 2.5 + nx) * 1.5;
          ctx.strokeStyle = "rgba(56, 189, 248, 0.75)";
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.arc(nx, ny, pulseR, 0, Math.PI * 2);
          ctx.stroke();

          ctx.fillStyle = "#38BDF8";
          ctx.beginPath();
          ctx.arc(nx, ny, 3.2, 0, Math.PI * 2);
          ctx.fill();

          if (node.label) {
            ctx.font = "500 9px ui-monospace, SFMono-Regular, monospace";
            ctx.fillStyle = "rgba(186, 230, 253, 0.85)";
            ctx.fillText(node.label, nx + 9, ny + 3);
          }
        } else {
          ctx.fillStyle = "#475569";
          ctx.beginPath();
          ctx.arc(nx, ny, 2.8, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      ctx.restore();
      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(draw);
      }
    };

    rafId = window.requestAnimationFrame(draw);
    return () => {
      window.cancelAnimationFrame(rafId);
      observer.disconnect();
    };
  }, []);

  return (
    <section
      id="subterranean-grid"
      className="relative overflow-hidden border-b border-white/[0.07] bg-[#070A0F]"
    >
      {/* Subtle atmospheric top glow */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 -top-32 h-80 bg-[radial-gradient(ellipse_at_top,rgba(56,189,248,0.14),transparent_65%)]"
      />

      <div className="mx-auto grid max-w-[1380px] grid-cols-1 items-center gap-10 px-5 pb-16 pt-12 sm:px-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] lg:pb-24 lg:pt-20">
        {/* Left Editorial Headline */}
        <div className="space-y-6">
          <div className="inline-flex items-center gap-2 rounded-full border border-[#38BDF8]/30 bg-[#38BDF8]/10 px-3.5 py-1 font-mono text-[11px] font-medium text-[#BAE6FD]">
            <ShieldCheck className="h-3.5 w-3.5 text-[#38BDF8]"/>
            BattLeDIM L-Town Benchmark · 33 Sparse Sensors
          </div>

          <h1 className="text-4xl font-bold leading-[1.08] tracking-tight text-[#F8FAFC] sm:text-5xl lg:text-[54px]">
            Pinpoint Hidden Leaks Beneath Every Street.
          </h1>

          <p className="max-w-xl text-base leading-relaxed text-[#94A3B8]">
            AquaGrid turns sparse municipal pressure readings into full-network hydraulic
            visibility — isolating buried pipe bursts with weighted graph residuals, dispatching
            crews along shortest paths, and blocking tampered telemetry before it reaches operators.
          </p>

          {/* Verified Headline Metrics Strip */}
          <dl className="grid grid-cols-3 gap-4 border-y border-white/[0.08] py-4 font-mono">
            <div>
              <dt className="text-[11px] text-[#7D899D]">Pipe Graph</dt>
              <dd className="mt-1 text-lg font-bold tabular-nums text-[#F8FAFC]">785 / 909</dd>
            </div>
            <div>
              <dt className="text-[11px] text-[#7D899D]">2019 Recall</dt>
              <dd className="mt-1 text-lg font-bold tabular-nums text-[#34D399]">86.96%</dd>
            </div>
            <div>
              <dt className="text-[11px] text-[#7D899D]">Tamper Defense</dt>
              <dd className="mt-1 text-lg font-bold tabular-nums text-[#38BDF8]">7 / 7 Caught</dd>
            </div>
          </dl>

          <div className="flex flex-wrap items-center gap-3 pt-1">
            <Link className="inline-flex items-center gap-2 rounded-full bg-[#F8FAFC] px-6 py-3 text-xs font-bold text-[#070A0F] transition hover:bg-[#E2E8F0]" href="/console">
              Launch Operations Console
              <ArrowUpRight className="h-4 w-4"/>
            </Link>

            <a
              href="#build-pipeline"
              className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/[0.03] px-5 py-3 text-xs font-semibold text-[#CBD5E1] transition hover:border-white/30 hover:text-[#F8FAFC]"
            >
              Inspect Five-Phase Build
              <ArrowDown className="h-3.5 w-3.5"/>
            </a>
          </div>
        </div>

        {/* Right Live Underground Water Network Canvas */}
        <div
          ref={containerRef}
          className="relative overflow-hidden rounded-[24px] border border-white/[0.10] bg-[#090D15] shadow-[0_24px_60px_rgba(0,0,0,0.55)]"
        >
          <div className="flex items-center justify-between border-b border-white/[0.08] bg-[#0D131F] px-4 py-2.5 font-mono text-[11px] text-[#94A3B8]">
            <span className="font-semibold text-[#E2E8F0]">subterranean-grid.live</span>
            <div className="flex items-center gap-4 text-[10px]">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-[#38BDF8]" />
                Pressurized Flow
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-[#F43F5E]" />
                Burst Residual
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-[#34D399]" />
                Crew Route
              </span>
            </div>
          </div>

          <canvas
            ref={canvasRef}
            role="img"
            aria-label="Animated cross-section of an underground urban water pipe network with flowing water pulses, pressure sensors, burst anomaly ring, and dispatch route"
            className="block w-full"
          />
        </div>
      </div>
    </section>
  );
}

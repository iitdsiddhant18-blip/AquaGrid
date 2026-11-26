"use client";

import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import AquaGridLogo from "@/components/AquaGridLogo";

export default function LandingHeader() {
  return (
    <header className="sticky top-0 z-40 border-b border-white/[0.08] bg-[#070A0F]/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1380px] items-center justify-between gap-4 px-5 py-3.5 sm:px-8">
        <Link className="flex items-center gap-3" href="/">
          <AquaGridLogo className="h-9 w-9 shrink-0"/>
          <div>
            <span className="block text-sm font-bold tracking-tight text-[#F8FAFC]">
              AquaGrid
            </span>
            <span className="block font-mono text-[11px] text-[#7D899D]">
              Subterranean Leak Intelligence
            </span>
          </div>
        </Link>

        <nav
          aria-label="Showcase sections"
          className="hidden items-center gap-7 text-xs font-medium text-[#94A3B8] md:flex"
        >
          <a href="#subterranean-grid" className="transition hover:text-[#F8FAFC]">
            Underground Grid
          </a>
          <a href="#build-pipeline" className="transition hover:text-[#F8FAFC]">
            Five-Phase Build
          </a>
          <a href="#workspace-entry" className="transition hover:text-[#F8FAFC]">
            Operations Console
          </a>
        </nav>

        <Link className="inline-flex items-center gap-1.5 rounded-full border border-[#38BDF8]/40 bg-[#38BDF8]/15 px-4 py-2 text-xs font-semibold text-[#E0F2FE] transition hover:bg-[#38BDF8]/25" href="/console">
          Open Console
          <ArrowUpRight className="h-3.5 w-3.5"/>
        </Link>
      </div>
    </header>
  );
}

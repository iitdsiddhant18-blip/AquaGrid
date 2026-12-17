"use client";

import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import AquaGridLogo from "@/components/AquaGridLogo";

export default function LandingHeader() {
  return (
    <header className="sticky top-0 z-40 border-b border-white/[0.08] bg-[#070A0F]/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1380px] items-center justify-between gap-4 px-5 py-3.5 sm:px-8">
        <Link className="flex items-center gap-2.5" href="/">
          <AquaGridLogo className="h-8 w-8 shrink-0"/>
          <span className="text-sm font-bold tracking-tight text-[#F8FAFC]">
            AquaGrid
          </span>
        </Link>

        <nav
          aria-label="Primary sections"
          className="hidden items-center gap-7 text-xs font-medium text-[#94A3B8] md:flex"
        >
          <a href="#subterranean-grid" className="transition hover:text-[#F8FAFC]">
            Subsurface Mesh
          </a>
          <a href="#build-pipeline" className="transition hover:text-[#F8FAFC]">
            Engineering Stages
          </a>
          <a href="#system-scope" className="transition hover:text-[#F8FAFC]">
            System Scope
          </a>
        </nav>

        <Link className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/[0.05] px-4 py-1.5 text-xs font-semibold text-[#F8FAFC] transition hover:border-[#38BDF8]/50 hover:bg-[#38BDF8]/15" href="/console">
          Workspace
          <ArrowUpRight className="h-3.5 w-3.5"/>
        </Link>
      </div>
    </header>
  );
}

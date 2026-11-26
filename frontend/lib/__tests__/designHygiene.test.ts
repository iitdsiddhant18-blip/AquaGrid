import fs from "fs";
import path from "path";
import { describe, expect, it } from "vitest";

const FRONTEND_ROOT = path.resolve(__dirname, "../..");

function walkDir(dir: string, out: string[] = []): string[] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walkDir(full, out);
    } else if (entry.isFile() && /\.(ts|tsx|css)$/.test(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

function listUiSourceFiles(): string[] {
  return [
    ...walkDir(path.join(FRONTEND_ROOT, "app")),
    ...walkDir(path.join(FRONTEND_ROOT, "components")),
  ];
}

const EMOJI_RE = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u;

describe("Full-frontend showcase & console design hygiene guardrails", () => {
  it("provides a valid custom SVG favicon at app/icon.svg", () => {
    const iconPath = path.join(FRONTEND_ROOT, "app/icon.svg");
    expect(fs.existsSync(iconPath)).toBe(true);
    const svg = fs.readFileSync(iconPath, "utf-8");
    expect(svg).toContain("<svg");
    expect(svg).toContain("viewBox");
  });

  it("wires Lenis smooth scroll globally across both / and /console", () => {
    const pkg = JSON.parse(
      fs.readFileSync(path.join(FRONTEND_ROOT, "package.json"), "utf-8")
    );
    expect(pkg.dependencies.lenis).toBeTruthy();

    const layout = fs.readFileSync(
      path.join(FRONTEND_ROOT, "app/layout.tsx"),
      "utf-8"
    );
    expect(layout).toContain("SmoothScrollProvider");
  });

  it("enforces dark-only showcase on / and Light/Dark theme switch inside /console", () => {
    const homePage = fs.readFileSync(
      path.join(FRONTEND_ROOT, "app/page.tsx"),
      "utf-8"
    );
    const consolePage = fs.readFileSync(
      path.join(FRONTEND_ROOT, "app/console/page.tsx"),
      "utf-8"
    );
    const landing = fs.readFileSync(
      path.join(FRONTEND_ROOT, "components/ShowcaseLanding.tsx"),
      "utf-8"
    );
    const shell = fs.readFileSync(
      path.join(FRONTEND_ROOT, "components/DashboardShell.tsx"),
      "utf-8"
    );
    const topBar = fs.readFileSync(
      path.join(FRONTEND_ROOT, "components/TopBar.tsx"),
      "utf-8"
    );

    expect(homePage).toContain("ShowcaseLanding");
    expect(consolePage).toContain("DashboardShell");
    // Showcase (/) must remain strictly dark-only (no theme toggle)
    expect(landing).toContain("bg-[#070A0F]");
    expect(landing).not.toContain("onToggleTheme");
    // Operational console (/console) must provide Light/Dark theme switch
    expect(shell).toContain("console-dark");
    expect(shell).toContain("handleToggleTheme");
    expect(topBar).toContain("onToggleTheme");
  });

  it("contains zero heartbeat Activity icon references anywhere in app/ or components/", () => {
    const files = listUiSourceFiles();
    expect(files.length).toBeGreaterThanOrEqual(14);
    for (const file of files) {
      const content = fs.readFileSync(file, "utf-8");
      expect(content, `Found heartbeat Activity icon in ${file}`).not.toMatch(
        /\bActivity\b/
      );
    }
  });

  it("contains zero emojis anywhere in app/ or components/", () => {
    for (const file of listUiSourceFiles()) {
      const content = fs.readFileSync(file, "utf-8");
      expect(EMOJI_RE.test(content), `Found emoji in ${file}`).toBe(false);
    }
  });

  it("contains zero tech-stack meta-phrases or hardcoded backend URLs anywhere in app/ or components/", () => {
    const bannedPhrases = [
      "built using",
      "coming in part",
      "postgresql",
      "rabbitmq",
      "alerting api",
      "ingestion service",
      "fastapi",
      "next.js",
      "http://localhost:800",
      "ws://localhost:800",
    ];
    for (const file of listUiSourceFiles()) {
      const lower = fs.readFileSync(file, "utf-8").toLowerCase();
      for (const phrase of bannedPhrases) {
        expect(
          lower.includes(phrase),
          `Found banned phrase '${phrase}' in ${file}`
        ).toBe(false);
      }
    }
  });

  it("eliminates legacy dark-slate classes across all app/ and components/ files", () => {
    const legacyPatterns = ["bg-slate-950", "bg-slate-900", "dark:bg-slate-"];
    for (const file of listUiSourceFiles()) {
      const content = fs.readFileSync(file, "utf-8");
      for (const pat of legacyPatterns) {
        expect(
          content.includes(pat),
          `Found legacy slate class '${pat}' in ${file}`
        ).toBe(false);
      }
    }
  });

  it("protects nested scrollable panels with data-lenis-prevent for smooth Lenis interaction", () => {
    for (const rel of [
      "components/AlertSidebar.tsx",
      "components/ScorecardPanel.tsx",
      "components/SecurityPanel.tsx",
    ]) {
      const content = fs.readFileSync(path.join(FRONTEND_ROOT, rel), "utf-8");
      expect(content, `Missing data-lenis-prevent in ${rel}`).toContain(
        "data-lenis-prevent"
      );
    }
  });
});

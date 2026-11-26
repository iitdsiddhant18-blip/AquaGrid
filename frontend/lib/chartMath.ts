export interface ChartPadding {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

export interface ChartDomain {
  min: number;
  max: number;
}

export function appendRollingHistory<T>(history: T[], item: T, maxLength: number): T[] {
  if (maxLength < 1) {
    throw new Error(`maxLength must be >= 1, got ${maxLength}`);
  }
  const next = [...history, item];
  if (next.length <= maxLength) {
    return next;
  }
  return next.slice(next.length - maxLength);
}

export function computeDomain(
  values: number[],
  extraInclude: number[] = [],
  minFloor?: number
): ChartDomain {
  const finite = [...values, ...extraInclude].filter((v) => Number.isFinite(v));
  if (finite.length === 0) {
    const lo = minFloor ?? 0;
    return { min: lo, max: lo + 1 };
  }

  let lo = Math.min(...finite);
  let hi = Math.max(...finite);

  if (minFloor !== undefined) {
    lo = Math.min(lo, minFloor);
  }

  const span = hi - lo;
  if (span < 1e-6) {
    const pad = Math.max(Math.abs(hi) * 0.1, 0.5);
    lo = minFloor !== undefined ? Math.max(minFloor, lo - pad) : lo - pad;
    hi = hi + pad;
  } else {
    const pad = span * 0.12;
    lo = minFloor !== undefined ? Math.max(minFloor, lo - pad * 0.5) : lo - pad;
    hi = hi + pad;
  }

  return { min: lo, max: hi };
}

export function scaleX(
  index: number,
  totalCount: number,
  width: number,
  padding: ChartPadding
): number {
  const usableW = Math.max(width - padding.left - padding.right, 1);
  if (totalCount <= 1) {
    return padding.left + usableW / 2;
  }
  return padding.left + (index / (totalCount - 1)) * usableW;
}

export function scaleY(
  value: number,
  domain: ChartDomain,
  height: number,
  padding: ChartPadding
): number {
  if (domain.max <= domain.min) {
    throw new Error(`Chart domain max (${domain.max}) must exceed min (${domain.min}).`);
  }
  const usableH = Math.max(height - padding.top - padding.bottom, 1);
  const clamped = Math.max(domain.min, Math.min(domain.max, value));
  const ratio = (clamped - domain.min) / (domain.max - domain.min);
  return padding.top + (1 - ratio) * usableH;
}

export function buildPolylinePoints(
  values: number[],
  domain: ChartDomain,
  width: number,
  height: number,
  padding: ChartPadding
): string {
  if (values.length === 0) return "";
  const pts: string[] = [];
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (!Number.isFinite(v)) continue;
    const x = scaleX(i, values.length, width, padding);
    const y = scaleY(v, domain, height, padding);
    pts.push(`${x.toFixed(1)},${y.toFixed(1)}`);
  }
  return pts.join(" ");
}

export function formatShortTimestamp(iso: string): string {
  if (!iso) return "";
  const cleaned = iso.replace("T", " ").replace("+00:00", "").replace("Z", "");
  return cleaned.length >= 16 ? cleaned.slice(5, 16) : cleaned;
}

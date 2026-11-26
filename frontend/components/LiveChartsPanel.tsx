"use client";

import { useEffect, useMemo, useState } from "react";
import { Gauge, TrendingUp } from "lucide-react";
import {
  buildPolylinePoints,
  computeDomain,
  formatShortTimestamp,
  scaleX,
  scaleY,
  type ChartPadding,
} from "@/lib/chartMath";
import type { LiveFrame } from "@/lib/types";

interface LiveChartsPanelProps {
  history: LiveFrame[];
  darkMode?: boolean;
}

const W = 580;
const H = 200;
const PAD: ChartPadding = { top: 16, right: 16, bottom: 28, left: 46 };

export default function LiveChartsPanel({
  history,
  darkMode = false,
}: LiveChartsPanelProps) {
  const sensorIds = useMemo(() => {
    const last = history[history.length - 1];
    return last ? Object.keys(last.sensor_pressures).sort() : [];
  }, [history]);

  const [selectedSensor, setSelectedSensor] = useState<string>("n1");

  useEffect(() => {
    if (sensorIds.length > 0 && !sensorIds.includes(selectedSensor)) {
      setSelectedSensor(sensorIds[0]);
    }
  }, [sensorIds, selectedSensor]);

  const alpha = history[history.length - 1]?.alpha ?? 8.0;
  const scoreSeries = useMemo(() => history.map((f) => f.max_score), [history]);
  const pressureSeries = useMemo(
    () => history.map((f) => f.sensor_pressures[selectedSensor] ?? Number.NaN),
    [history, selectedSensor]
  );
  const residualSeries = useMemo(
    () => history.map((f) => f.sensor_residuals[selectedSensor] ?? Number.NaN),
    [history, selectedSensor]
  );

  const scoreDomain = useMemo(
    () => computeDomain(scoreSeries, [0, alpha * 1.25], 0),
    [scoreSeries, alpha]
  );
  const pressureDomain = useMemo(
    () => computeDomain(pressureSeries),
    [pressureSeries]
  );

  const scorePoints = useMemo(
    () => buildPolylinePoints(scoreSeries, scoreDomain, W, H, PAD),
    [scoreSeries, scoreDomain]
  );
  const pressurePoints = useMemo(
    () => buildPolylinePoints(pressureSeries, pressureDomain, W, H, PAD),
    [pressureSeries, pressureDomain]
  );

  const alphaY = scaleY(alpha, scoreDomain, H, PAD);
  const firstLabel =
    history.length > 0 ? formatShortTimestamp(history[0].reading_timestamp) : "";
  const midLabel =
    history.length > 2
      ? formatShortTimestamp(
          history[Math.floor(history.length / 2)].reading_timestamp
        )
      : "";
  const lastLabel =
    history.length > 0
      ? formatShortTimestamp(history[history.length - 1].reading_timestamp)
      : "";

  const latestPressure = pressureSeries[pressureSeries.length - 1];
  const latestResidual = residualSeries[residualSeries.length - 1];

  const gridStroke = darkMode ? "#262F42" : "#E6E0D6";
  const tickFill = darkMode ? "#9AA4B8" : "#6F6A63";
  const scoreStroke = darkMode ? "#A78BFA" : "#865CC9";
  const pressureStroke = darkMode ? "#38BDF8" : "#3B74B8";
  const alarmStroke = darkMode ? "#FB7185" : "#C53030";

  return (
    <section className="grid grid-cols-1 gap-5 lg:grid-cols-2">
      {/* Chart 1: Peak Edge Residual Z-Score */}
      <div className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
              <TrendingUp className="h-4 w-4"/>
            </span>
            <h2 className="text-sm font-bold text-[#171615]">
              Peak Edge Residual Score
            </h2>
          </div>
          <span className="rounded-full bg-[#C7A6EE] px-2.5 py-0.5 font-mono text-[11px] font-semibold text-[#171615]">
            {history.length} frames · α = {alpha.toFixed(1)}
          </span>
        </div>

        {history.length === 0 ? (
          <div className="flex h-[200px] items-center justify-center rounded-2xl border border-dashed border-[#DFD8CC] bg-[#F7F4EE]/60 font-mono text-xs text-[#6F6A63]">
            Start a burst replay to plot live edge-residual scores
          </div>
        ) : (
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className="h-[200px] w-full"
            role="img"
            aria-label="Peak edge residual z-score over time"
          >
            {[
              scoreDomain.min,
              (scoreDomain.min + scoreDomain.max) / 2,
              scoreDomain.max,
            ].map((val, idx) => {
              const y = scaleY(val, scoreDomain, H, PAD);
              return (
                <g key={idx}>
                  <line
                    x1={PAD.left}
                    x2={W - PAD.right}
                    y1={y}
                    y2={y}
                    stroke={gridStroke}
                    strokeDasharray="3 4"
                  />
                  <text
                    x={PAD.left - 6}
                    y={y + 4}
                    textAnchor="end"
                    fill={tickFill}
                    className="font-mono text-[10px]"
                  >
                    {val.toFixed(1)}
                  </text>
                </g>
              );
            })}

            <rect
              x={PAD.left}
              y={PAD.top}
              width={W - PAD.left - PAD.right}
              height={Math.max(0, alphaY - PAD.top)}
              fill={darkMode ? "rgba(244, 63, 94, 0.14)" : "rgba(238, 167, 184, 0.24)"}
            />
            <line
              x1={PAD.left}
              x2={W - PAD.right}
              y1={alphaY}
              y2={alphaY}
              stroke={alarmStroke}
              strokeWidth="1.4"
              strokeDasharray="6 4"
            />
            <text
              x={W - PAD.right - 4}
              y={alphaY - 4}
              textAnchor="end"
              fill={alarmStroke}
              className="font-mono text-[10px] font-semibold"
            >
              Alarm α = {alpha.toFixed(1)}
            </text>

            <polyline
              fill="none"
              stroke={scoreStroke}
              strokeWidth="2.4"
              strokeLinejoin="round"
              points={scorePoints}
            />

            {history.map((f, idx) =>
              f.alert_triggered ? (
                <circle
                  key={`${f.reading_timestamp}-${idx}`}
                  cx={scaleX(idx, history.length, W, PAD)}
                  cy={scaleY(f.max_score, scoreDomain, H, PAD)}
                  r="4.5"
                  fill={alarmStroke}
                  stroke={darkMode ? "#131823" : "#FCFBF8"}
                  strokeWidth="1.5"
                />
              ) : null
            )}

            <text
              x={PAD.left}
              y={H - 6}
              fill={tickFill}
              className="font-mono text-[10px]"
            >
              {firstLabel}
            </text>
            {midLabel && (
              <text
                x={(PAD.left + W - PAD.right) / 2}
                y={H - 6}
                textAnchor="middle"
                fill={tickFill}
                className="font-mono text-[10px]"
              >
                {midLabel}
              </text>
            )}
            <text
              x={W - PAD.right}
              y={H - 6}
              textAnchor="end"
              fill={tickFill}
              className="font-mono text-[10px]"
            >
              {lastLabel}
            </text>
          </svg>
        )}
      </div>

      {/* Chart 2: Selectable 33-Sensor Pressure */}
      <div className="rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] p-5 shadow-[0_2px_12px_rgba(23,22,21,0.04)]">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#171615] text-[#FCFBF8]">
              <Gauge className="h-4 w-4"/>
            </span>
            <h2 className="text-sm font-bold text-[#171615]">
              Sensor Pressure ({selectedSensor})
            </h2>
          </div>

          <div className="flex items-center gap-2 font-mono text-[11px]">
            {Number.isFinite(latestPressure) && (
              <span className="rounded-full bg-[#A6C5ED] px-2 py-0.5 font-semibold text-[#171615]">
                {latestPressure.toFixed(2)} m
              </span>
            )}
            {Number.isFinite(latestResidual) && (
              <span className="rounded-full bg-[#EED2A5] px-2 py-0.5 font-semibold text-[#171615]">
                Δ {latestResidual >= 0 ? "+" : ""}
                {latestResidual.toFixed(3)} m
              </span>
            )}
            <select
              aria-label="Select pressure sensor"
              value={selectedSensor}
              onChange={(e) => setSelectedSensor(e.target.value)}
              disabled={sensorIds.length === 0}
              className="rounded-full border border-[#E6E0D6] bg-[#F7F4EE] px-2.5 py-1 font-mono text-xs font-semibold text-[#171615]"
            >
              {sensorIds.length === 0 ? (
                <option value="n1">n1</option>
              ) : (
                sensorIds.map((sid) => (
                  <option key={sid} value={sid}>
                    {sid}
                  </option>
                ))
              )}
            </select>
          </div>
        </div>

        {history.length === 0 ? (
          <div className="flex h-[200px] items-center justify-center rounded-2xl border border-dashed border-[#DFD8CC] bg-[#F7F4EE]/60 font-mono text-xs text-[#6F6A63]">
            Waiting for telemetry frames
          </div>
        ) : (
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className="h-[200px] w-full"
            role="img"
            aria-label={`Observed pressure at sensor ${selectedSensor}`}
          >
            {[
              pressureDomain.min,
              (pressureDomain.min + pressureDomain.max) / 2,
              pressureDomain.max,
            ].map((val, idx) => {
              const y = scaleY(val, pressureDomain, H, PAD);
              return (
                <g key={idx}>
                  <line
                    x1={PAD.left}
                    x2={W - PAD.right}
                    y1={y}
                    y2={y}
                    stroke={gridStroke}
                    strokeDasharray="3 4"
                  />
                  <text
                    x={PAD.left - 6}
                    y={y + 4}
                    textAnchor="end"
                    fill={tickFill}
                    className="font-mono text-[10px]"
                  >
                    {val.toFixed(1)}
                  </text>
                </g>
              );
            })}

            <polyline
              fill="none"
              stroke={pressureStroke}
              strokeWidth="2.4"
              strokeLinejoin="round"
              points={pressurePoints}
            />

            <text
              x={PAD.left}
              y={H - 6}
              fill={tickFill}
              className="font-mono text-[10px]"
            >
              {firstLabel}
            </text>
            {midLabel && (
              <text
                x={(PAD.left + W - PAD.right) / 2}
                y={H - 6}
                textAnchor="middle"
                fill={tickFill}
                className="font-mono text-[10px]"
              >
                {midLabel}
              </text>
            )}
            <text
              x={W - PAD.right}
              y={H - 6}
              textAnchor="end"
              fill={tickFill}
              className="font-mono text-[10px]"
            >
              {lastLabel}
            </text>
          </svg>
        )}
      </div>
    </section>
  );
}

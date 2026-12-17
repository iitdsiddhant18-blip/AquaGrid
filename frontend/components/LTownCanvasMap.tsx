"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Minus, Plus, RotateCcw } from "lucide-react";
import {
  applyCameraTransform,
  buildScreenCoordMap,
  clamp01,
  clampCameraPan,
  computeViewportTransform,
  DEFAULT_CAMERA,
  findNearestEdge,
  pressureColor,
  residualColor,
  worldToScreen,
  zoomCameraAtPoint,
  type CameraState,
} from "@/lib/mapMath";
import type {
  DispatchRoute,
  LiveFrame,
  MapLayer,
  NetworkEdge,
  NetworkTopology,
} from "@/lib/types";

interface LTownCanvasMapProps {
  topology: NetworkTopology;
  layer: MapLayer;
  latestFrame: LiveFrame | null;
  activeRoute: DispatchRoute | null;
  highlightedLinkId: string | null;
  darkMode?: boolean;
  onSelectLink: (linkId: string) => void;
}

const MIN_ZOOM = 1;
const MAX_ZOOM = 8;

export default function LTownCanvasMap({
  topology,
  layer,
  latestFrame,
  activeRoute,
  highlightedLinkId,
  darkMode = false,
  onSelectLink,
}: LTownCanvasMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const [size, setSize] = useState<{ width: number; height: number }>({
    width: 900,
    height: 580,
  });
  const [camera, setCamera] = useState<CameraState>(DEFAULT_CAMERA);
  const [isDragging, setIsDragging] = useState<boolean>(false);
  const [hoveredEdge, setHoveredEdge] = useState<{
    edge: NetworkEdge;
    x: number;
    y: number;
  } | null>(null);

  const targetCameraRef = useRef<CameraState>(DEFAULT_CAMERA);
  const displayCameraRef = useRef<CameraState>(DEFAULT_CAMERA);
  const zoomAnimRafRef = useRef<number | null>(null);
  const dragStateRef = useRef<{
    active: boolean;
    startX: number;
    startY: number;
    startPanX: number;
    startPanY: number;
    movedPx: number;
  }>({
    active: false,
    startX: 0,
    startY: 0,
    startPanX: 0,
    startPanY: 0,
    movedPx: 0,
  });

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const updateSize = () => {
      const rect = el.getBoundingClientRect();
      const w = Math.max(320, Math.floor(rect.width));
      const h = Math.max(420, Math.min(640, Math.floor(w * 0.62)));
      setSize({ width: w, height: h });
    };
    updateSize();
    const observer = new ResizeObserver(updateSize);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // Smooth inertial animation toward targetCameraRef (Google Maps-style glide)
  const scheduleCameraLerp = () => {
    if (zoomAnimRafRef.current !== null) return;
    const step = () => {
      const cur = displayCameraRef.current;
      const tgt = targetCameraRef.current;
      const dz = tgt.zoom - cur.zoom;
      const dx = tgt.panX - cur.panX;
      const dy = tgt.panY - cur.panY;

      if (Math.abs(dz) < 0.002 && Math.abs(dx) < 0.25 && Math.abs(dy) < 0.25) {
        displayCameraRef.current = tgt;
        setCamera(tgt);
        zoomAnimRafRef.current = null;
        return;
      }

      const next: CameraState = {
        zoom: cur.zoom + dz * 0.24,
        panX: cur.panX + dx * 0.24,
        panY: cur.panY + dy * 0.24,
      };
      displayCameraRef.current = next;
      setCamera(next);
      zoomAnimRafRef.current = window.requestAnimationFrame(step);
    };
    zoomAnimRafRef.current = window.requestAnimationFrame(step);
  };

  useEffect(() => {
    return () => {
      if (zoomAnimRafRef.current !== null) {
        window.cancelAnimationFrame(zoomAnimRafRef.current);
      }
    };
  }, []);

  // Non-passive wheel listener so mouse-wheel zooms smoothly without triggering Lenis page scroll
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      e.stopPropagation();

      const rect = canvas.getBoundingClientRect();
      const px = e.clientX - rect.left;
      const py = e.clientY - rect.top;

      // Normalize across trackpads and stepped mouse wheels
      const clampedDelta = Math.max(-180, Math.min(180, e.deltaY));
      const factor = Math.exp(-clampedDelta * 0.0018);

      targetCameraRef.current = zoomCameraAtPoint(
        targetCameraRef.current,
        px,
        py,
        factor,
        size.width,
        size.height,
        MIN_ZOOM,
        MAX_ZOOM
      );
      scheduleCameraLerp();
    };

    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      canvas.removeEventListener("wheel", onWheel);
    };
  }, [size.width, size.height]);

  const viewport = useMemo(
    () => computeViewportTransform(topology.bounds, size.width, size.height, 30),
    [topology.bounds, size.width, size.height]
  );

  const screenCoords = useMemo(
    () => buildScreenCoordMap(topology.nodes, viewport, camera),
    [topology.nodes, viewport, camera]
  );

  const suspectScores = useMemo(() => {
    const map = new Map<string, number>();
    if (!latestFrame) return map;
    for (const s of latestFrame.top_suspects) {
      map.set(s.link_id, s.score);
    }
    return map;
  }, [latestFrame]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1;
    canvas.width = Math.floor(size.width * dpr);
    canvas.height = Math.floor(size.height * dpr);

    let rafId: number | null = null;
    const shouldAnimate = Boolean(
      activeRoute || highlightedLinkId || latestFrame?.alert_triggered
    );

    const draw = (timestampMs: number) => {
      ctx.save();
      ctx.scale(dpr, dpr);

      // 1. Background + zoom-aware drafting grid
      ctx.fillStyle = darkMode ? "#0D111A" : "#FAF7F1";
      ctx.fillRect(0, 0, size.width, size.height);

      ctx.strokeStyle = darkMode ? "rgba(148, 163, 184, 0.08)" : "rgba(111, 106, 99, 0.12)";
      ctx.lineWidth = 1;
      const gridStep = 48 * Math.min(2, Math.max(0.75, camera.zoom * 0.5));
      const startX = ((camera.panX % gridStep) + gridStep) % gridStep;
      const startY = ((camera.panY % gridStep) + gridStep) % gridStep;
      ctx.beginPath();
      for (let gx = startX; gx < size.width; gx += gridStep) {
        ctx.moveTo(gx, 0);
        ctx.lineTo(gx, size.height);
      }
      for (let gy = startY; gy < size.height; gy += gridStep) {
        ctx.moveTo(0, gy);
        ctx.lineTo(size.width, gy);
      }
      ctx.stroke();

      // Gentle stroke scaling so zoomed pipes remain sharp without bloating
      const zoomStrokeBoost = Math.sqrt(camera.zoom);

      // 2. Pipes
      const basePipeColor = darkMode
        ? "rgba(148, 163, 184, 0.34)"
        : "rgba(111, 106, 99, 0.36)";
      const alphaThresh = latestFrame?.alpha ?? 8.0;

      ctx.lineCap = "round";
      for (const edge of topology.edges) {
        const a = screenCoords.get(edge.u);
        const b = screenCoords.get(edge.v);
        if (!a || !b) continue;

        const isHovered = hoveredEdge?.edge.link_id === edge.link_id;
        const isHighlighted = highlightedLinkId === edge.link_id;
        const score = suspectScores.get(edge.link_id) ?? 0;

        if (isHighlighted) {
          ctx.strokeStyle = darkMode ? "#F43F5E" : "#C53030";
          ctx.lineWidth = 4.6 * Math.min(1.5, zoomStrokeBoost);
        } else if (isHovered) {
          ctx.strokeStyle = darkMode ? "#38BDF8" : "#3B74B8";
          ctx.lineWidth = 3.8 * Math.min(1.5, zoomStrokeBoost);
        } else if (layer === "evidence" && score > 0) {
          const intensity = clamp01(score / Math.max(alphaThresh * 1.6, 1));
          ctx.strokeStyle = residualColor(Math.max(0.35, intensity));
          ctx.lineWidth = (2.2 + 2.2 * intensity) * Math.min(1.4, zoomStrokeBoost);
        } else {
          ctx.strokeStyle = basePipeColor;
          ctx.lineWidth = 1.35 * Math.min(1.4, zoomStrokeBoost);
        }

        ctx.beginPath();
        ctx.moveTo(a[0], a[1]);
        ctx.lineTo(b[0], b[1]);
        ctx.stroke();
      }

      // 3. Active Dijkstra dispatch route
      if (activeRoute && activeRoute.coordinates.length > 0) {
        const pts = activeRoute.coordinates.map(([wx, wy]) => {
          const [bx, by] = worldToScreen(wx, wy, viewport);
          return applyCameraTransform(bx, by, camera);
        });
        const [midBaseX, midBaseY] = worldToScreen(
          activeRoute.target_midpoint_xy[0],
          activeRoute.target_midpoint_xy[1],
          viewport
        );
        const [midX, midY] = applyCameraTransform(midBaseX, midBaseY, camera);

        ctx.strokeStyle = darkMode ? "rgba(52, 211, 153, 0.28)" : "rgba(47, 133, 90, 0.26)";
        ctx.lineWidth = 8;
        ctx.lineJoin = "round";
        ctx.beginPath();
        pts.forEach(([x, y], idx) => (idx === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
        ctx.lineTo(midX, midY);
        ctx.stroke();

        ctx.strokeStyle = darkMode ? "#34D399" : "#245A36";
        ctx.lineWidth = 3;
        ctx.setLineDash([8, 6]);
        ctx.lineDashOffset = -((timestampMs / 45) % 14);
        ctx.beginPath();
        pts.forEach(([x, y], idx) => (idx === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
        ctx.lineTo(midX, midY);
        ctx.stroke();
        ctx.setLineDash([]);

        const pulse = 7 + 7 * ((timestampMs % 1200) / 1200);
        const pulseAlpha = 1 - (timestampMs % 1200) / 1200;
        ctx.strokeStyle = darkMode
          ? `rgba(244, 63, 94, ${pulseAlpha.toFixed(2)})`
          : `rgba(197, 48, 48, ${pulseAlpha.toFixed(2)})`;
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.arc(midX, midY, pulse, 0, Math.PI * 2);
        ctx.stroke();

        ctx.fillStyle = darkMode ? "#F43F5E" : "#C53030";
        ctx.beginPath();
        ctx.arc(midX, midY, 4.5, 0, Math.PI * 2);
        ctx.fill();
      }

      // 4. Nodes
      const nodeResiduals = latestFrame?.node_residuals ?? [];
      const nodePressures = latestFrame?.node_pressures ?? [];
      let maxAbsRes = 0.05;
      if (layer === "residual" && nodeResiduals.length === topology.nodes.length) {
        for (const r of nodeResiduals) {
          const a = Math.abs(r);
          if (a > maxAbsRes) maxAbsRes = a;
        }
      }

      const nodeScale = Math.min(1.5, Math.sqrt(camera.zoom));

      for (let i = 0; i < topology.nodes.length; i++) {
        const node = topology.nodes[i];
        const pt = screenCoords.get(node.id);
        if (!pt) continue;
        const [sx, sy] = pt;
        if (sx < -20 || sx > size.width + 20 || sy < -20 || sy > size.height + 20) continue;

        if (node.node_type === "reservoir") {
          ctx.fillStyle = darkMode ? "#38BDF8" : "#234E82";
          ctx.strokeStyle = darkMode ? "#0D111A" : "#FCFBF8";
          ctx.lineWidth = 1.5;
          ctx.fillRect(sx - 5.5, sy - 5.5, 11, 11);
          ctx.strokeRect(sx - 5.5, sy - 5.5, 11, 11);
          continue;
        }

        if (node.node_type === "tank") {
          ctx.fillStyle = darkMode ? "#A78BFA" : "#865CC9";
          ctx.strokeStyle = darkMode ? "#0D111A" : "#FCFBF8";
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(sx, sy - 7);
          ctx.lineTo(sx + 6.5, sy);
          ctx.lineTo(sx, sy + 7);
          ctx.lineTo(sx - 6.5, sy);
          ctx.closePath();
          ctx.fill();
          ctx.stroke();
          continue;
        }

        if (layer === "residual" && nodeResiduals.length === topology.nodes.length) {
          const norm = clamp01(Math.abs(nodeResiduals[i]) / maxAbsRes);
          ctx.fillStyle = residualColor(norm);
          ctx.beginPath();
          ctx.arc(sx, sy, (2.0 + 3.8 * norm) * nodeScale, 0, Math.PI * 2);
          ctx.fill();
        } else if (layer === "pressure" && nodePressures.length === topology.nodes.length) {
          ctx.fillStyle = pressureColor(nodePressures[i]);
          ctx.beginPath();
          ctx.arc(sx, sy, 3.0 * nodeScale, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.fillStyle = darkMode ? "rgba(226, 232, 240, 0.34)" : "rgba(23, 22, 21, 0.28)";
          ctx.beginPath();
          ctx.arc(sx, sy, 1.6 * nodeScale, 0, Math.PI * 2);
          ctx.fill();
        }

        if (node.is_sensor) {
          ctx.strokeStyle = darkMode ? "#38BDF8" : "#3B74B8";
          ctx.lineWidth = 1.8;
          ctx.beginPath();
          ctx.arc(sx, sy, 5.2 * Math.min(1.25, nodeScale), 0, Math.PI * 2);
          ctx.stroke();

          if (camera.zoom >= 2.2) {
            ctx.font = "600 10px ui-monospace, SFMono-Regular, monospace";
            ctx.fillStyle = darkMode ? "#BAE6FD" : "#234E82";
            ctx.fillText(node.id, sx + 8, sy + 3);
          }
        }

        if (node.is_depot) {
          ctx.fillStyle = darkMode ? "#34D399" : "#245A36";
          ctx.strokeStyle = darkMode ? "#0D111A" : "#FCFBF8";
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.arc(sx, sy, 6.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();

          ctx.font = "600 11px ui-monospace, SFMono-Regular, monospace";
          ctx.fillStyle = darkMode ? "#6EE7B7" : "#245A36";
          ctx.fillText(`DEPOT ${node.id}`, sx + 9, sy + 4);
        }
      }

      // 5. Highlighted pipe badge
      if (highlightedLinkId) {
        const edge = topology.edges.find((e) => e.link_id === highlightedLinkId);
        if (edge) {
          const a = screenCoords.get(edge.u);
          const b = screenCoords.get(edge.v);
          if (a && b) {
            const mx = (a[0] + b[0]) / 2;
            const my = (a[1] + b[1]) / 2;
            ctx.font = "700 11px ui-monospace, SFMono-Regular, monospace";
            const label = `FLAGGED ${edge.link_id}`;
            const w = ctx.measureText(label).width + 12;
            ctx.fillStyle = darkMode ? "#F43F5E" : "#171615";
            ctx.fillRect(mx + 8, my - 20, w, 19);
            ctx.fillStyle = "#FCFBF8";
            ctx.fillText(label, mx + 14, my - 7);
          }
        }
      }

      ctx.restore();

      if (shouldAnimate) {
        rafId = window.requestAnimationFrame(draw);
      }
    };

    rafId = window.requestAnimationFrame(draw);
    return () => {
      if (rafId !== null) window.cancelAnimationFrame(rafId);
    };
  }, [
    topology,
    layer,
    latestFrame,
    activeRoute,
    highlightedLinkId,
    hoveredEdge,
    darkMode,
    size,
    viewport,
    camera,
    screenCoords,
    suspectScores,
  ]);

  const handleZoomButton = (factor: number) => {
    targetCameraRef.current = zoomCameraAtPoint(
      targetCameraRef.current,
      size.width / 2,
      size.height / 2,
      factor,
      size.width,
      size.height,
      MIN_ZOOM,
      MAX_ZOOM
    );
    scheduleCameraLerp();
  };

  const handleResetView = () => {
    targetCameraRef.current = DEFAULT_CAMERA;
    scheduleCameraLerp();
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    dragStateRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      startPanX: displayCameraRef.current.panX,
      startPanY: displayCameraRef.current.panY,
      movedPx: 0,
    };
    setIsDragging(true);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const drag = dragStateRef.current;
    if (drag.active) {
      const dx = e.clientX - drag.startX;
      const dy = e.clientY - drag.startY;
      drag.movedPx = Math.max(drag.movedPx, Math.hypot(dx, dy));

      if (displayCameraRef.current.zoom > 1.001) {
        const next = clampCameraPan(
          {
            zoom: displayCameraRef.current.zoom,
            panX: drag.startPanX + dx,
            panY: drag.startPanY + dy,
          },
          size.width,
          size.height
        );
        displayCameraRef.current = next;
        targetCameraRef.current = next;
        setCamera(next);
        if (hoveredEdge !== null) setHoveredEdge(null);
      }
      return;
    }

    const rect = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const py = e.clientY - rect.top;
    const hit = findNearestEdge(px, py, topology.edges, screenCoords, 9);
    if (hit) {
      setHoveredEdge({ edge: hit, x: px, y: py });
    } else if (hoveredEdge !== null) {
      setHoveredEdge(null);
    }
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (dragStateRef.current.active) {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
      dragStateRef.current.active = false;
      setIsDragging(false);
    }
  };

  const handleClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    // Do not trigger pipe routing when finishing a drag-pan gesture
    if (dragStateRef.current.movedPx > 5) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const py = e.clientY - rect.top;
    const hit = findNearestEdge(px, py, topology.edges, screenCoords, 10);
    if (hit) {
      onSelectLink(hit.link_id);
    }
  };

  const cursorClass = isDragging
    ? "cursor-grabbing"
    : camera.zoom > 1.01
    ? "cursor-grab"
    : "cursor-crosshair";

  return (
    <div
      ref={containerRef}
      data-lenis-prevent
      className="w-full overflow-hidden rounded-[24px] border border-[#E6E0D6] bg-[#FCFBF8] shadow-[0_2px_12px_rgba(23,22,21,0.04)]"
    >
      {/* Dedicated Canvas Stage: keeps floating zoom controls strictly inside map bounds in all aspect ratios */}
      <div className="relative overflow-hidden">
        <canvas
          ref={canvasRef}
          style={{ width: size.width, height: size.height, touchAction: "none" }}
          className={`block select-none ${cursorClass}`}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
          onPointerLeave={() => {
            if (!dragStateRef.current.active) setHoveredEdge(null);
          }}
          onClick={handleClick}
        />

        {/* Compact Floating Zoom Controls */}
        <div className="absolute bottom-3 right-3 z-10 flex flex-col items-center gap-0.5 rounded-xl border border-[#E6E0D6] bg-[#FCFBF8]/95 p-1 shadow-sm backdrop-blur">
          <button
            type="button"
            onClick={() => handleZoomButton(1.4)}
            aria-label="Zoom in map"
            title="Zoom in"
            className="flex h-6 w-6 items-center justify-center rounded-lg text-[#171615] transition hover:bg-[#F2EEE6]"
          >
            <Plus className="h-3 w-3"/>
          </button>
          <span className="py-0.5 font-mono text-[9px] font-semibold leading-none tabular-nums text-[#6F6A63]">
            {Math.round(camera.zoom * 100)}%
          </span>
          <button
            type="button"
            onClick={() => handleZoomButton(1 / 1.4)}
            aria-label="Zoom out map"
            title="Zoom out"
            className="flex h-6 w-6 items-center justify-center rounded-lg text-[#171615] transition hover:bg-[#F2EEE6]"
          >
            <Minus className="h-3 w-3"/>
          </button>
          {camera.zoom > 1.01 && (
            <button
              type="button"
              onClick={handleResetView}
              aria-label="Reset map zoom"
              title="Reset view"
              className="mt-0.5 flex h-6 w-6 items-center justify-center rounded-lg border-t border-[#E6E0D6] pt-0.5 text-[#171615] transition hover:bg-[#F2EEE6]"
            >
              <RotateCcw className="h-3 w-3"/>
            </button>
          )}
        </div>

        {hoveredEdge && !isDragging && (
          <div
            className="pointer-events-none absolute z-10 rounded-2xl border border-[#E6E0D6] bg-[#FCFBF8]/95 px-3 py-2 font-mono text-xs shadow-md"
            style={{
              left: Math.min(hoveredEdge.x + 14, size.width - 200),
              top: Math.max(hoveredEdge.y - 58, 10),
            }}
          >
            <div className="font-semibold text-[#171615]">
              {hoveredEdge.edge.link_id}{" "}
              <span className="font-normal text-[#6F6A63]">({hoveredEdge.edge.link_type})</span>
            </div>
            <div className="text-[11px] text-[#6F6A63]">
              {hoveredEdge.edge.u} ↔ {hoveredEdge.edge.v} · {hoveredEdge.edge.length_m.toFixed(1)} m
            </div>
            <div className="mt-0.5 text-[10px] text-[#3B74B8]">Click to route · Wheel to zoom</div>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E6E0D6] bg-[#FCFBF8] px-4 py-2.5 text-[11px] text-[#6F6A63]">
        <div className="flex flex-wrap items-center gap-3.5 font-mono">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full border-2 border-[#3B74B8]" />
            Sensor ({topology.num_sensors})
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[#245A36]" />
            Depot ({topology.depot_node_id})
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 bg-[#234E82]" />
            Reservoir
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rotate-45 bg-[#865CC9]" />
            Tank T1
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-4 bg-[#245A36]" />
            Dispatch Route
          </span>
        </div>
        <div className="font-mono text-[#6F6A63]">
          Scroll to zoom · Drag to pan ·{" "}
          {layer === "pressure"
            ? "Pressure: 15 m to 70 m"
            : layer === "residual"
            ? "Node |Δr|: low to high"
            : "Suspect z-score: low to high"}
        </div>
      </div>
    </div>
  );
}

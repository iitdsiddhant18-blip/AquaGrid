"use client";

import { useEffect, useRef, useState } from "react";
import { getFrontendConfig } from "@/lib/config";
import type { LeakAlert, LiveFrame, WsEvent } from "@/lib/types";

export type WsStatus = "connecting" | "connected" | "disconnected";

interface UseLiveStreamOptions {
  onFrame: (frame: LiveFrame) => void;
  onAlert: (alert: LeakAlert) => void;
  onAlertAcknowledged: (alert: LeakAlert) => void;
}

export function useLiveStream({
  onFrame,
  onAlert,
  onAlertAcknowledged,
}: UseLiveStreamOptions): WsStatus {
  const [status, setStatus] = useState<WsStatus>("connecting");
  const handlersRef = useRef({ onFrame, onAlert, onAlertAcknowledged });
  handlersRef.current = { onFrame, onAlert, onAlertAcknowledged };

  useEffect(() => {
    let closed = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = () => {
      if (closed) return;
      let wsUrl: string;
      try {
        wsUrl = getFrontendConfig().alertingWsUrl;
      } catch {
        setStatus("disconnected");
        return;
      }

      setStatus("connecting");
      ws = new WebSocket(wsUrl);

      ws.onopen = () => {
        if (!closed) setStatus("connected");
      };

      ws.onmessage = (event) => {
        try {
          const parsed = JSON.parse(String(event.data)) as WsEvent;
          if (parsed.type === "connected" && parsed.data.latest_frame) {
            handlersRef.current.onFrame(parsed.data.latest_frame);
          } else if (parsed.type === "telemetry_frame") {
            handlersRef.current.onFrame(parsed.data);
          } else if (parsed.type === "leak_alert") {
            handlersRef.current.onAlert(parsed.data);
          } else if (parsed.type === "alert_acknowledged") {
            handlersRef.current.onAlertAcknowledged(parsed.data);
          }
        } catch {
          // Ignore malformed WS payloads cleanly
        }
      };

      ws.onerror = () => {
        ws?.close();
      };

      ws.onclose = () => {
        if (closed) return;
        setStatus("disconnected");
        reconnectTimer = setTimeout(connect, 2500);
      };
    };

    connect();
    return () => {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, []);

  return status;
}

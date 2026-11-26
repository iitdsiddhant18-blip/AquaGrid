"""2019 BattLeDIM SCADA Replayer: signs real 5-minute frames with HMAC-SHA256 and streams to Ingestion."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import httpx
import pandas as pd

from src.config import Settings, get_settings
from src.security.tamper_simulator import make_valid_envelope


class ScadaReplayer:
    """Streams real 2019 BattLeDIM pressure readings as HMAC-signed envelopes to the Ingestion API."""

    def __init__(
        self,
        settings: Settings,
        pressures_df: pd.DataFrame | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self._pressures_df = pressures_df
        self._transport = transport

    def _load_df(self) -> pd.DataFrame:
        if self._pressures_df is None:
            pq_path = self.settings.processed_dir_path / "scada_2019_pressures.parquet"
            self._pressures_df = pd.read_parquet(pq_path)
        return self._pressures_df

    async def replay(
        self,
        start_step: int = 0,
        limit: int | None = None,
        tick_delay_sec: float | None = None,
        nonce_prefix: str = "replay2019",
    ) -> dict[str, Any]:
        """Stream `limit` real 2019 frames starting at `start_step` to POST /api/v1/telemetry."""
        df = self._load_df()
        count = int(limit if limit is not None else self.settings.replayer_default_limit)
        delay = float(
            tick_delay_sec if tick_delay_sec is not None else self.settings.replayer_tick_delay_sec
        )
        slice_df = df.iloc[start_step : start_step + count]
        sensor_ids = list(slice_df.columns)

        status_counts: dict[str, int] = {"ACCEPTED": 0, "REJECTED": 0, "FLAGGED_SPOOF": 0}
        http_counts: dict[int, int] = {}
        queued_count = 0

        client_kwargs: dict[str, Any] = {
            "base_url": self.settings.ingestion_base_url,
            "timeout": 15.0,
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        async with httpx.AsyncClient(**client_kwargs) as client:
            for offset_idx, (ts, row) in enumerate(slice_df.iterrows()):
                now_utc = datetime.now(timezone.utc)
                nonce = f"{nonce_prefix}-{start_step + offset_idx:06d}-{uuid4().hex[:6]}"
                envelope = make_valid_envelope(
                    secret=self.settings.scada_hmac_secret,
                    gateway_id=self.settings.replayer_gateway_id,
                    sent_at_utc=now_utc,
                    nonce=nonce,
                    reading_timestamp=pd.Timestamp(ts).to_pydatetime(),
                    pressures={sid: float(row[sid]) for sid in sensor_ids},
                )
                resp = await client.post(
                    "/api/v1/telemetry",
                    json=envelope.model_dump(mode="json"),
                )
                http_counts[resp.status_code] = http_counts.get(resp.status_code, 0) + 1
                body = resp.json()
                verdict_status = body["verdict"]["status"]
                status_counts[verdict_status] = status_counts.get(verdict_status, 0) + 1
                if body.get("queued"):
                    queued_count += 1

                if delay > 0.0:
                    await asyncio.sleep(delay)

        return {
            "start_step": start_step,
            "frames_sent": len(slice_df),
            "queued_count": queued_count,
            "status_counts": status_counts,
            "http_status_counts": {str(k): v for k, v in sorted(http_counts.items())},
            "first_reading_timestamp": str(slice_df.index[0]) if not slice_df.empty else None,
            "last_reading_timestamp": str(slice_df.index[-1]) if not slice_df.empty else None,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="AquaGrid 2019 SCADA HMAC-Signed Replayer")
    parser.add_argument("--start-step", type=int, default=0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--delay", type=float, default=None)
    parser.add_argument("--nonce-prefix", type=str, default="replay2019")
    args = parser.parse_args()

    settings = get_settings()
    replayer = ScadaReplayer(settings=settings)
    summary = asyncio.run(
        replayer.replay(
            start_step=args.start_step,
            limit=args.limit,
            tick_delay_sec=args.delay,
            nonce_prefix=args.nonce_prefix,
        )
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

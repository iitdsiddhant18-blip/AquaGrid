"""Detection Microservice (:8002): consumes telemetry.valid, runs StreamingEdgeDetector, emits alerts & frames."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.config import Settings, get_settings
from src.detection.streaming import StreamingEdgeDetector
from src.messaging.rabbitmq import (
    InMemoryJsonPublisher,
    JsonQueuePublisher,
    RabbitMQJsonConsumer,
    RabbitMQJsonPublisher,
)


class QuarantineRequest(BaseModel):
    quarantine: list[str] = Field(default_factory=list)
    restore: list[str] = Field(default_factory=list)
    restore_all: bool = False


def create_detection_app(
    settings: Settings | None = None,
    detector: StreamingEdgeDetector | None = None,
    publisher: JsonQueuePublisher | None = None,
    enable_broker_consumer: bool = True,
    enable_rabbitmq: bool = True,
) -> FastAPI:
    """Factory creating the Detection Microservice FastAPI app with optional test injection."""
    if not enable_rabbitmq:
        enable_broker_consumer = False

    cfg = settings or get_settings()
    stream_detector = detector or StreamingEdgeDetector.from_settings(cfg)
    if publisher is not None:
        pub: JsonQueuePublisher = publisher
    elif not enable_rabbitmq:
        pub = InMemoryJsonPublisher()
    else:
        pub = RabbitMQJsonPublisher(
            amqp_url=cfg.rabbitmq_url,
            queues=[cfg.rabbitmq_alerts_queue, cfg.rabbitmq_live_frames_queue],
        )

    async def handle_telemetry_message(message: dict[str, Any]) -> None:
        quarantined = message.get("quarantined_sensors")
        result = stream_detector.process_frame(
            reading_timestamp=message["reading_timestamp"],
            pressures=message["pressures"],
            quarantined_sensors=quarantined,
        )
        frame = result.get("frame", result)
        alerts = result.get("alerts", [])
        await pub.publish_json(cfg.rabbitmq_live_frames_queue, frame)
        for alert in alerts:
            await pub.publish_json(cfg.rabbitmq_alerts_queue, alert)

    consumer: RabbitMQJsonConsumer | None = (
        RabbitMQJsonConsumer(
            amqp_url=cfg.rabbitmq_url,
            queue_name=cfg.rabbitmq_telemetry_queue,
            handler=handle_telemetry_message,
        )
        if enable_broker_consumer
        else None
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await pub.connect()
        if consumer is not None:
            await consumer.start()
        try:
            yield
        finally:
            if consumer is not None:
                await consumer.stop()
            await pub.close()

    app = FastAPI(
        title="AquaGrid Detection Service",
        version="0.4.1",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.handle_telemetry_message = handle_telemetry_message
    app.state.detector = stream_detector

    @app.get("/health")
    async def health() -> dict[str, Any]:
        snap = stream_detector.status_snapshot()
        return {
            "service": "aquagrid-detection",
            "status": "ok",
            "consuming_queue": cfg.rabbitmq_telemetry_queue,
            "alerts_queue": cfg.rabbitmq_alerts_queue,
            "live_frames_queue": cfg.rabbitmq_live_frames_queue,
            "frames_processed": snap["frames_processed"],
            "alerts_emitted": snap["alerts_emitted"],
        }

    @app.get("/api/v1/detector/status")
    async def detector_status() -> dict[str, Any]:
        return stream_detector.status_snapshot()

    @app.post("/api/v1/detector/reset")
    async def reset_detector() -> dict[str, Any]:
        stream_detector.reset()
        return {"status": "reset", "detector": stream_detector.status_snapshot()}

    @app.get("/api/v1/detector/observability")
    async def get_observability(dropped: str | None = Query(default=None)) -> dict[str, Any]:
        try:
            if dropped is not None:
                parsed = [s.strip() for s in dropped.split(",") if s.strip()]
                return stream_detector.interpolator.compute_observability_report(
                    parsed, min_sensors=1
                )
            return stream_detector.interpolator.compute_observability_report(
                stream_detector.quarantined_sensors, min_sensors=1
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/v1/detector/quarantine")
    async def update_quarantine(req: QuarantineRequest) -> dict[str, Any]:
        try:
            if req.restore_all:
                stream_detector.restore_sensors()
            if req.restore:
                stream_detector.restore_sensors(req.restore)
            if req.quarantine:
                stream_detector.quarantine_sensors(req.quarantine)
            return stream_detector.interpolator.compute_observability_report(
                stream_detector.quarantined_sensors, min_sensors=1
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    return app


def get_app() -> FastAPI:
    """Lazy ASGI app factory for uvicorn (`uvicorn src.services.detection_app:get_app --factory`)."""
    return create_detection_app()

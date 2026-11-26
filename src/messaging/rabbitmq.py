"""Async RabbitMQ publishers and consumers using aio-pika with durable queues."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import aio_pika


class TelemetryPublisher(Protocol):
    """Async message-queue interface for forwarding validated telemetry frames."""

    async def connect(self) -> None: ...

    async def close(self) -> None: ...

    async def publish_telemetry(self, message: dict[str, Any]) -> None: ...


class JsonQueuePublisher(Protocol):
    """Generic async multi-queue JSON publisher interface."""

    async def connect(self) -> None: ...

    async def close(self) -> None: ...

    async def publish_json(self, queue_name: str, message: dict[str, Any]) -> None: ...


class RabbitMQTelemetryPublisher:
    """Publishes verified telemetry frames to RabbitMQ's durable telemetry queue."""

    def __init__(self, amqp_url: str, queue_name: str) -> None:
        self.amqp_url = amqp_url
        self.queue_name = queue_name
        self._connection: aio_pika.abc.AbstractRobustConnection | None = None
        self._channel: aio_pika.abc.AbstractChannel | None = None
        self._queue: aio_pika.abc.AbstractQueue | None = None

    @property
    def is_connected(self) -> bool:
        return self._connection is not None and not self._connection.is_closed

    async def connect(self) -> None:
        if self.is_connected:
            return
        self._connection = await aio_pika.connect_robust(self.amqp_url)
        self._channel = await self._connection.channel()
        self._queue = await self._channel.declare_queue(self.queue_name, durable=True)

    async def close(self) -> None:
        if self._connection is not None and not self._connection.is_closed:
            await self._connection.close()
        self._connection = None
        self._channel = None
        self._queue = None

    async def publish_telemetry(self, message: dict[str, Any]) -> None:
        if not self.is_connected or self._channel is None:
            await self.connect()
        assert self._channel is not None
        body = json.dumps(message, separators=(",", ":")).encode("utf-8")
        amqp_msg = aio_pika.Message(
            body=body,
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await self._channel.default_exchange.publish(amqp_msg, routing_key=self.queue_name)

    async def purge_queue(self) -> int:
        """Purge pending messages from the telemetry queue (used by integration tests)."""
        if not self.is_connected or self._channel is None:
            await self.connect()
        assert self._channel is not None
        q = await self._channel.declare_queue(self.queue_name, durable=True)
        res = await q.purge()
        return int(getattr(res, "message_count", 0) or 0)

    async def queue_message_count(self) -> int:
        """Return current ready message count on the durable telemetry queue."""
        if not self.is_connected or self._channel is None:
            await self.connect()
        assert self._channel is not None
        underlay = getattr(self._channel, "channel", None)
        if underlay is not None and hasattr(underlay, "queue_declare"):
            res = await underlay.queue_declare(self.queue_name, passive=True)
            return int(getattr(res, "message_count", 0) or 0)
        q = await self._channel.declare_queue(self.queue_name, durable=True, passive=True)
        return int(q.declaration_result.message_count or 0)


class InMemoryTelemetryPublisher:
    """In-memory publisher for deterministic FastAPI unit tests (no RabbitMQ broker needed)."""

    def __init__(self) -> None:
        self.published: list[dict[str, Any]] = []
        self.connected: bool = False

    async def connect(self) -> None:
        self.connected = True

    async def close(self) -> None:
        self.connected = False

    async def publish_telemetry(self, message: dict[str, Any]) -> None:
        self.published.append(message)


class RabbitMQJsonPublisher:
    """Durable multi-queue JSON publisher shared by Detection Service."""

    def __init__(self, amqp_url: str, queues: list[str]) -> None:
        self.amqp_url = amqp_url
        self.queues = list(queues)
        self._connection: aio_pika.abc.AbstractRobustConnection | None = None
        self._channel: aio_pika.abc.AbstractChannel | None = None
        self._declared: set[str] = set()

    @property
    def is_connected(self) -> bool:
        return self._connection is not None and not self._connection.is_closed

    async def connect(self) -> None:
        if self.is_connected:
            return
        self._connection = await aio_pika.connect_robust(self.amqp_url)
        self._channel = await self._connection.channel()
        for q_name in self.queues:
            await self._channel.declare_queue(q_name, durable=True)
            self._declared.add(q_name)

    async def close(self) -> None:
        if self._connection is not None and not self._connection.is_closed:
            await self._connection.close()
        self._connection = None
        self._channel = None
        self._declared.clear()

    async def publish_json(self, queue_name: str, message: dict[str, Any]) -> None:
        if not self.is_connected or self._channel is None:
            await self.connect()
        assert self._channel is not None
        if queue_name not in self._declared:
            await self._channel.declare_queue(queue_name, durable=True)
            self._declared.add(queue_name)
        body = json.dumps(message, separators=(",", ":")).encode("utf-8")
        amqp_msg = aio_pika.Message(
            body=body,
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await self._channel.default_exchange.publish(amqp_msg, routing_key=queue_name)


class InMemoryJsonPublisher:
    """In-memory multi-queue publisher for deterministic unit tests."""

    def __init__(self) -> None:
        self.messages_by_queue: dict[str, list[dict[str, Any]]] = {}
        self.connected: bool = False

    async def connect(self) -> None:
        self.connected = True

    async def close(self) -> None:
        self.connected = False

    async def publish_json(self, queue_name: str, message: dict[str, Any]) -> None:
        self.messages_by_queue.setdefault(queue_name, []).append(message)


class RabbitMQJsonConsumer:
    """Background RabbitMQ consumer that decodes JSON messages and invokes an async handler."""

    def __init__(
        self,
        amqp_url: str,
        queue_name: str,
        handler: Callable[[dict[str, Any]], Awaitable[None]],
        prefetch_count: int = 16,
    ) -> None:
        self.amqp_url = amqp_url
        self.queue_name = queue_name
        self.handler = handler
        self.prefetch_count = int(prefetch_count)
        self._connection: aio_pika.abc.AbstractRobustConnection | None = None
        self._channel: aio_pika.abc.AbstractChannel | None = None
        self._queue: aio_pika.abc.AbstractQueue | None = None
        self._consumer_tag: str | None = None

    async def start(self) -> None:
        self._connection = await aio_pika.connect_robust(self.amqp_url)
        self._channel = await self._connection.channel()
        await self._channel.set_qos(prefetch_count=self.prefetch_count)
        self._queue = await self._channel.declare_queue(self.queue_name, durable=True)

        async def _on_message(message: aio_pika.abc.AbstractIncomingMessage) -> None:
            async with message.process(requeue=False):
                payload = json.loads(message.body.decode("utf-8"))
                await self.handler(payload)

        self._consumer_tag = await self._queue.consume(_on_message)

    async def stop(self) -> None:
        if self._queue is not None and self._consumer_tag is not None:
            try:
                await self._queue.cancel(self._consumer_tag)
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
        if self._connection is not None and not self._connection.is_closed:
            await self._connection.close()
        self._connection = None
        self._channel = None
        self._queue = None
        self._consumer_tag = None

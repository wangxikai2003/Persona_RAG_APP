from __future__ import annotations

"""Knowledge 图谱 WS 订阅广播。
MAIDX 抽取不再推送 `node_upsert`；Tab3 / WS 图谱由「工作区同步到知识网络」等显式路由广播 `snapshot_replace`。
"""

import asyncio
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket


@dataclass
class GraphStreamService:
    clients: set[WebSocket] = field(default_factory=set)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self.lock:
            self.clients.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self.lock:
            self.clients.discard(ws)

    async def _send_safe(self, client: WebSocket, message: dict[str, Any]) -> WebSocket | None:
        try:
            await client.send_json(message)
        except Exception:
            return client
        return None

    async def broadcast(self, message: dict[str, Any]) -> None:
        async with self.lock:
            clients = list(self.clients)
        if not clients:
            return
        results = await asyncio.gather(
            *[self._send_safe(c, message) for c in clients],
            return_exceptions=False,
        )
        to_remove = [x for x in results if x is not None]
        if to_remove:
            async with self.lock:
                for client in to_remove:
                    self.clients.discard(client)

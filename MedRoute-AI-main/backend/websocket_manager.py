"""Tracks connected WebSocket clients for public hospital updates and user-scoped notifications."""
import asyncio
import logging
from collections import defaultdict
from typing import Dict, Set

from fastapi import WebSocket

log = logging.getLogger("hospital-api")


class ConnectionManager:
    def __init__(self) -> None:
        self._clients: Set[WebSocket] = set()
        self._user_clients: Dict[str, Set[WebSocket]] = defaultdict(set)

    @property
    def count(self) -> int:
        return len(self._clients)

    @property
    def user_client_count(self) -> int:
        return sum(len(s) for s in self._user_clients.values())

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def connect_user(self, user_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._user_clients[user_id].add(ws)

    def disconnect_user(self, user_id: str, ws: WebSocket) -> None:
        clients = self._user_clients.get(user_id)
        if clients:
            clients.discard(ws)
            if not clients:
                self._user_clients.pop(user_id, None)

    async def broadcast(self, message: dict) -> None:
        clients = list(self._clients)

        async def _send(ws: WebSocket):
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001 - dead connection, drop it
                self.disconnect(ws)

        if clients:
            await asyncio.gather(*(_send(c) for c in clients))

    async def send_to_user(self, user_id: str, message: dict) -> None:
        clients = list(self._user_clients.get(user_id, ()))

        async def _send(ws: WebSocket):
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001
                self.disconnect_user(user_id, ws)

        if clients:
            await asyncio.gather(*(_send(c) for c in clients))


manager = ConnectionManager()

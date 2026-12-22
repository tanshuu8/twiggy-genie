import asyncio
import json
from hashlib import sha256
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError


class SearchCache:
    def __init__(self, client: Redis | None, ttl: int, timeout: float) -> None:
        self.client = client
        self.ttl = ttl
        self.timeout = min(timeout, 0.25)

    @staticmethod
    def key(namespace: str, value: str) -> str:
        return f"twiggy:search:v1:{namespace}:{sha256(value.encode()).hexdigest()}"

    async def get(self, namespace: str, value: str) -> Any:
        if self.client is None:
            return None
        try:
            async with asyncio.timeout(self.timeout):
                data = await self.client.get(self.key(namespace, value))
            return json.loads(data) if data else None
        except (RedisError, OSError, TimeoutError, ValueError):
            return None

    async def set(self, namespace: str, value: str, data: Any) -> None:
        if self.client is None:
            return
        try:
            async with asyncio.timeout(self.timeout):
                await self.client.set(self.key(namespace, value), json.dumps(data), ex=self.ttl)
        except (RedisError, OSError, TimeoutError, ValueError):
            pass

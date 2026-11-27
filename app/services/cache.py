"""Dashboard result cache.

Production uses Redis; tests use fakeredis (see README). The cache key always
carries the definition version, which is what makes acceptance criterion 5 hold:
after a publish the old key is simply never read again.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

CACHE_TTL_SECONDS = 600


def filters_hash(filters: dict[str, Any], scope: dict[str, Any] | None = None) -> str:
    """Hash of everything that changes the result except code and version.

    The caller's data scope is part of the hash: two roles with different site
    scopes must never share a cache entry.
    """
    payload = {"filters": filters, "scope": scope or {}}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def cache_key(code: str, version: int, filters: dict[str, Any], scope: dict[str, Any] | None = None) -> str:
    return f"dash:{code}:{version}:{filters_hash(filters, scope)}"


@dataclass
class DashCache:
    """Thin wrapper over a Redis-like client that records what it read."""

    client: Any
    ttl_seconds: int = CACHE_TTL_SECONDS
    reads: list[str] = field(default_factory=list)
    writes: list[str] = field(default_factory=list)

    def get(self, key: str) -> Any | None:
        self.reads.append(key)
        raw = self.client.get(key)
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return json.loads(raw)

    def set(self, key: str, value: Any) -> None:
        self.writes.append(key)
        self.client.set(key, json.dumps(value, ensure_ascii=False), ex=self.ttl_seconds)

    def raw(self, key: str) -> Any | None:
        """Read a key without recording it as a cache hit."""
        raw = self.client.get(key)
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return json.loads(raw)

    def keys(self, pattern: str = "dash:*") -> list[str]:
        found = self.client.keys(pattern)
        return sorted(key.decode("utf-8") if isinstance(key, bytes) else key for key in found)

    def clear(self) -> None:
        for key in self.keys():
            self.client.delete(key)
        self.reads.clear()
        self.writes.clear()


def build_cache(client: Any, ttl_seconds: int = CACHE_TTL_SECONDS) -> DashCache:
    return DashCache(client=client, ttl_seconds=ttl_seconds)

"""Memory pool implementation for reusing expensive objects."""

import logging
from collections import defaultdict, deque
from threading import RLock
from typing import Any

from tree_sitter import Parser

from chunker.interfaces.performance import MemoryPool as MemoryPoolInterface
from chunker.parser import get_parser

logger = logging.getLogger(__name__)

_BUFFER_SIZE = 1024 * 1024


class MemoryPool(MemoryPoolInterface):
    """Pool for reusing expensive objects like parsers and AST nodes.

    This implementation provides thread-safe object pooling with
    automatic cleanup of unused resources.
    """

    def __init__(self, max_pool_size: int = 50):
        """Initialize memory pool.

        Args:
            max_pool_size: Maximum number of objects per type to pool
        """
        self._pools: dict[str, deque[Any]] = defaultdict(deque)
        # Keyed by id(): buffers and lists are not hashable, and two empty lists
        # are equal but not the same resource.
        self._in_use: dict[str, dict[int, Any]] = defaultdict(dict)
        self._max_size = max_pool_size
        self._lock = RLock()
        self._stats = defaultdict(
            lambda: {"acquired": 0, "released": 0, "created": 0},
        )
        logger.info(
            "Initialized MemoryPool with max size %s per type",
            max_pool_size,
        )

    def acquire(self, resource_type: str) -> Any:
        """Acquire a resource from the pool.

        Args:
            resource_type: Type of resource needed (e.g., 'parser:python')

        Returns:
            Resource instance
        """
        # Tree-sitter parsers must never be shared across threads. Hand back the
        # calling thread's own parser (IF-0-PARSER-1 thread-local) rather than a
        # cross-thread pooled instance.
        if resource_type.startswith("parser:"):
            language = resource_type.split(":", 1)[1]
            parser = get_parser(language)
            with self._lock:
                self._stats[resource_type]["acquired"] += 1
            return parser
        with self._lock:
            pool = self._pools[resource_type]
            if pool:
                resource = pool.popleft()
                self._stats[resource_type]["acquired"] += 1
                logger.debug(
                    "Acquired %s from pool (pool size: %d)",
                    resource_type,
                    len(pool),
                )
            else:
                resource = self._create_resource(resource_type)
                self._stats[resource_type]["created"] += 1
                self._stats[resource_type]["acquired"] += 1
                logger.debug(
                    "Created new %s (no pooled instances)",
                    resource_type,
                )
            self._in_use[resource_type][id(resource)] = resource
            return resource

    def release(self, resource: Any) -> None:
        """Return a resource to the pool.

        Args:
            resource: Resource to return
        """
        # Thread-owned parsers are never returned to a shared pool.
        if isinstance(resource, Parser):
            return
        resource_type = self._get_resource_type(resource)
        with self._lock:
            self._in_use[resource_type].pop(id(resource), None)
            pool = self._pools[resource_type]
            if any(pooled is resource for pooled in pool):
                logger.debug("%s is already in the pool", resource_type)
            elif isinstance(resource, bytearray) and len(resource) != _BUFFER_SIZE:
                logger.debug("Discarding a byte buffer whose size was changed")
            elif len(pool) < self._max_size:
                self._reset_resource(resource)
                pool.append(resource)
                self._stats[resource_type]["released"] += 1
                logger.debug(
                    "Released %s to pool (pool size: %d)",
                    resource_type,
                    len(pool),
                )
            else:
                logger.debug(
                    "Pool full for %s, discarding resource",
                    resource_type,
                )

    def size(self, resource_type: str) -> int:
        """Get current pool size for a resource type."""
        with self._lock:
            return len(self._pools[resource_type])

    def clear(self, resource_type: str | None = None) -> None:
        """Clear pooled resources."""
        with self._lock:
            if resource_type:
                if resource_type in self._pools:
                    count = len(self._pools[resource_type])
                    self._pools[resource_type].clear()
                    logger.info(
                        "Cleared %s pooled %s resources",
                        count,
                        resource_type,
                    )
            else:
                total = sum(len(pool) for pool in self._pools.values())
                self._pools.clear()
                self._in_use.clear()
                self._stats.clear()
                logger.info(
                    "Cleared all %s pooled resources",
                    total,
                )

    def get_stats(self) -> dict[str, dict[str, int]]:
        """Get pool statistics.

        Parsers belong to their thread: the pool counts how often they are
        acquired, and how often they are released with ``release_parser()``, but
        ``created``, ``pooled`` and ``in_use`` are 0.
        """
        with self._lock:
            return {
                resource_type: {
                    "pooled": len(self._pools.get(resource_type, ())),
                    "in_use": len(self._in_use.get(resource_type, ())),
                    "acquired": self._stats[resource_type]["acquired"],
                    "released": self._stats[resource_type]["released"],
                    "created": self._stats[resource_type]["created"],
                }
                for resource_type in [
                    *self._pools,
                    *(name for name in self._stats if name not in self._pools),
                ]
            }

    @classmethod
    def _create_resource(cls, resource_type: str) -> Any:
        """Create a new resource based on type."""
        if resource_type.startswith("parser:"):
            language = resource_type.split(":", 1)[1]
            return get_parser(language)
        if resource_type == "byte_buffer":
            return bytearray(_BUFFER_SIZE)
        if resource_type == "chunk_list":
            return []
        raise ValueError(f"Unknown resource type: {resource_type}")

    @staticmethod
    def _get_resource_type(resource: Any) -> str:
        """Determine the type of a resource."""
        if isinstance(resource, Parser):
            return "parser:unknown"
        if isinstance(resource, bytearray):
            return "byte_buffer"
        if isinstance(resource, list):
            return "chunk_list"
        return "unknown"

    @staticmethod
    def _reset_resource(resource: Any) -> None:
        """Reset a resource before returning to pool."""
        if isinstance(resource, list):
            resource.clear()
        elif isinstance(resource, bytearray):
            resource[:] = bytes(len(resource))

    def acquire_parser(self, language: str) -> Parser:
        """Acquire a parser for a specific language."""
        return self.acquire(f"parser:{language}")

    def release_parser(self, parser: Parser, language: str) -> None:
        """Accept a parser release without pooling it.

        Parsers are thread-owned (IF-0-PARSER-1 thread-local) and must never be
        returned to a cross-thread pool, so this only records the stat.
        """
        with self._lock:
            self._stats[f"parser:{language}"]["released"] += 1

    def warm_up(self, resource_type: str, count: int) -> None:
        """Pre-create resources for the pool."""
        if resource_type.startswith("parser:"):
            # Parsers are thread-local (IF-0-PARSER-1); a shared warm pool would
            # hand one thread's parser to another, so warm-up is a no-op here.
            logger.debug(
                "Skipping warm-up for thread-local parser resource %s",
                resource_type,
            )
            return
        with self._lock:
            pool = self._pools[resource_type]
            current_size = len(pool)
            to_create = min(count, self._max_size - current_size)
            for _ in range(to_create):
                resource = self._create_resource(resource_type)
                pool.append(resource)
                self._stats[resource_type]["created"] += 1
            logger.info(
                "Warmed up %s %s resources",
                to_create,
                resource_type,
            )

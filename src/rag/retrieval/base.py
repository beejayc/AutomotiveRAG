"""Pluggable retriever protocol and registry (v1 Qdrant/vPIC + Phase 2 Graph hook)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from rag.schemas import EvidenceItem, SubQuery


@runtime_checkable
class RetrieverAdapter(Protocol):
    """Unified interface for all retrieval datasources (Qdrant, vPIC, Phase 2 Graph)."""

    datasource_name: str

    async def retrieve(self, sub_query: SubQuery) -> list[EvidenceItem]: ...


class RetrieverRegistry:
    """Registry mapping ``SubQuery.datasource`` names to :class:`RetrieverAdapter` instances."""

    def __init__(self) -> None:
        self._adapters: dict[str, RetrieverAdapter] = {}

    def register(self, adapter: RetrieverAdapter) -> None:
        """Register a retriever adapter by its ``datasource_name``."""
        name = adapter.datasource_name.strip()
        if not name:
            raise ValueError("RetrieverAdapter.datasource_name must be non-empty.")
        self._adapters[name] = adapter

    def get(self, name: str) -> RetrieverAdapter:
        """Return the registered adapter for ``name``, raising ``KeyError`` if absent."""
        if name not in self._adapters:
            available = ", ".join(sorted(self._adapters.keys())) or "(none)"
            raise KeyError(
                f"No retriever registered for datasource={name!r}. "
                f"Available datasources: {available}"
            )
        return self._adapters[name]

    def has(self, name: str) -> bool:
        """Return True if an adapter is registered under ``name``."""
        return name in self._adapters

    def available_datasources(self) -> list[str]:
        """Return a sorted list of all registered datasource names."""
        return sorted(self._adapters.keys())

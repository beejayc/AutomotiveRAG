"""Non-PII product analytics repository (Async PostgreSQL + In-Memory fallback).

Persists anonymized turn metrics into the ``usage_events`` table for the
``/admin`` dashboard without ever storing raw user queries, names, emails,
phone numbers, or 17-character VINs.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from rag.schemas import (
    ChatResponse,
    MetricsSummaryResponse,
    TopVehicleStat,
)

USAGE_EVENTS_SCHEMA_SQL: str = """
CREATE TABLE IF NOT EXISTS usage_events (
    id BIGSERIAL PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    session_id TEXT NOT NULL,
    turn_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    intent_label TEXT NOT NULL,
    vehicle_make TEXT,
    vehicle_model TEXT,
    vehicle_year INTEGER,
    vin_decoded BOOLEAN NOT NULL DEFAULT FALSE,
    urgent_advisory_type TEXT,
    grader_retries INTEGER NOT NULL DEFAULT 0,
    pii_redactions_count INTEGER NOT NULL DEFAULT 0,
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    helpful BOOLEAN,
    citation_clicks INTEGER NOT NULL DEFAULT 0,
    graph_used BOOLEAN NOT NULL DEFAULT FALSE
);
ALTER TABLE usage_events ADD COLUMN IF NOT EXISTS graph_used BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX IF NOT EXISTS idx_usage_events_created_at ON usage_events (created_at);
CREATE INDEX IF NOT EXISTS idx_usage_events_turn_id ON usage_events (turn_id);
"""


class UsageEvent(BaseModel):
    """Single non-PII analytics record persisted per completed chat turn.

    Attributes:
        session_id: Conversation session identifier.
        turn_id: Unique identifier for the chat turn.
        status: Final ``ResponseStatus`` (e.g., ``answered``, ``direct_followup``).
        intent_label: Classified ``IntentLabel`` for the turn.
        vehicle_make: Canonical OEM make, if resolved.
        vehicle_model: Canonical vehicle model, if resolved.
        vehicle_year: Model year, if resolved.
        vin_decoded: Whether the turn involved a vPIC VIN decode.
        urgent_advisory_type: ``DO_NOT_DRIVE`` or ``PARK_OUTSIDE`` if triggered.
        grader_retries: Number of ``context_grader -> query_planner`` retries.
        pii_redactions_count: Number of Presidio PII entities redacted.
        latency_ms: Total end-to-end turn latency in milliseconds.
        helpful: Optional user thumbs-up/down rating.
        citation_clicks: Count of citation link clicks recorded for this turn.
        created_at: UTC timestamp when the turn completed.
    """

    session_id: str
    turn_id: str
    status: str
    intent_label: str
    vehicle_make: str | None = None
    vehicle_model: str | None = None
    vehicle_year: int | None = None
    vin_decoded: bool = False
    urgent_advisory_type: str | None = None
    grader_retries: int = Field(default=0, ge=0)
    pii_redactions_count: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    helpful: bool | None = None
    citation_clicks: int = Field(default=0, ge=0)
    graph_used: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def usage_event_from_chat_response(response: ChatResponse) -> UsageEvent:
    """Build a non-PII ``UsageEvent`` from a finalized ``ChatResponse``.

    Args:
        response: Completed ``ChatResponse`` returned by ``persist_state_node``.

    Returns:
        An anonymized ``UsageEvent`` suitable for persistence in ``usage_events``.
    """
    vc = response.vehicle_context
    urgent_type: str | None = None
    if response.urgent_advisories:
        types = {a.advisory_type for a in response.urgent_advisories}
        urgent_type = "DO_NOT_DRIVE" if "DO_NOT_DRIVE" in types else "PARK_OUTSIDE"

    trace = response.execution_trace
    graph_used = bool(
        (trace is not None and "knowledge_graph" in trace.datasources_queried)
        or response.graph_relationships
    )
    return UsageEvent(
        session_id=response.session_id,
        turn_id=response.turn_id,
        status=response.status,
        intent_label=response.guardrails.intent_label,
        vehicle_make=vc.make if vc else None,
        vehicle_model=vc.model if vc else None,
        vehicle_year=vc.year if vc else None,
        vin_decoded=vc.vin_decoded if vc else False,
        urgent_advisory_type=urgent_type,
        grader_retries=trace.grader_retries if trace else 0,
        pii_redactions_count=response.guardrails.pii_redactions_applied,
        latency_ms=trace.latency_ms if trace else 0.0,
        graph_used=graph_used,
    )


@runtime_checkable
class UsageRepo(Protocol):
    """Async repository interface for ``usage_events`` persistence & analytics."""

    async def init_schema(self) -> None:
        """Create the ``usage_events`` table and indexes if they do not exist."""
        ...

    async def log_event(self, event: UsageEvent) -> None:
        """Insert or upsert a completed turn's anonymized analytics event."""
        ...

    async def record_feedback(self, turn_id: str, helpful: bool) -> bool:
        """Record user helpfulness feedback for ``turn_id``."""
        ...

    async def increment_citation_click(self, turn_id: str) -> bool:
        """Increment the citation click counter for ``turn_id``."""
        ...

    async def get_metrics_summary(self, days: int = 7) -> MetricsSummaryResponse:
        """Aggregate usage and safety compliance KPIs over the last ``days``."""
        ...

    async def ping(self) -> bool:
        """Return ``True`` if the underlying storage backend is healthy."""
        ...

    async def close(self) -> None:
        """Release any open connection pool resources."""
        ...


class InMemoryUsageRepo:
    """In-memory ``UsageRepo`` implementation for offline unit tests and local dev.

    Stores ``UsageEvent`` objects in a dictionary keyed by ``turn_id`` and
    computes all ``MetricsSummaryResponse`` KPIs identically to Postgres.
    """

    def __init__(self) -> None:
        """Initialize an empty in-memory event store."""
        self._events: dict[str, UsageEvent] = {}

    async def init_schema(self) -> None:
        """No-op schema initialization for the in-memory store."""
        return None

    async def log_event(self, event: UsageEvent) -> None:
        """Store or overwrite an event keyed by ``event.turn_id``.

        Args:
            event: Non-PII ``UsageEvent`` to store.
        """
        self._events[event.turn_id] = event.model_copy(deep=True)

    async def record_feedback(self, turn_id: str, helpful: bool) -> bool:
        """Update the ``helpful`` flag on an existing event.

        Args:
            turn_id: Turn identifier to update.
            helpful: ``True`` for thumbs up, ``False`` for thumbs down.

        Returns:
            ``True`` if ``turn_id`` existed and was updated, else ``False``.
        """
        event = self._events.get(turn_id)
        if event is None:
            return False
        event.helpful = helpful
        return True

    async def increment_citation_click(self, turn_id: str) -> bool:
        """Increment ``citation_clicks`` on an existing event.

        Args:
            turn_id: Turn identifier to update.

        Returns:
            ``True`` if ``turn_id`` existed and was updated, else ``False``.
        """
        event = self._events.get(turn_id)
        if event is None:
            return False
        event.citation_clicks += 1
        return True

    async def get_metrics_summary(self, days: int = 7) -> MetricsSummaryResponse:
        """Aggregate KPI metrics across events recorded within ``days``.

        Args:
            days: Trailing lookback window in days (minimum ``1``).

        Returns:
            Populated ``MetricsSummaryResponse`` for the ``/admin`` dashboard.
        """
        window_days = max(1, days)
        cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)
        recent = [e for e in self._events.values() if e.created_at >= cutoff]

        total = len(recent)
        if total == 0:
            return MetricsSummaryResponse(window_days=window_days)

        unique_sessions = len({e.session_id for e in recent})
        vin_lookups = sum(1 for e in recent if e.vin_decoded)
        urgent_alerts = sum(1 for e in recent if e.urgent_advisory_type is not None)
        oos_abstentions = sum(
            1 for e in recent if e.status == "abstained_out_of_scope"
        )
        total_pii = sum(e.pii_redactions_count for e in recent)
        turns_with_clicks = sum(1 for e in recent if e.citation_clicks > 0)
        graph_queries = sum(1 for e in recent if e.graph_used)
        rated = [e.helpful for e in recent if e.helpful is not None]
        helpfulness_rate = (
            round(sum(1 for h in rated if h) / len(rated), 4) if rated else None
        )
        avg_latency = round(sum(e.latency_ms for e in recent) / total, 2)

        vehicle_counts: Counter[tuple[str, str, int | None]] = Counter()
        for e in recent:
            if e.vehicle_make and e.vehicle_model:
                vehicle_counts[(e.vehicle_make, e.vehicle_model, e.vehicle_year)] += 1

        top_vehicles = [
            TopVehicleStat(make=make, model=model, year=year, query_count=count)
            for (make, model, year), count in vehicle_counts.most_common(10)
        ]

        return MetricsSummaryResponse(
            window_days=window_days,
            total_queries=total,
            unique_sessions=unique_sessions,
            vin_lookup_rate=round(vin_lookups / total, 4),
            urgent_alerts_triggered=urgent_alerts,
            out_of_scope_abstention_rate=round(oos_abstentions / total, 4),
            total_pii_redactions=total_pii,
            citation_ctr=round(turns_with_clicks / total, 4),
            helpfulness_rate=helpfulness_rate,
            avg_latency_ms=avg_latency,
            graph_query_rate=round(graph_queries / total, 4),
            top_vehicles=top_vehicles,
        )

    async def ping(self) -> bool:
        """Always returns ``True`` for the in-memory store."""
        return True

    async def close(self) -> None:
        """No-op close for the in-memory store."""
        return None


class PostgresUsageRepo:
    """Async PostgreSQL ``UsageRepo`` backed by ``psycopg_pool.AsyncConnectionPool``.

    Designed to share Railway's managed PostgreSQL instance alongside LangGraph's
    ``AsyncPostgresSaver`` checkpointer.
    """

    def __init__(self, dsn: str, *, pool: Any | None = None) -> None:
        """Initialize the repository with a Postgres DSN or pre-built pool.

        Args:
            dsn: PostgreSQL connection URI (``DATABASE_URL``).
            pool: Optional pre-configured ``AsyncConnectionPool`` (useful for
                dependency injection or tests).
        """
        self._dsn = dsn
        self._pool = pool

    async def _ensure_pool(self) -> Any:
        """Lazily create and open the ``AsyncConnectionPool`` on first use."""
        if self._pool is None:
            from psycopg_pool import AsyncConnectionPool

            self._pool = AsyncConnectionPool(
                conninfo=self._dsn,
                min_size=1,
                max_size=5,
                open=False,
            )
            await self._pool.open()
        return self._pool

    async def init_schema(self) -> None:
        """Create the ``usage_events`` table and indexes in PostgreSQL."""
        pool = await self._ensure_pool()
        async with pool.connection() as conn:
            await conn.execute(USAGE_EVENTS_SCHEMA_SQL)
            await conn.commit()

    async def log_event(self, event: UsageEvent) -> None:
        """Insert or update an anonymized ``UsageEvent`` row in ``usage_events``.

        Args:
            event: Non-PII ``UsageEvent`` to persist.
        """
        pool = await self._ensure_pool()
        sql = """
            INSERT INTO usage_events (
                created_at, session_id, turn_id, status, intent_label,
                vehicle_make, vehicle_model, vehicle_year, vin_decoded,
                urgent_advisory_type, grader_retries, pii_redactions_count,
                latency_ms, helpful, citation_clicks, graph_used
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s
            )
            ON CONFLICT (turn_id) DO UPDATE SET
                status = EXCLUDED.status,
                latency_ms = EXCLUDED.latency_ms,
                pii_redactions_count = EXCLUDED.pii_redactions_count,
                graph_used = EXCLUDED.graph_used
        """
        params = (
            event.created_at,
            event.session_id,
            event.turn_id,
            event.status,
            event.intent_label,
            event.vehicle_make,
            event.vehicle_model,
            event.vehicle_year,
            event.vin_decoded,
            event.urgent_advisory_type,
            event.grader_retries,
            event.pii_redactions_count,
            event.latency_ms,
            event.helpful,
            event.citation_clicks,
            event.graph_used,
        )
        async with pool.connection() as conn:
            await conn.execute(sql, params)
            await conn.commit()

    async def record_feedback(self, turn_id: str, helpful: bool) -> bool:
        """Persist user helpfulness feedback on ``usage_events``.

        Args:
            turn_id: Turn identifier to update.
            helpful: ``True`` for helpful, ``False`` for unhelpful.

        Returns:
            ``True`` if a matching row was updated, else ``False``.
        """
        pool = await self._ensure_pool()
        async with pool.connection() as conn:
            cur = await conn.execute(
                "UPDATE usage_events SET helpful = %s WHERE turn_id = %s",
                (helpful, turn_id),
            )
            await conn.commit()
            return bool(cur.rowcount and cur.rowcount > 0)

    async def increment_citation_click(self, turn_id: str) -> bool:
        """Atomically increment ``citation_clicks`` for ``turn_id``.

        Args:
            turn_id: Turn identifier to update.

        Returns:
            ``True`` if a matching row was updated, else ``False``.
        """
        pool = await self._ensure_pool()
        async with pool.connection() as conn:
            cur = await conn.execute(
                "UPDATE usage_events SET citation_clicks = citation_clicks + 1 WHERE turn_id = %s",
                (turn_id,),
            )
            await conn.commit()
            return bool(cur.rowcount and cur.rowcount > 0)

    async def get_metrics_summary(self, days: int = 7) -> MetricsSummaryResponse:
        """Compute aggregated KPI metrics directly in PostgreSQL over ``days``.

        Args:
            days: Trailing lookback window in days (minimum ``1``).

        Returns:
            Populated ``MetricsSummaryResponse``.
        """
        window_days = max(1, days)
        cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)
        pool = await self._ensure_pool()

        agg_sql = """
            SELECT
                COUNT(*)::INT AS total_queries,
                COUNT(DISTINCT session_id)::INT AS unique_sessions,
                COALESCE(SUM(CASE WHEN vin_decoded THEN 1 ELSE 0 END), 0)::INT AS vin_lookups,
                COALESCE(SUM(CASE WHEN urgent_advisory_type IS NOT NULL THEN 1 ELSE 0 END), 0)::INT AS urgent_alerts,
                COALESCE(SUM(CASE WHEN status = 'abstained_out_of_scope' THEN 1 ELSE 0 END), 0)::INT AS oos_abstentions,
                COALESCE(SUM(pii_redactions_count), 0)::INT AS total_pii,
                COALESCE(SUM(CASE WHEN citation_clicks > 0 THEN 1 ELSE 0 END), 0)::INT AS turns_with_clicks,
                COALESCE(SUM(CASE WHEN helpful IS TRUE THEN 1 ELSE 0 END), 0)::INT AS helpful_yes,
                COALESCE(SUM(CASE WHEN helpful IS NOT NULL THEN 1 ELSE 0 END), 0)::INT AS helpful_total,
                COALESCE(AVG(latency_ms), 0.0)::DOUBLE PRECISION AS avg_latency_ms,
                COALESCE(SUM(CASE WHEN graph_used THEN 1 ELSE 0 END), 0)::INT AS graph_queries
            FROM usage_events
            WHERE created_at >= %s
        """
        top_sql = """
            SELECT vehicle_make, vehicle_model, vehicle_year, COUNT(*)::INT AS query_count
            FROM usage_events
            WHERE created_at >= %s
              AND vehicle_make IS NOT NULL
              AND vehicle_model IS NOT NULL
            GROUP BY vehicle_make, vehicle_model, vehicle_year
            ORDER BY query_count DESC
            LIMIT 10
        """

        async with pool.connection() as conn:
            cur = await conn.execute(agg_sql, (cutoff,))
            row = await cur.fetchone()
            top_cur = await conn.execute(top_sql, (cutoff,))
            top_rows = await top_cur.fetchall()

        if not row or row[0] == 0:
            return MetricsSummaryResponse(window_days=window_days)

        (
            total,
            unique_sessions,
            vin_lookups,
            urgent_alerts,
            oos_abstentions,
            total_pii,
            turns_with_clicks,
            helpful_yes,
            helpful_total,
            avg_latency_ms,
            graph_queries,
        ) = row

        top_vehicles = [
            TopVehicleStat(
                make=r[0],
                model=r[1],
                year=r[2],
                query_count=int(r[3]),
            )
            for r in top_rows
        ]

        return MetricsSummaryResponse(
            window_days=window_days,
            total_queries=int(total),
            unique_sessions=int(unique_sessions),
            vin_lookup_rate=round(vin_lookups / total, 4),
            urgent_alerts_triggered=int(urgent_alerts),
            out_of_scope_abstention_rate=round(oos_abstentions / total, 4),
            total_pii_redactions=int(total_pii),
            citation_ctr=round(turns_with_clicks / total, 4),
            helpfulness_rate=(
                round(helpful_yes / helpful_total, 4) if helpful_total > 0 else None
            ),
            avg_latency_ms=round(float(avg_latency_ms), 2),
            graph_query_rate=round(graph_queries / total, 4),
            top_vehicles=top_vehicles,
        )

    async def ping(self) -> bool:
        """Execute ``SELECT 1`` to verify PostgreSQL connectivity."""
        try:
            pool = await self._ensure_pool()
            async with pool.connection() as conn:
                await conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    async def close(self) -> None:
        """Close the underlying ``AsyncConnectionPool`` if open."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

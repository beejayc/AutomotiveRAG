"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  Car,
  Clock,
  ExternalLink,
  KeyRound,
  Network,
  RefreshCw,
  ShieldCheck,
  ThumbsUp,
  Users,
} from "lucide-react";

import { fetchAdminMetrics } from "@/lib/api";
import type { MetricsSummaryResponse } from "@/types/rag";

const WINDOW_OPTIONS = [7, 30, 90] as const;

function formatPercent(ratio: number | null): string {
  if (ratio === null || Number.isNaN(ratio)) return "—";
  return `${(ratio * 100).toFixed(1)}%`;
}

interface KpiCardProps {
  title: string;
  value: string;
  subtitle: string;
  icon: React.ReactNode;
  accent?: "default" | "danger" | "success";
}

function KpiCard({
  title,
  value,
  subtitle,
  icon,
  accent = "default",
}: KpiCardProps) {
  const accentClasses =
    accent === "danger"
      ? "border-red-200 bg-red-50/40"
      : accent === "success"
        ? "border-emerald-200 bg-emerald-50/40"
        : "border-slate-200 bg-white";

  return (
    <div className={`rounded-2xl border p-4 shadow-xs ${accentClasses}`}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
          {title}
        </span>
        {icon}
      </div>
      <div className="mt-2 text-2xl font-bold tracking-tight text-slate-900">
        {value}
      </div>
      <p className="mt-1 text-xs text-slate-500">{subtitle}</p>
    </div>
  );
}

export default function AdminDashboardPage() {
  const [days, setDays] = useState<number>(7);
  const [metrics, setMetrics] = useState<MetricsSummaryResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const loadMetrics = useCallback(async (windowDays: number) => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchAdminMetrics(windowDays);
      setMetrics(data);
    } catch (err) {
      setMetrics(null);
      setError(
        err instanceof Error
          ? err.message
          : "Failed to fetch usage metrics from server proxy.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadMetrics(days);
  }, [days, loadMetrics]);

  return (
    <div className="space-y-6">
      {/* Header & Controls */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Usage & Safety Compliance Dashboard
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Non-PII product analytics aggregated from Postgres{" "}
            <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">
              usage_events
            </code>{" "}
            via server-side proxy.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1">
            {WINDOW_OPTIONS.map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => setDays(opt)}
                className={`rounded-lg px-3 py-1 text-xs font-semibold transition-colors ${
                  days === opt
                    ? "bg-blue-600 text-white"
                    : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {opt}d
              </button>
            ))}
          </div>

          <button
            type="button"
            disabled={loading}
            onClick={() => void loadMetrics(days)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Error State */}
      {error && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
        >
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
          <div>
            <div className="font-semibold">Unable to load admin metrics</div>
            <p className="mt-1 text-xs text-rose-800">{error}</p>
            <p className="mt-2 text-xs text-rose-700">
              Ensure the FastAPI backend is running and{" "}
              <code className="rounded bg-rose-100 px-1 py-0.5">
                ADMIN_METRICS_TOKEN
              </code>{" "}
              is configured identically in both backend{" "}
              <code className="rounded bg-rose-100 px-1 py-0.5">.env</code> and{" "}
              <code className="rounded bg-rose-100 px-1 py-0.5">
                frontend/.env.local
              </code>
              .
            </p>
          </div>
        </div>
      )}

      {/* Loading Skeleton */}
      {loading && !metrics && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 9 }).map((_, idx) => (
            <div
              key={idx}
              className="h-28 animate-pulse rounded-2xl border border-slate-200 bg-white p-4"
            />
          ))}
        </div>
      )}

      {/* KPI Grid */}
      {metrics && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <KpiCard
              title="Total Queries"
              value={metrics.total_queries.toLocaleString()}
              subtitle={`Last ${metrics.window_days} days`}
              icon={<Activity className="h-4 w-4 text-blue-600" />}
            />
            <KpiCard
              title="Unique Sessions"
              value={metrics.unique_sessions.toLocaleString()}
              subtitle="Distinct conversational threads"
              icon={<Users className="h-4 w-4 text-indigo-600" />}
            />
            <KpiCard
              title="VIN Lookup Rate"
              value={formatPercent(metrics.vin_lookup_rate)}
              subtitle="Queries with vPIC VIN decoding"
              icon={<KeyRound className="h-4 w-4 text-sky-600" />}
            />
            <KpiCard
              title="Urgent Alerts"
              value={metrics.urgent_alerts_triggered.toLocaleString()}
              subtitle="DO_NOT_DRIVE / PARK_OUTSIDE"
              icon={<AlertOctagon className="h-4 w-4 text-red-600" />}
              accent={metrics.urgent_alerts_triggered > 0 ? "danger" : "default"}
            />
            <KpiCard
              title="Abstention Rate"
              value={formatPercent(metrics.out_of_scope_abstention_rate)}
              subtitle="Out-of-scope or no-evidence turns"
              icon={<AlertTriangle className="h-4 w-4 text-amber-600" />}
            />
            <KpiCard
              title="PII Redactions"
              value={metrics.total_pii_redactions.toLocaleString()}
              subtitle="Scrubbed by local Presidio"
              icon={<ShieldCheck className="h-4 w-4 text-emerald-600" />}
              accent="success"
            />
            <KpiCard
              title="Citation CTR"
              value={formatPercent(metrics.citation_ctr)}
              subtitle="Turns with official source clicks"
              icon={<ExternalLink className="h-4 w-4 text-blue-600" />}
            />
            <KpiCard
              title="Helpfulness %"
              value={formatPercent(metrics.helpfulness_rate)}
              subtitle={`Avg latency: ${Math.round(metrics.avg_latency_ms)} ms`}
              icon={<ThumbsUp className="h-4 w-4 text-emerald-600" />}
            />
            <KpiCard
              title="GraphRAG Usage Rate"
              value={formatPercent(metrics.graph_query_rate)}
              subtitle="Turns querying Neo4j Knowledge Graph"
              icon={<Network className="h-4 w-4 text-violet-600" />}
            />
          </div>

          {/* Latency & Top Queried Vehicles Table */}
          <div className="rounded-2xl border border-slate-200 bg-white shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-4">
              <div className="flex items-center gap-2">
                <Car className="h-4 w-4 text-blue-600" />
                <h2 className="text-sm font-semibold text-slate-900">
                  Top Queried Vehicles (Last {metrics.window_days} Days)
                </h2>
              </div>
              <div className="inline-flex items-center gap-1.5 text-xs text-slate-500">
                <Clock className="h-3.5 w-3.5" />
                Avg Latency: {metrics.avg_latency_ms.toFixed(1)} ms
              </div>
            </div>

            {metrics.top_vehicles.length === 0 ? (
              <div className="px-5 py-8 text-center text-sm text-slate-500">
                No vehicle queries recorded in this lookback window yet.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-100 bg-slate-50/70 text-xs uppercase tracking-wider text-slate-500">
                    <tr>
                      <th className="px-5 py-3 font-semibold">Make</th>
                      <th className="px-5 py-3 font-semibold">Model</th>
                      <th className="px-5 py-3 font-semibold">Model Year</th>
                      <th className="px-5 py-3 text-right font-semibold">
                        Queries
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-slate-700">
                    {metrics.top_vehicles.map((v, idx) => (
                      <tr
                        key={`${v.make}-${v.model}-${v.year ?? "any"}-${idx}`}
                        className="hover:bg-slate-50/60"
                      >
                        <td className="px-5 py-3 font-medium text-slate-900">
                          {v.make}
                        </td>
                        <td className="px-5 py-3">{v.model}</td>
                        <td className="px-5 py-3 font-mono text-xs">
                          {v.year ?? "—"}
                        </td>
                        <td className="px-5 py-3 text-right font-semibold text-slate-900">
                          {v.query_count.toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

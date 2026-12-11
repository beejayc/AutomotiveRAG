"use client";

import { useState } from "react";
import {
  AlertTriangle,
  Award,
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  FileText,
  GitBranch,
  Info,
  Printer,
  ShieldAlert,
  ShieldCheck,
  Star,
  Wrench,
} from "lucide-react";

import { UrgentBanner } from "@/components/UrgentBanner";
import type {
  RiskTier,
  VehicleCompareResponse,
  VehicleSafetyProfile,
} from "@/types/rag";

function formatLabel(v: VehicleSafetyProfile): string {
  const titleCase = (s: string) =>
    s
      .split(" ")
      .map((w) => (w ? w[0].toUpperCase() + w.slice(1).toLowerCase() : ""))
      .join(" ");
  return `${v.year} ${titleCase(v.make)} ${titleCase(v.model)}`;
}

function riskBadgeStyles(tier: RiskTier): string {
  switch (tier) {
    case "Low":
      return "border-emerald-200 bg-emerald-50 text-emerald-800";
    case "Moderate":
      return "border-amber-200 bg-amber-50 text-amber-800";
    case "Elevated":
      return "border-orange-200 bg-orange-50 text-orange-800";
    case "High":
      return "border-red-200 bg-red-50 text-red-800";
  }
}

function scoreColorClass(score: number): string {
  if (score >= 80) return "text-emerald-600";
  if (score >= 60) return "text-amber-600";
  if (score >= 40) return "text-orange-600";
  return "text-red-600";
}

function scoreStrokeColor(score: number): string {
  if (score >= 80) return "#059669";
  if (score >= 60) return "#d97706";
  if (score >= 40) return "#ea580c";
  return "#dc2626";
}

function ScoreGauge({ score }: { score: number }) {
  const radius = 34;
  const circumference = 2 * Math.PI * radius;
  const clamped = Math.max(0, Math.min(100, score));
  const offset = circumference - (clamped / 100) * circumference;

  return (
    <div className="relative flex h-20 w-20 shrink-0 items-center justify-center">
      <svg className="h-20 w-20 -rotate-90" viewBox="0 0 80 80">
        <circle
          cx="40"
          cy="40"
          r={radius}
          fill="none"
          stroke="#e2e8f0"
          strokeWidth="7"
        />
        <circle
          cx="40"
          cy="40"
          r={radius}
          fill="none"
          stroke={scoreStrokeColor(clamped)}
          strokeWidth="7"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
        />
      </svg>
      <div className="absolute flex flex-col items-center">
        <span className={`text-lg font-extrabold leading-none ${scoreColorClass(clamped)}`}>
          {clamped}
        </span>
        <span className="text-[10px] font-medium text-slate-400">/ 100</span>
      </div>
    </div>
  );
}

function StarRatingRow({
  rating,
  size = "sm",
}: {
  rating: number | null | undefined;
  size?: "sm" | "md";
}) {
  if (rating === null || rating === undefined) {
    return <span className="text-[11px] font-medium text-slate-400">Not Rated</span>;
  }
  const iconClass = size === "md" ? "h-4 w-4" : "h-3.5 w-3.5";
  return (
    <span
      className="inline-flex items-center gap-0.5"
      aria-label={`${rating} out of 5 stars`}
    >
      {[1, 2, 3, 4, 5].map((n) => (
        <Star
          key={n}
          className={`${iconClass} ${
            n <= rating
              ? "fill-amber-400 text-amber-500"
              : "fill-slate-100 text-slate-300"
          }`}
        />
      ))}
      <span className="ml-1 font-mono text-[11px] font-semibold text-slate-700">
        {rating}/5
      </span>
    </span>
  );
}

interface ComparisonScorecardProps {
  data: VehicleCompareResponse;
}

export function ComparisonScorecard({ data }: ComparisonScorecardProps) {
  const [copiedMd, setCopiedMd] = useState(false);

  const handleDownloadMarkdown = () => {
    const slug = data.vehicles
      .map((v) => `${v.year}-${v.make}-${v.model}`.toLowerCase().replace(/[^a-z0-9]+/g, "-"))
      .join("-vs-");
    const prefix = data.vehicles.length === 1 ? "safety-score-report" : "safety-comparison";
    const filename = `${prefix}-${slug}.md`;
    const blob = new Blob([data.markdown_report], {
      type: "text/markdown;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const handleCopyMarkdown = async () => {
    try {
      await navigator.clipboard.writeText(data.markdown_report);
      setCopiedMd(true);
      setTimeout(() => setCopiedMd(false), 2000);
    } catch {
      // Clipboard API unavailable in non-secure context; fallback to download
      handleDownloadMarkdown();
    }
  };

  const handleExportPdf = () => {
    window.print();
  };

  const vehicles = data.vehicles;
  const isSingle = vehicles.length === 1;
  const gridColsClass = isSingle ? "grid-cols-1" : "grid-cols-1 md:grid-cols-2";
  const bothFound = vehicles.length >= 2 && vehicles.every((v) => v.found_in_graph);

  const isBestLower = (vals: number[], idx: number): boolean => {
    if (!bothFound || vals.length < 2) return false;
    const minVal = Math.min(...vals);
    const minCount = vals.filter((x) => x === minVal).length;
    return minCount === 1 && vals[idx] === minVal;
  };

  const isBestHigher = (vals: number[], idx: number): boolean => {
    if (!bothFound || vals.length < 2) return false;
    const maxVal = Math.max(...vals);
    const maxCount = vals.filter((x) => x === maxVal).length;
    return maxCount === 1 && vals[idx] === maxVal;
  };

  const fmtStars = (val: number | null | undefined): string =>
    val !== null && val !== undefined ? `${val} / 5 ★` : "Not Rated";

  const metricRows: Array<{
    label: string;
    sublabel?: string;
    values: string[];
    winnerIdx: number | null;
  }> = [
    {
      label: "NHTSA 5-Star Overall",
      sublabel: "Proactive NCAP crashworthiness",
      values: vehicles.map((v) => fmtStars(v.ncap_rating?.overall_rating)),
      winnerIdx: (() => {
        if (!bothFound) return null;
        if (!vehicles.every((v) => v.ncap_rating?.overall_rating != null)) return null;
        const nums = vehicles.map((v) => v.ncap_rating?.overall_rating ?? 0);
        const idx = nums.findIndex((_, i) => isBestHigher(nums, i));
        return idx >= 0 ? idx : null;
      })(),
    },
    {
      label: "NCAP Frontal / Side / Rollover",
      sublabel: "Official NHTSA crash test sub-ratings",
      values: vehicles.map((v) =>
        v.ncap_rating
          ? `${v.ncap_rating.front_crash_rating ?? "—"}★ · ${v.ncap_rating.side_crash_rating ?? "—"}★ · ${v.ncap_rating.rollover_rating ?? "—"}★`
          : "Not Rated",
      ),
      winnerIdx: null,
    },
    {
      label: "Safety Score",
      sublabel: "0–100 deterministic graph index",
      values: vehicles.map((v) => (v.found_in_graph ? `${v.safety_score} / 100` : "N/A")),
      winnerIdx: (() => {
        const nums = vehicles.map((v) => v.safety_score);
        const idx = nums.findIndex((_, i) => isBestHigher(nums, i));
        return idx >= 0 ? idx : null;
      })(),
    },
    {
      label: "Official NHTSA Recalls",
      sublabel: "Official Safety Records",
      values: vehicles.map((v) => String(v.recall_count)),
      winnerIdx: (() => {
        const nums = vehicles.map((v) => v.recall_count);
        const idx = nums.findIndex((_, i) => isBestLower(nums, i));
        return idx >= 0 ? idx : null;
      })(),
    },
    {
      label: "Urgent Advisories",
      sublabel: "Do Not Drive / Park Outside",
      values: vehicles.map(
        (v) =>
          `${v.urgent_advisory_count} (${v.do_not_drive_count} DND · ${v.park_outside_count} PO)`,
      ),
      winnerIdx: (() => {
        const nums = vehicles.map((v) => v.urgent_advisory_count);
        const idx = nums.findIndex((_, i) => isBestLower(nums, i));
        return idx >= 0 ? idx : null;
      })(),
    },
    {
      label: "ODI Investigations",
      sublabel: "Open / Total NHTSA probes",
      values: vehicles.map(
        (v) => `${v.open_investigation_count} open / ${v.investigation_count} total`,
      ),
      winnerIdx: (() => {
        const nums = vehicles.map((v) => v.open_investigation_count * 100 + v.investigation_count);
        const idx = nums.findIndex((_, i) => isBestLower(nums, i));
        return idx >= 0 ? idx : null;
      })(),
    },
    {
      label: "Manufacturer TSBs",
      sublabel: "Dealer service bulletins",
      values: vehicles.map((v) => v.tsb_count.toLocaleString()),
      winnerIdx: (() => {
        const nums = vehicles.map((v) => v.tsb_count);
        const idx = nums.findIndex((_, i) => isBestLower(nums, i));
        return idx >= 0 ? idx : null;
      })(),
    },
    {
      label: "Owner Complaints",
      sublabel: "Unverified (HAS_DEFECT_STATS)",
      values: vehicles.map((v) => v.total_complaints.toLocaleString()),
      winnerIdx: (() => {
        const nums = vehicles.map((v) => v.total_complaints);
        const idx = nums.findIndex((_, i) => isBestLower(nums, i));
        return idx >= 0 ? idx : null;
      })(),
    },
    {
      label: "Reported Crashes / Fires",
      sublabel: "Unverified owner reports",
      values: vehicles.map(
        (v) => `${v.total_crashes.toLocaleString()} crashes · ${v.total_fires.toLocaleString()} fires`,
      ),
      winnerIdx: (() => {
        const nums = vehicles.map((v) => v.total_fires * 10 + v.total_crashes);
        const idx = nums.findIndex((_, i) => isBestLower(nums, i));
        return idx >= 0 ? idx : null;
      })(),
    },
    {
      label: "Reported Injuries / Deaths",
      sublabel: "Unverified owner reports",
      values: vehicles.map(
        (v) => `${v.total_injuries.toLocaleString()} injuries · ${v.total_deaths.toLocaleString()} deaths`,
      ),
      winnerIdx: (() => {
        const nums = vehicles.map((v) => v.total_deaths * 100 + v.total_injuries);
        const idx = nums.findIndex((_, i) => isBestLower(nums, i));
        return idx >= 0 ? idx : null;
      })(),
    },
    {
      label: "Shared-Powertrain Sibling Exposure",
      sublabel: "SHARES_POWERTRAIN_WITH peers",
      values: vehicles.map(
        (v) =>
          `${v.shared_powertrain_recall_count} sibling recalls (${v.shared_powertrain_peer_count} peers)`,
      ),
      winnerIdx: (() => {
        const nums = vehicles.map((v) => v.shared_powertrain_recall_count);
        const idx = nums.findIndex((_, i) => isBestLower(nums, i));
        return idx >= 0 ? idx : null;
      })(),
    },
  ];

  return (
    <div className="space-y-6" data-testid="comparison-scorecard">
      {/* Print-only Report Header */}
      <div className="hidden border-b border-slate-300 pb-3 print:block">
        <div className="text-xs font-semibold uppercase tracking-wider text-blue-700">
          {isSingle
            ? "AutoSafety Intelligence — Car Safety Score Report"
            : "AutoSafety Intelligence — Side by Side Car Safety Comparison"}
        </div>
        <h1 className="mt-1 text-xl font-bold text-slate-900">
          {vehicles.map(formatLabel).join(" vs. ")}
        </h1>
        <div className="mt-1 text-xs text-slate-500">
          Generated {data.compared_at} · NHTSA Data As Of {data.data_as_of}
        </div>
      </div>

      {/* Verdict & Export Action Bar */}
      <section className="print-avoid-break rounded-2xl border border-blue-200 bg-gradient-to-br from-blue-50/80 via-white to-slate-50 p-5 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-2xl space-y-1.5">
            <div className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-blue-700">
              <ShieldCheck className="h-4 w-4" />
              Executive Safety Verdict
            </div>
            <p className="text-sm font-medium leading-relaxed text-slate-900">
              {data.verdict_summary}
            </p>
            <div className="text-[11px] text-slate-500">
              Data as of {data.data_as_of} · Compared {data.compared_at}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 print:hidden">
            <button
              type="button"
              onClick={handleExportPdf}
              className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition-colors hover:bg-slate-800"
            >
              <Printer className="h-3.5 w-3.5" />
              Export PDF
            </button>
            <button
              type="button"
              onClick={handleDownloadMarkdown}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 shadow-xs transition-colors hover:bg-slate-50"
            >
              <Download className="h-3.5 w-3.5" />
              Export Markdown
            </button>
            <button
              type="button"
              onClick={() => void handleCopyMarkdown()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-50"
              title="Copy Markdown report to clipboard"
            >
              {copiedMd ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-600" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" />
                  Copy MD
                </>
              )}
            </button>
          </div>
        </div>
      </section>

      {/* Side-by-Side Vehicle Score Cards */}
      <section className={`grid gap-4 ${gridColsClass}`}>
        {vehicles.map((v) => {
          const isRecommended =
            !isSingle &&
            data.recommended_vehicle_key !== null &&
            data.recommended_vehicle_key === v.vehicle_key;
          return (
            <div
              key={v.vehicle_key}
              className={`print-avoid-break rounded-2xl border bg-white p-5 shadow-xs ${
                isRecommended
                  ? "border-emerald-300 ring-1 ring-emerald-200"
                  : "border-slate-200"
              }`}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-lg font-bold tracking-tight text-slate-900">
                      {formatLabel(v)}
                    </h2>
                    {isRecommended && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
                        <Award className="h-3 w-3" />
                        Safer Profile
                      </span>
                    )}
                  </div>
                  <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                    {v.vehicle_key}
                  </div>

                  {v.found_in_graph ? (
                    <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                      <span
                        className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${riskBadgeStyles(v.risk_tier)}`}
                      >
                        {v.risk_tier} Risk
                      </span>
                      {v.is_ev_available && (
                        <span className="rounded-full bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700 ring-1 ring-sky-200">
                          EV Available
                        </span>
                      )}
                      {v.mpg_comb_min && v.mpg_comb_max && (
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                          {v.mpg_comb_min === v.mpg_comb_max
                            ? `${v.mpg_comb_min} MPG`
                            : `${v.mpg_comb_min}–${v.mpg_comb_max} MPG`}
                        </span>
                      )}
                    </div>
                  ) : (
                    <div className="mt-2 inline-flex items-center gap-1.5 rounded-lg bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      Not found in Knowledge Graph
                    </div>
                  )}
                </div>

                {v.found_in_graph && <ScoreGauge score={v.safety_score} />}
              </div>

              {/* Quick Urgent Status */}
              {v.found_in_graph && (
                <div className="mt-4 border-t border-slate-100 pt-3">
                  {v.urgent_advisories.length > 0 ? (
                    <UrgentBanner advisories={v.urgent_advisories} />
                  ) : (
                    <div className="flex items-center gap-2 rounded-lg bg-emerald-50/70 px-3 py-2 text-xs font-medium text-emerald-800">
                      <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                      No active Do Not Drive or Park Outside advisories
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </section>

      {/* Official NHTSA 5-Star NCAP Crashworthiness */}
      <section className="space-y-3" data-testid="ncap-crashworthiness-section">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Star className="h-4 w-4 fill-amber-400 text-amber-500" />
            <h3 className="text-sm font-bold text-slate-900">
              NHTSA 5-Star Crashworthiness Ratings (NCAP)
            </h3>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-[11px] font-semibold text-blue-800">
            Proactive Crash Test Data · api.nhtsa.gov
          </span>
        </div>

        <div className={`grid gap-4 ${gridColsClass}`}>
          {vehicles.map((v) => {
            const ncap = v.ncap_rating;
            return (
              <div
                key={`ncap-${v.vehicle_key}`}
                className="print-avoid-break rounded-2xl border border-slate-200 bg-white p-4 shadow-xs"
              >
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-slate-900">
                      {formatLabel(v)}
                    </div>
                    {ncap?.vehicle_description && (
                      <div className="text-[11px] text-slate-500">
                        {ncap.vehicle_description}
                        {ncap.variants_evaluated > 1
                          ? ` (${ncap.variants_evaluated} trims available)`
                          : ""}
                      </div>
                    )}
                  </div>
                  {ncap?.nhtsa_url && (
                    <a
                      href={ncap.nhtsa_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-blue-700 transition-colors hover:border-blue-300 hover:bg-blue-50"
                    >
                      NHTSA Ratings
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>

                {!ncap ? (
                  <p className="rounded-lg bg-slate-50 px-3 py-2.5 text-xs text-slate-500">
                    Official NHTSA 5-Star NCAP crash test ratings are not
                    published for this model year / trim.
                  </p>
                ) : (
                  <div className="space-y-3">
                    {/* Overall 5-Star Banner */}
                    <div className="flex items-center justify-between rounded-xl border border-amber-200/80 bg-amber-50/50 px-3.5 py-2.5">
                      <span className="text-xs font-bold text-slate-900">
                        Overall Crash Rating
                      </span>
                      <StarRatingRow rating={ncap.overall_rating} size="md" />
                    </div>

                    {/* Sub-ratings grid */}
                    <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                      <div className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-xs">
                        <span className="font-medium text-slate-700">
                          Frontal Crash
                        </span>
                        <StarRatingRow rating={ncap.front_crash_rating} />
                      </div>
                      <div className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-xs">
                        <span className="font-medium text-slate-700">
                          Side Crash
                        </span>
                        <StarRatingRow rating={ncap.side_crash_rating} />
                      </div>
                      <div className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-xs">
                        <span className="font-medium text-slate-700">
                          Side Pole
                        </span>
                        <StarRatingRow rating={ncap.side_pole_crash_rating} />
                      </div>
                      <div className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-xs">
                        <span className="font-medium text-slate-700">
                          Rollover
                          {ncap.rollover_possibility_pct !== null
                            ? ` (${ncap.rollover_possibility_pct.toFixed(1)}%)`
                            : ""}
                        </span>
                        <StarRatingRow rating={ncap.rollover_rating} />
                      </div>
                    </div>

                    {/* Crash Avoidance Tech Badges */}
                    {(ncap.electronic_stability_control ||
                      ncap.forward_collision_warning ||
                      ncap.lane_departure_warning) && (
                      <div className="flex flex-wrap items-center gap-1.5 pt-1 text-[11px]">
                        {ncap.electronic_stability_control && (
                          <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 font-medium text-emerald-800">
                            ESC: {ncap.electronic_stability_control}
                          </span>
                        )}
                        {ncap.forward_collision_warning && (
                          <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 font-medium text-emerald-800">
                            FCW: {ncap.forward_collision_warning}
                          </span>
                        )}
                        {ncap.lane_departure_warning && (
                          <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 font-medium text-emerald-800">
                            LDW: {ncap.lane_departure_warning}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* Side-by-Side Metrics Scorecard Table */}
      <section className="print-avoid-break overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
        <div className="border-b border-slate-200 bg-slate-50/80 px-5 py-3.5">
          <h3 className="text-sm font-bold text-slate-900">
            {isSingle ? "Safety Scorecard" : "Side-by-Side Safety Scorecard"}
          </h3>
          <p className="text-xs text-slate-500">
            {isSingle
              ? "Structured Knowledge Graph safety metrics for the selected vehicle."
              : "Green highlights indicate the stronger (lower-risk) metric between compared vehicles."}
          </p>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-white text-slate-500">
                <th className="px-5 py-3 font-semibold">Safety Dimension</th>
                {vehicles.map((v) => (
                  <th key={v.vehicle_key} className="px-5 py-3 font-bold text-slate-900">
                    {formatLabel(v)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {metricRows.map((row) => (
                <tr key={row.label} className="hover:bg-slate-50/60">
                  <td className="px-5 py-3">
                    <div className="font-semibold text-slate-800">{row.label}</div>
                    {row.sublabel && (
                      <div className="text-[11px] text-slate-400">{row.sublabel}</div>
                    )}
                  </td>
                  {row.values.map((val, idx) => {
                    const isWinner = row.winnerIdx === idx;
                    return (
                      <td
                        key={`${row.label}-${idx}`}
                        className={`px-5 py-3 font-medium ${
                          isWinner
                            ? "bg-emerald-50/60 font-semibold text-emerald-900"
                            : "text-slate-700"
                        }`}
                      >
                        <span className="inline-flex items-center gap-1.5">
                          {val}
                          {isWinner && (
                            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                          )}
                        </span>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Category Highlights */}
      {data.highlights.length > 0 && (
        <section className="print-avoid-break rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <h3 className="text-sm font-bold text-slate-900">Key Comparison Highlights</h3>
          <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {data.highlights.map((h) => (
              <div
                key={h.category}
                className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3.5 py-2.5 text-xs"
              >
                <div className="font-semibold text-slate-900">{h.category}</div>
                <p className="mt-0.5 leading-relaxed text-slate-600">{h.summary}</p>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Top Defect Components (HAS_DEFECT_STATS — Unverified Owner Reports) */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Wrench className="h-4 w-4 text-amber-600" />
            <h3 className="text-sm font-bold text-slate-900">
              Top Reported Defect Components (HAS_DEFECT_STATS)
            </h3>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-800">
            <AlertTriangle className="h-3 w-3" />
            Unverified Owner Reports
          </span>
        </div>

        <div className={`grid gap-4 ${gridColsClass}`}>
          {vehicles.map((v) => (
            <div
              key={`defects-${v.vehicle_key}`}
              className="print-avoid-break rounded-2xl border border-slate-200 bg-white p-4 shadow-xs"
            >
              <div className="mb-3 flex items-center justify-between">
                <span className="text-xs font-bold text-slate-900">
                  {formatLabel(v)}
                </span>
                <span className="text-[11px] text-slate-500">
                  {v.total_complaints.toLocaleString()} total complaints
                </span>
              </div>

              {v.top_defect_components.length === 0 ? (
                <p className="text-xs text-slate-500">
                  No owner-reported defect statistics recorded.
                </p>
              ) : (
                <div className="space-y-2">
                  {v.top_defect_components.slice(0, 6).map((c) => (
                    <div
                      key={c.component_id}
                      className="rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-xs"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-800">
                          {c.component_name}
                        </span>
                        <span className="shrink-0 font-mono text-[11px] font-semibold text-slate-700">
                          {c.complaint_count.toLocaleString()} complaints
                        </span>
                      </div>
                      <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-slate-500">
                        <span>{c.crash_count} crashes</span>
                        <span>·</span>
                        <span className={c.fire_count > 0 ? "font-semibold text-amber-700" : ""}>
                          {c.fire_count} fires
                        </span>
                        <span>·</span>
                        <span>{c.injury_count} injuries</span>
                        {c.death_count > 0 && (
                          <>
                            <span>·</span>
                            <span className="font-semibold text-red-700">
                              {c.death_count} deaths
                            </span>
                          </>
                        )}
                        {c.avg_mileage_valid !== null && (
                          <>
                            <span>·</span>
                            <span>avg {Math.round(c.avg_mileage_valid).toLocaleString()} mi</span>
                          </>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Shared-Powertrain Sibling Risks */}
      <section className="space-y-3">
        <div className="flex items-center gap-2">
          <GitBranch className="h-4 w-4 text-indigo-600" />
          <h3 className="text-sm font-bold text-slate-900">
            Shared-Powertrain Sibling Risks (SHARES_POWERTRAIN_WITH)
          </h3>
        </div>

        <div className={`grid gap-4 ${gridColsClass}`}>
          {vehicles.map((v) => (
            <div
              key={`pt-${v.vehicle_key}`}
              className="print-avoid-break rounded-2xl border border-slate-200 bg-white p-4 shadow-xs"
            >
              <div className="mb-3 flex items-center justify-between">
                <span className="text-xs font-bold text-slate-900">
                  {formatLabel(v)}
                </span>
                <span className="text-[11px] text-slate-500">
                  {v.shared_powertrain_peer_count} sibling peers ·{" "}
                  {v.shared_powertrain_recall_count} sibling recalls
                </span>
              </div>

              {v.shared_powertrain_risks.length === 0 ? (
                <p className="text-xs text-slate-500">
                  No shared-powertrain sibling vehicles found in the Knowledge Graph.
                </p>
              ) : (
                <div className="space-y-2">
                  {v.shared_powertrain_risks.slice(0, 6).map((pt) => (
                    <div
                      key={`${pt.peer_vehicle_key}-${pt.shared_signature}`}
                      className="rounded-lg border border-indigo-100 bg-indigo-50/40 px-3 py-2 text-xs"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] font-semibold text-indigo-950">
                          {pt.peer_vehicle_key}
                        </span>
                        <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700 ring-1 ring-indigo-200">
                          {pt.peer_recall_count} recalls
                          {pt.peer_urgent_count > 0
                            ? ` (${pt.peer_urgent_count} urgent)`
                            : ""}
                        </span>
                      </div>
                      <div className="mt-1 text-[11px] text-slate-600">
                        Signature:{" "}
                        <span className="font-mono text-[10px]">
                          {pt.shared_signature}
                        </span>{" "}
                        · {pt.peer_investigation_count} investigations
                        {pt.sample_campaigns.length > 0 && (
                          <span>
                            {" "}
                            · Campaigns: {pt.sample_campaigns.join(", ")}
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Official Recalls & Investigations Details */}
      <section className="space-y-3">
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-blue-600" />
          <h3 className="text-sm font-bold text-slate-900">
            Official NHTSA Recalls &amp; ODI Investigations
          </h3>
        </div>

        <div className={`grid gap-4 ${gridColsClass}`}>
          {vehicles.map((v) => (
            <div
              key={`official-${v.vehicle_key}`}
              className="print-avoid-break rounded-2xl border border-slate-200 bg-white p-4 shadow-xs"
            >
              <div className="mb-3 flex items-center justify-between">
                <span className="text-xs font-bold text-slate-900">
                  {formatLabel(v)}
                </span>
                <span className="text-[11px] text-slate-500">
                  {v.recall_count} recalls · {v.investigation_count} investigations
                </span>
              </div>

              {/* Recalls list */}
              <div className="space-y-2">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <FileText className="h-3 w-3" />
                  Recalls ({v.recall_count})
                </div>
                {v.recalls.length === 0 ? (
                  <p className="text-xs text-slate-500">
                    No official recalls recorded.
                  </p>
                ) : (
                  <ul className="space-y-2">
                    {v.recalls.slice(0, 8).map((r) => (
                      <li
                        key={r.campaign_id}
                        className="rounded-lg border border-slate-100 bg-slate-50/70 p-2.5 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-1.5">
                          <span className="font-mono text-[11px] font-bold text-slate-900">
                            {r.campaign_id}
                          </span>
                          <div className="flex items-center gap-1.5">
                            {r.do_not_drive && (
                              <span className="rounded bg-red-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                                DND
                              </span>
                            )}
                            {r.park_outside && (
                              <span className="rounded bg-amber-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                                PARK OUTSIDE
                              </span>
                            )}
                            {r.report_date && (
                              <span className="text-[10px] text-slate-400">
                                {r.report_date}
                              </span>
                            )}
                            {r.recall_link && (
                              <a
                                href={r.recall_link}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-0.5 text-[11px] font-semibold text-blue-600 hover:underline"
                              >
                                NHTSA
                                <ExternalLink className="h-3 w-3" />
                              </a>
                            )}
                          </div>
                        </div>
                        <p className="mt-1 leading-relaxed text-slate-700">
                          {r.subject || r.defect_summary || "Official NHTSA safety recall."}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {/* Investigations list */}
              <div className="mt-4 space-y-2 border-t border-slate-100 pt-3">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  ODI Investigations ({v.investigation_count})
                </div>
                {v.investigations.length === 0 ? (
                  <p className="text-xs text-slate-500">
                    No ODI investigations recorded.
                  </p>
                ) : (
                  <ul className="space-y-1.5">
                    {v.investigations.slice(0, 6).map((inv) => (
                      <li
                        key={inv.action_number}
                        className="rounded-lg border border-slate-100 bg-slate-50/70 px-2.5 py-2 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono text-[11px] font-semibold text-slate-800">
                            {inv.action_number}
                          </span>
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              inv.status.toUpperCase() === "OPEN"
                                ? "bg-amber-100 text-amber-800"
                                : "bg-slate-200 text-slate-700"
                            }`}
                          >
                            {inv.status || "CLOSED"}
                          </span>
                        </div>
                        <p className="mt-0.5 text-[11px] text-slate-600">
                          {inv.subject || "NHTSA ODI safety investigation."}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Disclaimers */}
      {data.disclaimers.length > 0 && (
        <footer className="print-avoid-break rounded-xl border border-slate-200 bg-slate-50 p-4 text-[11px] leading-relaxed text-slate-600">
          <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-slate-700">
            <Info className="h-3.5 w-3.5 text-slate-500" />
            Important Safety Disclaimers
          </div>
          <ul className="list-disc space-y-1 pl-4">
            {data.disclaimers.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ul>
        </footer>
      )}
    </div>
  );
}

"use client";

import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle,
  Calendar,
  Car,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cpu,
  ExternalLink,
  FileWarning,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  Wrench,
} from "lucide-react";

import { recordCitationClick, submitFeedback } from "@/lib/api";
import type {
  ChatResponse,
  CitationItem,
  EvidenceItem,
  ResponseStatus,
} from "@/types/rag";
import { GraphConnectionsCard } from "./GraphConnectionsCard";
import { UrgentBanner } from "./UrgentBanner";

interface ResponseCardProps {
  response: ChatResponse;
  onSelectFollowUp?: (question: string) => void;
}

const STATUS_BADGE: Record<
  ResponseStatus,
  { label: string; className: string }
> = {
  answered: {
    label: "Verified Safety Answer",
    className: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  direct_followup: {
    label: "Follow-Up Answer",
    className: "bg-sky-50 text-sky-700 border-sky-200",
  },
  abstained_out_of_scope: {
    label: "Out of PoC Scope",
    className: "bg-slate-100 text-slate-700 border-slate-200",
  },
  abstained_no_evidence: {
    label: "No Matching Records",
    className: "bg-amber-50 text-amber-800 border-amber-200",
  },
  refused_safety: {
    label: "Safety Guardrail Refusal",
    className: "bg-rose-50 text-rose-700 border-rose-200",
  },
};

const DEFAULT_SAFETY_DISCLAIMER =
  "Informational safety summary only — not a substitute for an in-person inspection by a certified technician or authorized dealer. Always verify recall status by VIN at NHTSA.gov.";

function formatVehicleBadge(response: ChatResponse): string | null {
  const vc = response.vehicle_context;
  if (!vc) return null;
  const parts = [vc.year, vc.make, vc.model].filter(Boolean);
  if (parts.length > 0) {
    return `${parts.join(" ")}${vc.vin_decoded ? " · VIN Decoded" : ""}`;
  }
  return vc.vehicle_key;
}

interface EvidenceTierSectionProps {
  title: string;
  subtitle: string;
  items: EvidenceItem[];
  badgeClassName: string;
  icon: React.ReactNode;
  defaultOpen?: boolean;
  isUnverified?: boolean;
  onLinkClick: (sourceId: string, sourceUrl: string | null) => void;
}

function EvidenceTierSection({
  title,
  subtitle,
  items,
  badgeClassName,
  icon,
  defaultOpen = false,
  isUnverified = false,
  onLinkClick,
}: EvidenceTierSectionProps) {
  const [open, setOpen] = useState(defaultOpen);

  if (items.length === 0) {
    return null;
  }

  return (
    <div
      className={`rounded-xl border ${
        isUnverified
          ? "border-amber-200 bg-amber-50/40"
          : "border-slate-200 bg-white"
      }`}
    >
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition-colors hover:bg-slate-50/70"
        aria-expanded={open}
      >
        <div className="flex items-center gap-2.5">
          {icon}
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-slate-900">
                {title}
              </span>
              <span
                className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${badgeClassName}`}
              >
                {items.length} {items.length === 1 ? "record" : "records"}
              </span>
              {isUnverified && (
                <span className="inline-flex items-center rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                  Unverified Consumer Reports
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500">{subtitle}</p>
          </div>
        </div>
        {open ? (
          <ChevronUp className="h-4 w-4 shrink-0 text-slate-400" />
        ) : (
          <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
        )}
      </button>

      {open && (
        <div className="divide-y divide-slate-100 border-t border-slate-100 px-4 py-2">
          {items.map((item) => (
            <div key={item.point_id} className="py-3 text-xs text-slate-700">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-slate-800">
                    {item.source_id}
                  </span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-slate-600">
                    {item.doc_type}
                  </span>
                  {item.do_not_drive && (
                    <span className="rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-bold text-red-700">
                      DO NOT DRIVE
                    </span>
                  )}
                  {item.park_outside && (
                    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800">
                      PARK OUTSIDE
                    </span>
                  )}
                  {item.fire_flag && (
                    <span className="rounded bg-orange-100 px-1.5 py-0.5 text-[10px] font-semibold text-orange-800">
                      FIRE RISK
                    </span>
                  )}
                  {item.crash_flag && (
                    <span className="rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-800">
                      CRASH REPORTED
                    </span>
                  )}
                  {item.dtc_codes.slice(0, 4).map((code) => (
                    <span
                      key={code}
                      className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-700"
                    >
                      {code}
                    </span>
                  ))}
                </div>

                {item.source_url && (
                  <a
                    href={item.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    onClick={() => onLinkClick(item.source_id, item.source_url)}
                    className="inline-flex items-center gap-1 font-medium text-blue-600 hover:underline"
                  >
                    Source
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>

              <p className="mt-1.5 whitespace-pre-line leading-relaxed text-slate-700">
                {item.text}
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * Standardized conversational response card enforcing:
 * 1. Prominent ``human_summary`` lead card at the very top.
 * 2. Deterministic ``UrgentBanner`` for DO_NOT_DRIVE / PARK_OUTSIDE recalls.
 * 3. Detailed markdown explanation.
 * 4. Expandable 4-tier Source Authority sections.
 * 5. Clickable citation chips + thumbs up/down feedback.
 * 6. Follow-up suggestion pills, safety disclaimers, and ``data_as_of`` badge.
 */
export function ResponseCard({
  response,
  onSelectFollowUp,
}: ResponseCardProps) {
  const [feedbackVote, setFeedbackVote] = useState<boolean | null>(null);
  const [feedbackSaving, setFeedbackSaving] = useState(false);
  const [showTrace, setShowTrace] = useState(false);

  const statusMeta = STATUS_BADGE[response.status] ?? STATUS_BADGE.answered;
  const vehicleBadge = formatVehicleBadge(response);

  const evidence = response.evidence_by_authority;
  const hasAnyEvidence =
    evidence.official_safety.length > 0 ||
    evidence.dealer_bulletin.length > 0 ||
    evidence.diagnostic_ref.length > 0 ||
    evidence.owner_report.items.length > 0;

  const disclaimers =
    response.answer.disclaimers && response.answer.disclaimers.length > 0
      ? response.answer.disclaimers
      : [DEFAULT_SAFETY_DISCLAIMER];

  const handleCitationClick = (
    sourceId: string,
    sourceUrl: string | null,
  ): void => {
    void recordCitationClick({
      turn_id: response.turn_id,
      session_id: response.session_id,
      source_id: sourceId,
      source_url: sourceUrl,
    }).catch(() => {
      // Telemetry failure must never interrupt navigation
    });
  };

  const handleFeedback = async (helpful: boolean): Promise<void> => {
    if (feedbackSaving || feedbackVote === helpful) return;
    setFeedbackSaving(true);
    setFeedbackVote(helpful);
    try {
      await submitFeedback({
        turn_id: response.turn_id,
        session_id: response.session_id,
        helpful,
      });
    } catch {
      // Keep UI responsive even if telemetry endpoint fails transiently
    } finally {
      setFeedbackSaving(false);
    }
  };

  return (
    <article className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      {/* 1. Prominent human_summary Lead Card */}
      <div className="rounded-xl border border-blue-100 bg-gradient-to-br from-blue-50/80 to-slate-50 p-4">
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${statusMeta.className}`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {statusMeta.label}
            </span>
            {vehicleBadge && (
              <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white px-2.5 py-0.5 text-xs font-medium text-slate-700">
                <Car className="h-3.5 w-3.5 text-slate-500" />
                {vehicleBadge}
              </span>
            )}
          </div>

          <span className="inline-flex items-center gap-1 rounded-full bg-white/90 px-2.5 py-0.5 text-[11px] font-medium text-slate-600 ring-1 ring-slate-200">
            <Calendar className="h-3 w-3 text-slate-400" />
            Data as of {response.data_as_of}
          </span>
        </div>

        <p
          className="text-base font-medium leading-relaxed text-slate-900"
          data-testid="human-summary"
        >
          {response.human_summary}
        </p>
      </div>

      {/* 2. Urgent Recall Banner (DO_NOT_DRIVE / PARK_OUTSIDE) */}
      <UrgentBanner
        advisories={response.urgent_advisories}
        onAdvisoryLinkClick={handleCitationClick}
      />

      {/* 2b. Knowledge Graph Connections (rendered only when Neo4j links exist) */}
      {response.graph_relationships &&
        response.graph_relationships.length > 0 && (
          <GraphConnectionsCard
            relationships={response.graph_relationships}
            evidenceByAuthority={response.evidence_by_authority}
            urgentAdvisories={response.urgent_advisories}
            citations={response.citations}
          />
        )}

      {/* 3. Detailed Markdown Explanation */}
      {response.answer.detailed_markdown &&
        response.answer.detailed_markdown.trim() !==
          response.human_summary.trim() && (
          <div className="safety-markdown text-sm text-slate-700">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>
              {response.answer.detailed_markdown}
            </ReactMarkdown>
          </div>
        )}

      {/* 4. Strict 4-Tier Source Authority Sections */}
      {hasAnyEvidence && (
        <div className="space-y-2.5 pt-1">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Evidence by Source Authority
          </h3>

          <EvidenceTierSection
            title="Official Safety"
            subtitle="NHTSA Safety Recalls & ODI Defect Investigations (Highest Authority)"
            items={evidence.official_safety}
            badgeClassName="border-emerald-200 bg-emerald-50 text-emerald-800"
            icon={<ShieldAlert className="h-4 w-4 shrink-0 text-emerald-600" />}
            defaultOpen={evidence.official_safety.length > 0}
            onLinkClick={handleCitationClick}
          />

          <EvidenceTierSection
            title="Dealer Bulletins"
            subtitle="Manufacturer Technical Service Bulletins (TSBs)"
            items={evidence.dealer_bulletin}
            badgeClassName="border-blue-200 bg-blue-50 text-blue-800"
            icon={<Wrench className="h-4 w-4 shrink-0 text-blue-600" />}
            onLinkClick={handleCitationClick}
          />

          <EvidenceTierSection
            title="OBD-II Reference"
            subtitle="Standardized Diagnostic Trouble Code Definitions"
            items={evidence.diagnostic_ref}
            badgeClassName="border-indigo-200 bg-indigo-50 text-indigo-800"
            icon={<Cpu className="h-4 w-4 shrink-0 text-indigo-600" />}
            onLinkClick={handleCitationClick}
          />

          <EvidenceTierSection
            title={evidence.owner_report.label || "Unverified Owner Reports"}
            subtitle="Individual consumer complaints submitted to NHTSA (not verified defect findings)"
            items={evidence.owner_report.items}
            badgeClassName="border-amber-300 bg-amber-100 text-amber-900"
            icon={<FileWarning className="h-4 w-4 shrink-0 text-amber-600" />}
            isUnverified
            onLinkClick={handleCitationClick}
          />
        </div>
      )}

      {/* 5. Clickable Citation Chips */}
      {response.citations.length > 0 && (
        <div className="space-y-1.5 pt-1">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Citations
          </h3>
          <div className="flex flex-wrap gap-2">
            {response.citations.map((citation: CitationItem) => {
              const chipBody = (
                <>
                  <span className="font-mono text-[11px] font-bold text-blue-700">
                    [{citation.index}]
                  </span>
                  <span className="font-medium text-slate-800">
                    {citation.source_id}
                  </span>
                  <span className="text-[10px] uppercase text-slate-500">
                    {citation.doc_type}
                  </span>
                  {citation.source_url && (
                    <ExternalLink className="h-3 w-3 text-slate-400" />
                  )}
                </>
              );

              if (citation.source_url) {
                return (
                  <a
                    key={`${citation.index}-${citation.source_id}`}
                    href={citation.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    title={citation.title || citation.source_id}
                    onClick={() =>
                      handleCitationClick(
                        citation.source_id,
                        citation.source_url,
                      )
                    }
                    className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs transition-colors hover:border-blue-300 hover:bg-blue-50"
                  >
                    {chipBody}
                  </a>
                );
              }

              return (
                <button
                  key={`${citation.index}-${citation.source_id}`}
                  type="button"
                  title={citation.title || citation.source_id}
                  onClick={() =>
                    handleCitationClick(citation.source_id, null)
                  }
                  className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs transition-colors hover:border-slate-300"
                >
                  {chipBody}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* 6. Follow-Up Suggestion Pills */}
      {response.follow_up_suggestions.length > 0 && onSelectFollowUp && (
        <div className="space-y-1.5 pt-1">
          <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
            <Sparkles className="h-3.5 w-3.5 text-blue-500" />
            Suggested Follow-Ups
          </div>
          <div className="flex flex-wrap gap-2">
            {response.follow_up_suggestions.map((suggestion) => (
              <button
                key={suggestion}
                type="button"
                onClick={() => onSelectFollowUp(suggestion)}
                className="rounded-full border border-blue-200 bg-blue-50/60 px-3 py-1.5 text-left text-xs font-medium text-blue-800 transition-colors hover:bg-blue-100"
              >
                {suggestion}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* 7. Feedback Bar & Optional Execution Trace */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
        <div className="flex items-center gap-2">
          <span className="text-xs text-slate-500">Was this helpful?</span>
          <button
            type="button"
            disabled={feedbackSaving}
            onClick={() => handleFeedback(true)}
            aria-label="Mark response helpful"
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors ${
              feedbackVote === true
                ? "border-emerald-300 bg-emerald-50 text-emerald-700"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            <ThumbsUp className="h-3.5 w-3.5" />
            Yes
          </button>
          <button
            type="button"
            disabled={feedbackSaving}
            onClick={() => handleFeedback(false)}
            aria-label="Mark response not helpful"
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors ${
              feedbackVote === false
                ? "border-rose-300 bg-rose-50 text-rose-700"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            <ThumbsDown className="h-3.5 w-3.5" />
            No
          </button>
          {feedbackVote !== null && (
            <span className="inline-flex items-center gap-1 text-xs text-emerald-600">
              <CheckCircle2 className="h-3.5 w-3.5" />
              Saved
            </span>
          )}
        </div>

        <div className="flex items-center gap-3 text-[11px] text-slate-500">
          {response.guardrails.pii_redactions_applied > 0 && (
            <span className="rounded bg-slate-100 px-2 py-0.5 font-medium text-slate-600">
              {response.guardrails.pii_redactions_applied} PII redacted
            </span>
          )}
          {response.execution_trace && (
            <button
              type="button"
              onClick={() => setShowTrace((prev) => !prev)}
              className="font-medium text-slate-500 underline-offset-2 hover:text-slate-800 hover:underline"
            >
              {showTrace ? "Hide trace" : "Execution trace"} (
              {Math.round(response.execution_trace.latency_ms)} ms)
            </button>
          )}
        </div>
      </div>

      {showTrace && response.execution_trace && (
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
          <div className="grid gap-1 sm:grid-cols-2">
            <div>
              <span className="font-semibold text-slate-800">Route: </span>
              <span className="font-mono">
                {response.execution_trace.route_taken.join(" → ")}
              </span>
            </div>
            <div>
              <span className="font-semibold text-slate-800">Sources: </span>
              <span className="font-mono">
                {response.execution_trace.datasources_queried.join(", ") ||
                  "none"}
              </span>
            </div>
            <div>
              <span className="font-semibold text-slate-800">
                Sub-queries:{" "}
              </span>
              {response.execution_trace.sub_query_count} ·{" "}
              <span className="font-semibold text-slate-800">Retries: </span>
              {response.execution_trace.grader_retries}
            </div>
            <div>
              <span className="font-semibold text-slate-800">Intent: </span>
              <span className="font-mono">
                {response.guardrails.intent_label}
              </span>{" "}
              ({Math.round(response.guardrails.intent_confidence * 100)}%)
            </div>
          </div>
        </div>
      )}

      {/* 8. Persistent Safety Disclaimer */}
      <div className="flex items-start gap-2 rounded-lg bg-slate-50 px-3 py-2 text-[11px] leading-relaxed text-slate-500">
        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
        <div className="space-y-1">
          {disclaimers.map((text, idx) => (
            <p key={idx}>{text}</p>
          ))}
        </div>
      </div>
    </article>
  );
}

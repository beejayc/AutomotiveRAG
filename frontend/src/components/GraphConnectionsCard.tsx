"use client";

import { useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  ChevronUp,
  List,
  Network,
  Share2,
} from "lucide-react";

import type {
  CitationItem,
  EvidenceByAuthority,
  GraphRelationship,
  UrgentAdvisory,
} from "@/types/rag";
import { KnowledgeGraphViewer } from "./KnowledgeGraphViewer";

interface GraphConnectionsCardProps {
  relationships: GraphRelationship[];
  evidenceByAuthority?: EvidenceByAuthority;
  urgentAdvisories?: UrgentAdvisory[];
  citations?: CitationItem[];
}

interface RelationshipStyle {
  badgeClass: string;
  rowBorderClass: string;
}

const RELATIONSHIP_STYLES: Record<string, RelationshipStyle> = {
  SHARES_POWERTRAIN_WITH: {
    badgeClass: "border-violet-200 bg-violet-50 text-violet-800",
    rowBorderClass: "border-l-violet-400",
  },
  LED_TO: {
    badgeClass: "border-rose-200 bg-rose-50 text-rose-800",
    rowBorderClass: "border-l-rose-400",
  },
  HAS_DEFECT_STATS: {
    badgeClass: "border-amber-200 bg-amber-50 text-amber-800",
    rowBorderClass: "border-l-amber-400",
  },
  MAPS_TO_COMPONENT: {
    badgeClass: "border-indigo-200 bg-indigo-50 text-indigo-800",
    rowBorderClass: "border-l-indigo-400",
  },
  AFFECTS: {
    badgeClass: "border-emerald-200 bg-emerald-50 text-emerald-800",
    rowBorderClass: "border-l-emerald-400",
  },
  TARGETS_COMPONENT: {
    badgeClass: "border-teal-200 bg-teal-50 text-teal-800",
    rowBorderClass: "border-l-teal-400",
  },
};

const DEFAULT_STYLE: RelationshipStyle = {
  badgeClass: "border-sky-200 bg-sky-50 text-sky-800",
  rowBorderClass: "border-l-sky-400",
};

function getRelationshipStyle(relationship: string): RelationshipStyle {
  const key = relationship.trim().toUpperCase();
  return RELATIONSHIP_STYLES[key] ?? DEFAULT_STYLE;
}

/**
 * Collapsible Knowledge Graph Connections card displayed directly below
 * ``human_summary`` and ``UrgentBanner`` whenever verified Neo4j graph
 * relationships contributed to the answer. Hidden completely when empty.
 */
export function GraphConnectionsCard({
  relationships,
  evidenceByAuthority,
  urgentAdvisories,
  citations,
}: GraphConnectionsCardProps) {
  const [expanded, setExpanded] = useState<boolean>(relationships.length <= 4);
  const [viewMode, setViewMode] = useState<"list" | "graph">("list");

  if (relationships.length === 0) {
    return null;
  }

  const linkLabel =
    relationships.length === 1
      ? "1 verified link"
      : `${relationships.length} verified links`;

  const handleToggleViewMode = (mode: "list" | "graph") => {
    setViewMode(mode);
    if (!expanded) {
      setExpanded(true);
    }
  };

  return (
    <section
      aria-label="Knowledge Graph Connections"
      data-testid="graph-connections-card"
      className="rounded-xl border border-indigo-200/80 bg-indigo-50/30"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          aria-expanded={expanded}
          className="flex flex-1 flex-wrap items-center gap-2 text-left transition-opacity hover:opacity-85"
        >
          <Network className="h-4 w-4 shrink-0 text-indigo-600" />
          <span className="text-xs font-semibold tracking-wide text-indigo-950">
            Knowledge Graph Connections
          </span>
          <span className="inline-flex items-center rounded-full border border-indigo-200 bg-white px-2 py-0.5 text-[11px] font-medium text-indigo-700">
            {linkLabel}
          </span>
        </button>

        <div className="flex items-center gap-2">
          {/* View Graph / List Segmented Toggle */}
          <div
            role="group"
            aria-label="Knowledge Graph display mode"
            className="inline-flex items-center rounded-lg border border-indigo-200 bg-white p-0.5 text-[11px] font-medium"
          >
            <button
              type="button"
              onClick={() => handleToggleViewMode("list")}
              aria-pressed={expanded && viewMode === "list"}
              className={`inline-flex items-center gap-1 rounded-md px-2 py-1 transition-colors ${
                expanded && viewMode === "list"
                  ? "bg-indigo-600 text-white shadow-2xs"
                  : "text-slate-600 hover:bg-indigo-50 hover:text-indigo-900"
              }`}
            >
              <List className="h-3 w-3" />
              List
            </button>
            <button
              type="button"
              onClick={() => handleToggleViewMode("graph")}
              aria-pressed={expanded && viewMode === "graph"}
              data-testid="view-graph-toggle"
              className={`inline-flex items-center gap-1 rounded-md px-2 py-1 transition-colors ${
                expanded && viewMode === "graph"
                  ? "bg-indigo-600 text-white shadow-2xs"
                  : "text-slate-600 hover:bg-indigo-50 hover:text-indigo-900"
              }`}
            >
              <Share2 className="h-3 w-3" />
              View Graph
            </button>
          </div>

          <button
            type="button"
            onClick={() => setExpanded((prev) => !prev)}
            aria-expanded={expanded}
            className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] font-medium text-indigo-700 transition-colors hover:bg-indigo-100/70"
          >
            {expanded ? "Hide" : "Expand"}
            {expanded ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
          </button>
        </div>
      </div>

      {expanded && viewMode === "graph" && (
        <KnowledgeGraphViewer
          relationships={relationships}
          evidenceByAuthority={evidenceByAuthority}
          urgentAdvisories={urgentAdvisories}
          citations={citations}
        />
      )}

      {expanded && viewMode === "list" && (
        <ul className="space-y-2 border-t border-indigo-100 px-4 py-3">
          {relationships.map((rel, idx) => {
            const style = getRelationshipStyle(rel.relationship);
            return (
              <li
                key={`${rel.source_label}-${rel.source_id}-${rel.relationship}-${rel.target_label}-${rel.target_id}-${idx}`}
                className={`rounded-lg border border-slate-200/90 border-l-4 bg-white px-3 py-2 shadow-2xs ${style.rowBorderClass}`}
              >
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-slate-800">
                    <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                      {rel.source_label}:
                    </span>
                    <span className="font-mono text-[11px] font-semibold">
                      {rel.source_id}
                    </span>
                  </span>

                  <span className="text-slate-300" aria-hidden="true">
                    —
                  </span>

                  <span
                    className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10px] font-bold tracking-wide ${style.badgeClass}`}
                  >
                    {rel.relationship}
                  </span>

                  <ArrowRight
                    className="h-3.5 w-3.5 shrink-0 text-slate-400"
                    aria-hidden="true"
                  />

                  <span className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-slate-800">
                    <span className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                      {rel.target_label}:
                    </span>
                    <span className="font-mono text-[11px] font-semibold">
                      {rel.target_id}
                    </span>
                  </span>
                </div>

                {rel.summary && (
                  <p className="mt-1 text-xs leading-snug text-slate-600">
                    {rel.summary}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

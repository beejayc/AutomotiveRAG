"use client";

import { useMemo, useState } from "react";
import {
  Background,
  Controls,
  type Edge,
  MarkerType,
  type Node,
  type NodeMouseHandler,
  Position,
  ReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  AlertOctagon,
  ExternalLink,
  Flame,
  Info,
  X,
} from "lucide-react";

import type {
  CitationItem,
  EvidenceByAuthority,
  EvidenceItem,
  GraphRelationship,
  UrgentAdvisory,
} from "@/types/rag";

interface NodeVisualMeta {
  bg: string;
  border: string;
  text: string;
  badgeBg: string;
  badgeText: string;
  columnRank: number;
}

const NODE_STYLE_MAP: Record<string, NodeVisualMeta> = {
  MANUFACTURER: {
    bg: "#f8fafc",
    border: "#94a3b8",
    text: "#0f172a",
    badgeBg: "#e2e8f0",
    badgeText: "#334155",
    columnRank: 0,
  },
  DTC: {
    bg: "#eef2ff",
    border: "#818cf8",
    text: "#1e1b4b",
    badgeBg: "#e0e7ff",
    badgeText: "#3730a3",
    columnRank: 0,
  },
  INVESTIGATION: {
    bg: "#fff1f2",
    border: "#fb7185",
    text: "#4c0519",
    badgeBg: "#ffe4e6",
    badgeText: "#9f1239",
    columnRank: 1,
  },
  RECALL: {
    bg: "#ecfdf5",
    border: "#34d399",
    text: "#064e3b",
    badgeBg: "#d1fae5",
    badgeText: "#065f46",
    columnRank: 2,
  },
  TSB: {
    bg: "#f0f9ff",
    border: "#38bdf8",
    text: "#0c4a6e",
    badgeBg: "#e0f2fe",
    badgeText: "#075985",
    columnRank: 2,
  },
  VEHICLE: {
    bg: "#eff6ff",
    border: "#60a5fa",
    text: "#172554",
    badgeBg: "#dbeafe",
    badgeText: "#1e40af",
    columnRank: 3,
  },
  COMPONENT: {
    bg: "#fffbeb",
    border: "#fbbf24",
    text: "#451a03",
    badgeBg: "#fef3c7",
    badgeText: "#92400e",
    columnRank: 4,
  },
};

const DEFAULT_NODE_STYLE: NodeVisualMeta = {
  bg: "#f8fafc",
  border: "#94a3b8",
  text: "#0f172a",
  badgeBg: "#e2e8f0",
  badgeText: "#334155",
  columnRank: 2,
};

const EDGE_COLOR_MAP: Record<string, string> = {
  SHARES_POWERTRAIN_WITH: "#7c3aed",
  LED_TO: "#e11d48",
  HAS_DEFECT_STATS: "#d97706",
  MAPS_TO_COMPONENT: "#4f46e5",
  AFFECTS: "#059669",
  TARGETS_COMPONENT: "#0d9488",
  INVESTIGATES: "#e11d48",
  FOCUSES_ON: "#d97706",
  APPLIES_TO: "#0284c7",
  ADDRESSES_COMPONENT: "#0284c7",
  PRODUCES: "#64748b",
};

function getNodeVisual(label: string): NodeVisualMeta {
  return NODE_STYLE_MAP[label.trim().toUpperCase()] ?? DEFAULT_NODE_STYLE;
}

function getEdgeColor(relationship: string): string {
  return EDGE_COLOR_MAP[relationship.trim().toUpperCase()] ?? "#0284c7";
}

function nodeKey(label: string, id: string): string {
  return `${label.trim()}::${id.trim()}`;
}

interface ResolvedNodeDetails {
  nodeKey: string;
  label: string;
  entityId: string;
  summaries: Array<{ relationship: string; peer: string; summary: string }>;
  evidenceItems: EvidenceItem[];
  urgentAdvisories: UrgentAdvisory[];
  citations: CitationItem[];
  hasData: boolean;
}

function flattenEvidence(
  evidenceByAuthority?: EvidenceByAuthority,
): EvidenceItem[] {
  if (!evidenceByAuthority) return [];
  return [
    ...evidenceByAuthority.official_safety,
    ...evidenceByAuthority.dealer_bulletin,
    ...evidenceByAuthority.diagnostic_ref,
    ...(evidenceByAuthority.owner_report?.items ?? []),
  ];
}

function resolveNodeDetails(
  label: string,
  entityId: string,
  relationships: GraphRelationship[],
  allEvidence: EvidenceItem[],
  urgentAdvisories: UrgentAdvisory[],
  citations: CitationItem[],
): ResolvedNodeDetails {
  const idUpper = entityId.trim().toUpperCase();
  const key = nodeKey(label, entityId);

  const summaries: Array<{
    relationship: string;
    peer: string;
    summary: string;
  }> = [];
  const seenSummaries = new Set<string>();

  for (const rel of relationships) {
    const isSrc =
      rel.source_label.trim() === label.trim() &&
      rel.source_id.trim() === entityId.trim();
    const isTgt =
      rel.target_label.trim() === label.trim() &&
      rel.target_id.trim() === entityId.trim();
    if ((isSrc || isTgt) && rel.summary && rel.summary.trim()) {
      const peer = isSrc
        ? `${rel.target_label}: ${rel.target_id}`
        : `${rel.source_label}: ${rel.source_id}`;
      const dedupKey = `${rel.relationship}|${peer}|${rel.summary.trim()}`;
      if (!seenSummaries.has(dedupKey)) {
        seenSummaries.add(dedupKey);
        summaries.push({
          relationship: rel.relationship,
          peer,
          summary: rel.summary.trim(),
        });
      }
    }
  }

  const matchedEvidence: EvidenceItem[] = [];
  const seenPointIds = new Set<string>();
  for (const item of allEvidence) {
    if (seenPointIds.has(item.point_id)) continue;
    const matchesDirect =
      item.source_id.trim().toUpperCase() === idUpper ||
      item.campaign_ids.some((c) => c.trim().toUpperCase() === idUpper) ||
      item.dtc_codes.some((d) => d.trim().toUpperCase() === idUpper) ||
      item.vehicle_keys.some((vk) => vk.trim().toUpperCase() === idUpper);
    const matchesRel = (item.graph_relationships ?? []).some(
      (gr) =>
        gr.source_id.trim().toUpperCase() === idUpper ||
        gr.target_id.trim().toUpperCase() === idUpper,
    );
    if (matchesDirect || matchesRel) {
      seenPointIds.add(item.point_id);
      matchedEvidence.push(item);
    }
  }

  const matchedUrgent = urgentAdvisories.filter(
    (adv) =>
      adv.campaign_id.trim().toUpperCase() === idUpper ||
      adv.vehicle_keys.some((vk) => vk.trim().toUpperCase() === idUpper),
  );

  const matchedCitations = citations.filter(
    (cit) => cit.source_id.trim().toUpperCase() === idUpper,
  );

  const hasData =
    summaries.length > 0 ||
    matchedEvidence.length > 0 ||
    matchedUrgent.length > 0 ||
    matchedCitations.length > 0;

  return {
    nodeKey: key,
    label,
    entityId,
    summaries,
    evidenceItems: matchedEvidence,
    urgentAdvisories: matchedUrgent,
    citations: matchedCitations,
    hasData,
  };
}

interface KnowledgeGraphViewerProps {
  relationships: GraphRelationship[];
  evidenceByAuthority?: EvidenceByAuthority;
  urgentAdvisories?: UrgentAdvisory[];
  citations?: CitationItem[];
}

export function KnowledgeGraphViewer({
  relationships,
  evidenceByAuthority,
  urgentAdvisories = [],
  citations = [],
}: KnowledgeGraphViewerProps) {
  const [selectedNodeKey, setSelectedNodeKey] = useState<string | null>(null);

  const allEvidence = useMemo(
    () => flattenEvidence(evidenceByAuthority),
    [evidenceByAuthority],
  );

  const { nodes, edges, detailsByKey } = useMemo(() => {
    // 1. Collect unique nodes & edges
    const entityMap = new Map<
      string,
      { label: string; entityId: string; isSiblingTarget: boolean }
    >();

    for (const rel of relationships) {
      const srcKey = nodeKey(rel.source_label, rel.source_id);
      const tgtKey = nodeKey(rel.target_label, rel.target_id);
      if (!entityMap.has(srcKey)) {
        entityMap.set(srcKey, {
          label: rel.source_label.trim(),
          entityId: rel.source_id.trim(),
          isSiblingTarget: false,
        });
      }
      if (!entityMap.has(tgtKey)) {
        entityMap.set(tgtKey, {
          label: rel.target_label.trim(),
          entityId: rel.target_id.trim(),
          isSiblingTarget:
            rel.relationship.trim().toUpperCase() === "SHARES_POWERTRAIN_WITH",
        });
      }
    }

    // 2. Pre-resolve details for every node so we know which nodes have data
    const detailsMap = new Map<string, ResolvedNodeDetails>();
    for (const [k, ent] of entityMap.entries()) {
      detailsMap.set(
        k,
        resolveNodeDetails(
          ent.label,
          ent.entityId,
          relationships,
          allEvidence,
          urgentAdvisories,
          citations,
        ),
      );
    }

    // 3. Assign deterministic layered columns so sibling vehicles don't overlap
    const columns = new Map<number, string[]>();
    for (const [k, ent] of entityMap.entries()) {
      const visual = getNodeVisual(ent.label);
      const col = ent.isSiblingTarget
        ? visual.columnRank + 1
        : visual.columnRank;
      const list = columns.get(col) ?? [];
      list.push(k);
      columns.set(col, list);
    }

    const sortedColIndices = Array.from(columns.keys()).sort((a, b) => a - b);
    const colPositions = new Map<number, number>();
    sortedColIndices.forEach((rawCol, idx) => {
      colPositions.set(rawCol, idx);
    });

    const X_STEP = 270;
    const Y_STEP = 96;

    const flowNodes: Node[] = [];
    for (const rawCol of sortedColIndices) {
      const colIdx = colPositions.get(rawCol) ?? 0;
      const keysInCol = columns.get(rawCol) ?? [];
      const colHeight = (keysInCol.length - 1) * Y_STEP;

      keysInCol.forEach((k, rowIdx) => {
        const ent = entityMap.get(k)!;
        const details = detailsMap.get(k)!;
        const visual = getNodeVisual(ent.label);
        const hasUrgent = details.urgentAdvisories.length > 0;
        const isSelected = selectedNodeKey === k;

        flowNodes.push({
          id: k,
          position: {
            x: colIdx * X_STEP,
            y: rowIdx * Y_STEP - colHeight / 2,
          },
          sourcePosition: Position.Right,
          targetPosition: Position.Left,
          data: {
            label: (
              <div className="flex flex-col items-start gap-1 text-left">
                <div className="flex w-full items-center justify-between gap-2">
                  <span
                    style={{
                      backgroundColor: hasUrgent ? "#fee2e2" : visual.badgeBg,
                      color: hasUrgent ? "#991b1b" : visual.badgeText,
                    }}
                    className="rounded px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider"
                  >
                    {ent.label}
                  </span>
                  {details.hasData && (
                    <span
                      title="Click to inspect details"
                      className="inline-flex items-center text-[9px] font-medium text-slate-400"
                    >
                      <Info className="h-3 w-3" />
                    </span>
                  )}
                </div>
                <span className="max-w-[185px] truncate font-mono text-[11px] font-semibold">
                  {ent.entityId}
                </span>
              </div>
            ),
          },
          style: {
            background: hasUrgent ? "#fef2f2" : visual.bg,
            border: isSelected
              ? "2px solid #2563eb"
              : `1.5px solid ${hasUrgent ? "#dc2626" : visual.border}`,
            color: hasUrgent ? "#7f1d1d" : visual.text,
            borderRadius: "10px",
            padding: "8px 10px",
            width: 210,
            boxShadow: isSelected
              ? "0 0 0 3px rgba(37, 99, 235, 0.2)"
              : "0 1px 2px rgba(15, 23, 42, 0.06)",
            cursor: details.hasData ? "pointer" : "default",
          },
        });
      });
    }

    // 4. Build deduplicated edges
    const flowEdges: Edge[] = [];
    const seenEdges = new Set<string>();
    relationships.forEach((rel, idx) => {
      const src = nodeKey(rel.source_label, rel.source_id);
      const tgt = nodeKey(rel.target_label, rel.target_id);
      const edgeDedup = `${src}--${rel.relationship}--${tgt}`;
      if (seenEdges.has(edgeDedup)) return;
      seenEdges.add(edgeDedup);

      const color = getEdgeColor(rel.relationship);
      flowEdges.push({
        id: `e-${idx}-${edgeDedup}`,
        source: src,
        target: tgt,
        label: rel.relationship,
        animated:
          rel.relationship.trim().toUpperCase() === "SHARES_POWERTRAIN_WITH" ||
          rel.relationship.trim().toUpperCase() === "LED_TO",
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color,
          width: 16,
          height: 16,
        },
        style: {
          stroke: color,
          strokeWidth: 1.75,
        },
        labelStyle: {
          fontSize: 9,
          fontWeight: 700,
          fill: "#334155",
          fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
        },
        labelBgStyle: {
          fill: "#ffffff",
          fillOpacity: 0.92,
        },
        labelBgPadding: [4, 2],
        labelBgBorderRadius: 4,
      });
    });

    return { nodes: flowNodes, edges: flowEdges, detailsByKey: detailsMap };
  }, [relationships, allEvidence, urgentAdvisories, citations, selectedNodeKey]);

  const handleNodeClick: NodeMouseHandler = (_event, node) => {
    const details = detailsByKey.get(node.id);
    // Only show details when data is actually available; never launch a follow-up query.
    if (!details || !details.hasData) {
      setSelectedNodeKey(null);
      return;
    }
    setSelectedNodeKey((prev) => (prev === node.id ? null : node.id));
  };

  const selectedDetails = selectedNodeKey
    ? detailsByKey.get(selectedNodeKey) ?? null
    : null;

  return (
    <div
      className="space-y-3 border-t border-indigo-100 px-4 py-3"
      data-testid="knowledge-graph-viewer"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
        <span>
          Drag to pan, scroll to zoom. Click a highlighted node to inspect
          available details.
        </span>
        <span className="font-mono text-[10px] text-slate-400">
          {nodes.length} nodes · {edges.length} edges
        </span>
      </div>

      <div className="h-[340px] w-full overflow-hidden rounded-xl border border-indigo-200/80 bg-white">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          onNodeClick={handleNodeClick}
          onPaneClick={() => setSelectedNodeKey(null)}
          fitView
          fitViewOptions={{ padding: 0.25 }}
          minZoom={0.4}
          maxZoom={1.75}
          nodesDraggable
          nodesConnectable={false}
          elementsSelectable
          proOptions={{ hideAttribution: true }}
        >
          <Background gap={18} size={1} color="#e2e8f0" />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>

      {/* Inline Node Details Drawer — rendered ONLY when clicked node has available data */}
      {selectedDetails && selectedDetails.hasData && (
        <div
          className="rounded-xl border border-blue-200 bg-white p-3.5 shadow-xs"
          data-testid="graph-node-details"
        >
          <div className="flex items-start justify-between gap-2 border-b border-slate-100 pb-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded bg-blue-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-blue-800">
                {selectedDetails.label}
              </span>
              <span className="font-mono text-xs font-bold text-slate-900">
                {selectedDetails.entityId}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setSelectedNodeKey(null)}
              aria-label="Close node details"
              className="rounded-md p-1 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="mt-2.5 space-y-2.5 text-xs">
            {/* Urgent advisories if present */}
            {selectedDetails.urgentAdvisories.length > 0 && (
              <div className="space-y-1.5">
                {selectedDetails.urgentAdvisories.map((adv) => {
                  const isDnd = adv.advisory_type === "DO_NOT_DRIVE";
                  return (
                    <div
                      key={`${adv.advisory_type}-${adv.campaign_id}`}
                      className={`flex items-start gap-2 rounded-lg border px-2.5 py-2 ${
                        isDnd
                          ? "border-red-200 bg-red-50 text-red-900"
                          : "border-amber-200 bg-amber-50 text-amber-900"
                      }`}
                    >
                      {isDnd ? (
                        <AlertOctagon className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-600" />
                      ) : (
                        <Flame className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                      )}
                      <div>
                        <span className="font-bold">
                          {isDnd ? "DO NOT DRIVE" : "PARK OUTSIDE"} · Campaign{" "}
                          {adv.campaign_id}
                        </span>
                        {adv.summary && (
                          <p className="mt-0.5 text-[11px] leading-snug">
                            {adv.summary}
                          </p>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {/* Graph Relationship Summaries */}
            {selectedDetails.summaries.length > 0 && (
              <div className="space-y-1">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                  Graph Connections
                </div>
                <ul className="space-y-1">
                  {selectedDetails.summaries.map((s, idx) => (
                    <li
                      key={idx}
                      className="rounded-lg bg-slate-50 px-2.5 py-1.5 text-[11px] text-slate-700"
                    >
                      <span className="font-mono text-[10px] font-bold text-indigo-700">
                        {s.relationship}
                      </span>{" "}
                      <span className="text-slate-500">({s.peer}):</span>{" "}
                      {s.summary}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Matching Evidence Records */}
            {selectedDetails.evidenceItems.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                  Grounded Records ({selectedDetails.evidenceItems.length})
                </div>
                <div className="space-y-1.5">
                  {selectedDetails.evidenceItems.slice(0, 4).map((item) => (
                    <div
                      key={item.point_id}
                      className="rounded-lg border border-slate-100 bg-slate-50/70 p-2 text-[11px] text-slate-700"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono font-semibold text-slate-900">
                            {item.source_id}
                          </span>
                          <span className="rounded bg-slate-200/80 px-1.5 py-0.5 text-[9px] font-semibold uppercase text-slate-600">
                            {item.doc_type}
                          </span>
                          {item.source_authority === "owner_report" && (
                            <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[9px] font-semibold text-amber-800">
                              Unverified Owner Report
                            </span>
                          )}
                        </div>
                        {item.source_url && (
                          <a
                            href={item.source_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-0.5 font-semibold text-blue-600 hover:underline"
                          >
                            NHTSA Link
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                      </div>
                      <p className="mt-1 line-clamp-3 leading-relaxed text-slate-600">
                        {item.text}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Matching Citations (when not already shown via evidence) */}
            {selectedDetails.citations.length > 0 &&
              selectedDetails.evidenceItems.length === 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {selectedDetails.citations.map((cit) =>
                    cit.source_url ? (
                      <a
                        key={`${cit.index}-${cit.source_id}`}
                        href={cit.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-[11px] font-medium text-blue-800 hover:bg-blue-100"
                      >
                        [{cit.index}] {cit.source_id}
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    ) : (
                      <span
                        key={`${cit.index}-${cit.source_id}`}
                        className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-700"
                      >
                        [{cit.index}] {cit.source_id}
                      </span>
                    ),
                  )}
                </div>
              )}
          </div>
        </div>
      )}
    </div>
  );
}

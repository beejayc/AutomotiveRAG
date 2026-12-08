/**
 * TypeScript API contracts mirroring ``src/rag/schemas.py`` and
 * ``src/rag/api/routes.py`` with 1:1 field and literal fidelity.
 */

export type DocType =
  | "recall"
  | "tsb"
  | "complaint"
  | "investigation"
  | "dtc";

export type SourceAuthority =
  | "official_safety"
  | "dealer_bulletin"
  | "diagnostic_ref"
  | "owner_report";

export type IntentLabel =
  | "safety_query"
  | "followup_in_context"
  | "out_of_domain"
  | "out_of_poc_scope"
  | "jailbreak";

export type ResponseStatus =
  | "answered"
  | "direct_followup"
  | "abstained_out_of_scope"
  | "abstained_no_evidence"
  | "refused_safety";

export type DatasourceName = "qdrant_hybrid" | "vpic_vin" | "knowledge_graph";

export type UrgentAdvisoryType = "DO_NOT_DRIVE" | "PARK_OUTSIDE";

export interface GraphRelationship {
  source_label: string;
  source_id: string;
  relationship: string;
  target_label: string;
  target_id: string;
  summary: string;
}

export interface EvidenceItem {
  point_id: string;
  doc_type: DocType;
  source_authority: SourceAuthority;
  source_id: string;
  parent_id: string | null;
  vehicle_keys: string[];
  campaign_ids: string[];
  dtc_codes: string[];
  do_not_drive: boolean;
  park_outside: boolean;
  crash_flag: boolean;
  fire_flag: boolean;
  event_date: number | null;
  source_url: string | null;
  text: string;
  retrieval_score: number;
  grader_score: number | null;
  sub_query_id: string;
  graph_relationships?: GraphRelationship[];
}

export interface ChatRequest {
  message: string;
  session_id?: string | null;
  vin?: string | null;
  include_trace?: boolean | null;
}

export interface UrgentAdvisory {
  advisory_type: UrgentAdvisoryType;
  campaign_id: string;
  summary: string;
  remedy: string;
  source_url: string | null;
  vehicle_keys: string[];
}

export interface VehicleContext {
  vehicle_key: string | null;
  make: string | null;
  model: string | null;
  year: number | null;
  vin_decoded: boolean;
  in_poc_scope: boolean | null;
}

export interface AnswerBody {
  detailed_markdown: string;
  disclaimers: string[];
}

export interface OwnerReportEvidence {
  is_unverified: true;
  label: string;
  items: EvidenceItem[];
}

export interface EvidenceByAuthority {
  official_safety: EvidenceItem[];
  dealer_bulletin: EvidenceItem[];
  diagnostic_ref: EvidenceItem[];
  owner_report: OwnerReportEvidence;
}

export interface CitationItem {
  index: number;
  source_id: string;
  doc_type: DocType;
  source_authority: SourceAuthority;
  title: string;
  source_url: string | null;
}

export interface GuardrailReport {
  intent_label: IntentLabel;
  intent_confidence: number;
  pii_redactions_applied: number;
  urgent_banner_verified: boolean;
  diy_repair_blocked: boolean;
  abstention_reason: string | null;
}

export interface ExecutionTrace {
  route_taken: string[];
  datasources_queried: string[];
  sub_query_count: number;
  grader_retries: number;
  models_used: Record<string, string>;
  latency_ms: number;
}

export interface ChatResponse {
  /** Always the first serialized field: plain-language safety summary. */
  human_summary: string;
  schema_version: string;
  session_id: string;
  turn_id: string;
  status: ResponseStatus;
  data_as_of: string;
  urgent_advisories: UrgentAdvisory[];
  vehicle_context: VehicleContext | null;
  answer: AnswerBody;
  evidence_by_authority: EvidenceByAuthority;
  citations: CitationItem[];
  graph_relationships: GraphRelationship[];
  guardrails: GuardrailReport;
  follow_up_suggestions: string[];
  execution_trace: ExecutionTrace | null;
}

export interface FeedbackRequest {
  turn_id: string;
  session_id?: string | null;
  helpful: boolean;
  comment?: string | null;
}

export interface FeedbackResponse {
  status: string;
  turn_id: string;
  found: boolean;
}

export interface CitationClickRequest {
  turn_id: string;
  session_id?: string | null;
  source_id: string;
  source_url?: string | null;
}

export interface CitationClickResponse {
  status: string;
  turn_id: string;
  found: boolean;
}

export interface TopVehicleStat {
  make: string;
  model: string;
  year: number | null;
  query_count: number;
}

export interface MetricsSummaryResponse {
  window_days: number;
  total_queries: number;
  unique_sessions: number;
  vin_lookup_rate: number;
  urgent_alerts_triggered: number;
  out_of_scope_abstention_rate: number;
  total_pii_redactions: number;
  citation_ctr: number;
  helpfulness_rate: number | null;
  avg_latency_ms: number;
  graph_query_rate: number;
  top_vehicles: TopVehicleStat[];
}

export interface StreamStatusEvent {
  node: string;
  stage: string;
  session_id: string;
  turn_id: string;
}

export interface StreamErrorEvent {
  detail: string;
}

export interface SessionMessage {
  role: "user" | "assistant" | string;
  content: string;
}

export interface SessionResponse {
  session_id: string;
  messages: SessionMessage[];
  active_vehicle: VehicleContext | null;
}

export interface DeleteSessionResponse {
  session_id: string;
  deleted: boolean;
}

export interface HealthResponse {
  status: "ok" | "degraded" | string;
  checks: {
    qdrant: string;
    postgres: string;
    presidio: string;
    neo4j?: string;
  };
}

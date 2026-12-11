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

// ---------------------------------------------------------------------------
// Side-by-Side Used-Car Safety Comparison Types
// ---------------------------------------------------------------------------

export type RiskTier = "Low" | "Moderate" | "Elevated" | "High";

export interface VehicleOption {
  vehicle_key: string;
  make: string;
  model: string;
  year: number;
  fuel_types: string[];
  is_ev_available: boolean;
}

export interface VehicleCatalogResponse {
  vehicles: VehicleOption[];
  total: number;
}

export interface CompareVehicleInput {
  make: string;
  model: string;
  year: number;
}

export interface VehicleCompareRequest {
  vehicles: CompareVehicleInput[];
}

export interface ComponentDefectStat {
  component_id: string;
  component_name: string;
  l1_category: string;
  complaint_count: number;
  crash_count: number;
  fire_count: number;
  injury_count: number;
  death_count: number;
  towed_count: number;
  medical_attn_count: number;
  avg_mileage_valid: number | null;
  latest_complaint_date: number | null;
}

export interface VehicleRecallSummary {
  campaign_id: string;
  subject: string;
  defect_summary: string;
  consequence: string;
  remedy: string;
  report_date: string | null;
  units_affected: number | null;
  do_not_drive: boolean;
  park_outside: boolean;
  recall_link: string | null;
  components: string[];
}

export interface VehicleInvestigationSummary {
  action_number: string;
  inv_type: string;
  status: string;
  open_date: string | null;
  close_date: string | null;
  subject: string;
}

export interface SharedPowertrainRisk {
  peer_vehicle_key: string;
  shared_signature: string;
  powertrain_kind: string;
  peer_recall_count: number;
  peer_urgent_count: number;
  peer_investigation_count: number;
  sample_campaigns: string[];
}

export interface NcapSafetyRating {
  vehicle_id: number | null;
  vehicle_description: string;
  overall_rating: number | null;
  front_crash_rating: number | null;
  front_crash_driver_rating: number | null;
  front_crash_passenger_rating: number | null;
  side_crash_rating: number | null;
  side_crash_driver_rating: number | null;
  side_crash_passenger_rating: number | null;
  side_pole_crash_rating: number | null;
  rollover_rating: number | null;
  rollover_possibility_pct: number | null;
  dynamic_tip_result: string;
  electronic_stability_control: string;
  forward_collision_warning: string;
  lane_departure_warning: string;
  variants_evaluated: number;
  nhtsa_url: string | null;
}

export interface VehicleSafetyProfile {
  vehicle_key: string;
  make: string;
  model: string;
  year: number;
  found_in_graph: boolean;
  fuel_types: string[];
  drive_types: string[];
  vclasses: string[];
  mpg_comb_min: number | null;
  mpg_comb_max: number | null;
  is_ev_available: boolean;
  safety_score: number;
  risk_tier: RiskTier;
  recall_count: number;
  urgent_advisory_count: number;
  do_not_drive_count: number;
  park_outside_count: number;
  investigation_count: number;
  open_investigation_count: number;
  tsb_count: number;
  total_complaints: number;
  total_crashes: number;
  total_fires: number;
  total_injuries: number;
  total_deaths: number;
  urgent_advisories: UrgentAdvisory[];
  recalls: VehicleRecallSummary[];
  investigations: VehicleInvestigationSummary[];
  top_defect_components: ComponentDefectStat[];
  shared_powertrain_risks: SharedPowertrainRisk[];
  shared_powertrain_peer_count: number;
  shared_powertrain_recall_count: number;
  ncap_rating: NcapSafetyRating | null;
}

export interface ComparisonHighlight {
  category: string;
  winner_vehicle_key: string | null;
  summary: string;
}

export interface VehicleCompareResponse {
  compared_at: string;
  data_as_of: string;
  vehicles: VehicleSafetyProfile[];
  recommended_vehicle_key: string | null;
  verdict_summary: string;
  highlights: ComparisonHighlight[];
  disclaimers: string[];
  markdown_report: string;
}

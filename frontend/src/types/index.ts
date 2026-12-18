export type Severity = 'critical' | 'high' | 'medium' | 'low'
export type IncidentStatus = 'open' | 'investigating' | 'awaiting_approval' | 'resolved' | 'closed'
export type InvestigationMode = 'without_memory' | 'with_memory'
export type FeedbackDecision = 'approved' | 'rejected' | 'modified'

export interface Incident {
  id: string
  incident_code: string
  title: string
  description: string
  service_name: string
  environment: string
  category: string
  severity: Severity
  status: IncidentStatus
  raw_logs: string
  error_signature: string
  created_at: string
  updated_at: string
  resolved_at: string | null
}

export interface AgentEvent {
  id: string
  investigation_id: string
  step_order: number
  agent_role: string
  agent_display_name: string
  target_agent: string | null
  event_type: string
  transport: string
  band_message_id: string | null
  summary: string
  payload_json: Record<string, unknown>
  created_at: string
}

export interface EvidenceItem {
  source: 'current_logs' | 'hindsight_memory' | 'system_inference'
  claim: string
  fact_status: 'observed_fact' | 'historical_verified' | 'hypothesis'
  citation: string
}

export interface TroubleshootingStep {
  step_number: number
  action: string
  rationale: string
  requires_human_approval: boolean
  risk_level: 'low' | 'medium' | 'high'
}

export interface RecalledMemoryItem {
  memory_id: string | null
  memory_type: string
  text: string
  context: string | null
  occurred_at: string | null
  score: number | null
  metadata: Record<string, unknown>
}

export interface CriticVerdict {
  approved_for_reporting?: boolean
  challenges_raised?: string[]
  unsupported_claims_flagged?: string[]
  adjusted_confidence_score?: number
  verification_notes?: string
  revised_by_analyst?: boolean
}

export interface Investigation {
  id: string
  incident_id: string
  mode: InvestigationMode
  collaboration_backend: string
  band_room_id: string | null
  status: string
  root_cause_summary: string
  confidence_score: number
  confidence_explanation: string
  uncertainty_notes: string
  evidence_json: EvidenceItem[]
  recommended_steps_json: TroubleshootingStep[]
  recalled_memories_json: RecalledMemoryItem[]
  hindsight_reflection: string
  critic_verdict_json: CriticVerdict
  final_report_markdown: string
  error_message: string | null
  duration_ms: number
  created_at: string
  completed_at: string | null
  agent_events: AgentEvent[]
}

export interface ResolutionFeedback {
  id: string
  incident_id: string
  investigation_id: string
  engineer_name: string
  decision: FeedbackDecision
  actual_root_cause: string
  actual_resolution_steps: string
  outcome_notes: string
  retained_in_hindsight: boolean
  hindsight_bank_id: string | null
  hindsight_retain_error: string | null
  hindsight_retained_at: string | null
  created_at: string
}

export interface IncidentDetail extends Incident {
  investigations: Investigation[]
  feedback_entries: ResolutionFeedback[]
}

export interface ComparisonResult {
  incident_id: string
  incident_code: string
  without_memory: Investigation
  with_memory: Investigation
  confidence_delta: number
  historical_matches_count: number
  differences_summary: string[]
}

export interface MemoryQueryResponse {
  bank_id: string
  query: string
  available: boolean
  error: string | null
  error_type?: 'quota_exhausted' | 'unavailable' | 'internal_error' | null
  retry_after_seconds?: number | null
  results: RecalledMemoryItem[]
  reflection: string | null
}

export interface OverviewAnalytics {
  total_incidents: number
  critical_incidents: number
  open_incidents: number
  resolved_incidents: number
  awaiting_approval_incidents: number
  verified_learnings_count: number
  severity_breakdown: Array<{ name: string; count: number; key: string }>
  category_breakdown: Array<{ name: string; count: number }>
  confidence_comparison: Array<{
    incident: string
    without_memory: number | null
    with_memory: number | null
  }>
  recent_incidents: Incident[]
}

export interface HealthStatus {
  status: string
  database_connected: boolean
  groq_configured: boolean
  hindsight_reachable: boolean
  hindsight_url: string
  hindsight_error: string | null
  band_configured: boolean
  band_two_agent_configured: boolean
  band_rest_url: string
}

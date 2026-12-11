export type Role = "admin" | "supervisor" | "agent";
export type Priority = "low" | "medium" | "high" | "urgent";
export type TicketStatus =
  | "new" | "open" | "pending_customer" | "pending_approval" | "escalated" | "resolved" | "closed";
export type Category =
  | "billing" | "technical" | "shipping" | "account_access" | "refund" | "complaint" | "general";
export type Sentiment = "very_negative" | "negative" | "neutral" | "positive";
export type SlaState = "ok" | "at_risk" | "breached" | "met" | "none";

export interface User {
  id: string;
  tenant_id: string;
  email: string;
  full_name: string;
  role: Role;
  team: string | null;
  preferred_locale: string;
  is_active: boolean;
}

export interface TicketSummary {
  id: string;
  subject: string | null;
  status: TicketStatus;
  category: Category | null;
  priority: Priority | null;
  sentiment: Sentiment | null;
  language: string | null;
  team: string | null;
  assignee_id: string | null;
  channel_type: string;
  customer_name: string;
  customer_tier: string;
  sla_first_response_due_at: string | null;
  sla_resolution_due_at: string | null;
  first_response_at: string | null;
  sla_state: SlaState;
  created_at: string;
  updated_at: string;
}

export interface Message {
  id: string;
  direction: "inbound" | "outbound" | "internal_note";
  author_type: "customer" | "user" | "ai" | "system";
  author_user_id: string | null;
  body: string;
  attachments: unknown[];
  created_at: string;
}

export interface Classification {
  category: Category;
  sentiment: Sentiment;
  language: string;
  intent: string;
  is_sensitive: boolean;
  sensitivity_reasons: string[];
  priority: Priority | null;
  priority_reason: string | null;
  confidence: number;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: string;
  latency_ms: number;
}

export interface Citation {
  title: string;
  document_id?: string;
  chunk_id?: string;
  similarity?: number;
  tool?: string;
  action_id?: string;
}

export interface SuggestedReply {
  id: string;
  body: string;
  citations: Citation[];
  confidence: number;
  status: string;
  model: string;
  created_at: string;
}

export interface Escalation {
  id: string;
  reason_code: string;
  reason_detail: string | null;
  summary: string | null;
  team: string | null;
  resolved_at: string | null;
  created_at: string;
}

export interface Action {
  id: string;
  ticket_id: string;
  tool: string;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown> | null;
  status: "proposed" | "pending_approval" | "approved" | "rejected" | "executed" | "failed" | "forbidden";
  policy_decision: string;
  policy_reason: string | null;
  requested_by_type: string;
  approved_by_user_id: string | null;
  executed_at: string | null;
  error: string | null;
  created_at: string;
}

export interface Customer {
  id: string;
  external_id: string;
  name: string;
  email: string | null;
  phone: string | null;
  tier: string;
  language: string | null;
}

export interface TicketDetail extends TicketSummary {
  priority_reason: string | null;
  usage: { llm_calls: number; tokens: number; cost_usd: number; llm_latency_ms: number };
  customer: Customer;
  messages: Message[];
  classification: Classification | null;
  suggested_reply: SuggestedReply | null;
  escalations: Escalation[];
  actions: Action[];
}

export interface KBDocument {
  id: string;
  title: string;
  source_type: "upload" | "faq" | "url";
  source_uri: string | null;
  language: string | null;
  tags: string[];
  status: "pending" | "indexed" | "failed";
  version: number;
  is_current: boolean;
  chunk_count: number;
  updated_at: string;
}

export interface KBGap {
  id: string;
  ticket_id: string | null;
  query: string;
  category: Category | null;
  best_score: number | null;
  resolved: boolean;
  created_at: string;
}

export interface TenantSettings {
  auto_send_min_confidence: number;
  auto_send_categories: Category[];
  refund_escalation_amount: number;
  repeat_contact_threshold: number;
  kb_min_relevance: number;
  category_teams: Record<string, string>;
  escalation_team: string;
  escalation_reason_teams: Record<string, string>;
  escalation_min_confidence: number;
  negative_sentiment_escalation_tiers: string[];
  repeat_contact_window_days: number;
  default_currency: string;
}

export interface ActionPolicy {
  tool: string;
  mode: "auto" | "approval" | "forbidden";
  limits: Record<string, unknown>;
}

export interface SLAPolicy {
  customer_tier: string;
  priority: Priority;
  first_response_minutes: number;
  resolution_minutes: number;
}

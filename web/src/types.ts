export type Role = 'owner' | 'admin' | 'agent' | 'viewer'

export interface TenantSummary {
  id: string
  name: string
  slug: string
  plan: string
  role: Role
}

export interface User {
  id: string
  email: string
  name: string
}

export interface TokenPair {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
  tenant_id: string
  role: Role
}

export interface AuthResponse {
  tokens: TokenPair
  tenant: TenantSummary
  user: User
}

export interface Me {
  user: User
  tenant_id: string
  tenant_name: string
  role: Role
  memberships: TenantSummary[]
}

export interface SourceOut {
  id: string
  type: string
  title: string
  uri?: string | null
  status: 'pending' | 'processing' | 'ready' | 'failed'
  error?: string | null
  meta?: Record<string, unknown> | null
  created_at: string
  updated_at: string
}

export interface SourceCreated {
  source: SourceOut
  job_id: string
}

export interface JobOut {
  id: string
  type: string
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'dead'
  attempts: number
  max_attempts: number
  error?: string | null
  created_at: string
  finished_at?: string | null
}

export interface SearchHit {
  chunk_id: string
  source_id: string
  source_title: string
  content: string
  score: number
  bm25_score: number
  vector_score: number
  rank: number
}

export interface SearchResponse {
  query: string
  results: SearchHit[]
  timings_ms: Record<string, number>
  corpus_size: number
}

export interface Citation {
  source_id: string
  chunk_id?: string | null
  title: string
  snippet?: string | null
  score?: number | null
}

export interface MessageOut {
  id: number
  role: 'user' | 'assistant' | 'system' | 'agent'
  content: string
  citations?: Citation[]
  token_count?: number
  created_at: string
}

export interface ConversationOut {
  id: string
  channel: string
  end_user_id?: string | null
  title?: string | null
  status: 'open' | 'escalated' | 'closed'
  handoff_reason?: string | null
  created_at: string
  updated_at: string
}

export interface ConversationDetail {
  conversation: ConversationOut
  messages: MessageOut[]
}

export interface ActionSummary {
  id: string
  tool_name: string
  status: string
  args: Record<string, unknown>
}

export interface ChatResponse {
  conversation_id: string
  message_id: number
  answer: string
  citations: Citation[]
  status: string
  intent?: string | null
  action?: ActionSummary | null
  latency_ms?: number | null
  degraded?: boolean
}

export interface TicketOut {
  id: string
  conversation_id?: string | null
  title: string
  description?: string | null
  status: 'open' | 'pending' | 'resolved' | 'closed'
  priority: 'low' | 'normal' | 'high' | 'urgent'
  assignee_id?: string | null
  created_at: string
  updated_at: string
}

export interface ActionOut {
  id: string
  conversation_id?: string | null
  tool_name: string
  args: Record<string, unknown>
  status: 'pending' | 'approved' | 'rejected' | 'executed' | 'failed'
  requested_by?: string | null
  reviewed_by?: string | null
  result?: Record<string, unknown> | null
  error?: string | null
  created_at: string
  reviewed_at?: string | null
  executed_at?: string | null
}

export interface AuditLogOut {
  id: number
  actor_type: string
  actor_id?: string | null
  action: string
  target_type?: string | null
  target_id?: string | null
  detail?: Record<string, unknown> | null
  request_id?: string | null
  created_at: string
}

export interface UsageBucket {
  kind: string
  events: number
  quantity: number
  prompt_tokens: number
  completion_tokens: number
  cost_micros: number
}

export interface UsageSummary {
  month: string
  conversations: number
  messages: number
  tickets: number
  actions_pending: number
  tokens: number
  cost_micros: number
  buckets: UsageBucket[]
}

export interface DashboardStats {
  conversations_total: number
  conversations_30d: number
  escalated_total: number
  tickets_open: number
  tickets_total: number
  actions_pending: number
  knowledge_sources: number
  knowledge_chunks: number
  auto_resolution_rate?: number | null
  escalation_rate?: number | null
  p50_latency_ms?: number | null
  p95_latency_ms?: number | null
}

export interface TenantSettings {
  id: string
  name: string
  slug: string
  plan: string
  publishable_key: string
  allowed_origins: string[]
}

export interface MemberOut {
  user_id: string
  email: string
  name: string
  role: Role
  created_at: string
}

export interface InvitationInfo {
  tenant_name: string
  email: string
  role: Role
  expires_at: string
  expired: boolean
}

export interface InviteResponse {
  invite_id: string
  email: string
  role: Role
  expires_at: string
  invite_url: string
  invite_token?: string | null
  note?: string | null
}

export interface ListResponse<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface ChunkOut {
  id: string
  content: string
  token_count: number
  meta?: Record<string, unknown> | null
}

export interface HealthOut {
  status: string
  version: string
  env: string
  database: string
  queue: string
  llm: string
  embeddings: string
}

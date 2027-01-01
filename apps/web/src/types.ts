export type Session = {
  user: { id: string; email: string; role: 'owner' | 'operator' }
  csrf_token: string
  expires_at: string
}
export type Role = 'planner' | 'analysis' | 'verifier' | 'synthesis'
export type Agent = {
  id: string
  name: string
  role: Role
  enabled: boolean
  current: boolean
  config: { available: boolean; scope: string }
  capabilities: { capability: string }[]
  tool_grants: string[]
}
export type Spec = {
  key: string
  agent_id: string
  capability: string
  priority: number
  timeout_seconds: number
  input: { topic?: string; question?: string; claim?: string; expand?: string[]; goal?: string }
}
export type Edge = { parent: string; child: string }
export type Graph = { nodes: Spec[]; edges: Edge[] }
export type Draft = {
  name: string
  graph: Graph
  provider_mode: 'test' | 'ollama' | 'groq'
  failure_policy: 'fail_fast' | 'continue_independent'
  limits: { timeout_seconds: number; concurrency: number; token_budget: number }
}
export type Summary = {
  id: string
  name: string
  state: string
  provider_mode: Draft['provider_mode']
  revision: number
  created_at: string
}
export type Detail = Summary &
  Draft & {
    event_seq: number
    counts_by_state: Record<string, number>
    queued_at: string | null
    started_at: string | null
    finished_at: string | null
    deadline: string | null
    error_code: string | null
    tokens_used: number
    tokens_reserved: number
  }
export type Page<T> = { items: T[]; next_cursor: string | null }
export type Finding = {
  id: string
  claim: string
  category: string
  evidence?: {
    path: string
    start_line: number
    end_line: number
    observation: string
    file_digest: string
  } | null
}
export type Verdict = { finding_id: string; status: string; reason: string }
export type Report = { verified: Finding[]; unresolved: Finding[]; snapshot_id: string }
export type Task = {
  id: string
  node_key: string
  state: string
  capability: string
  agent_id: string
  attempts: number
  priority: number
  dependencies: string[]
  started_at: string | null
  finished_at: string | null
  retry_at: string | null
  error_code: string | null
  result: {
    output: {
      findings?: Finding[]
      decisions?: Verdict[]
      verified?: Finding[]
      unresolved?: Finding[]
    }
  } | null
}
export type Attempt = {
  id: string
  worker_id: string | null
  ordinal: number
  generation: number
  state: string
  started_at: string
  finished_at: string | null
  error_code: string | null
  failure_class: string | null
  stop_reason: string | null
  lease_until: string | null
}
export type Entry = { seq: number; kind: string; created_at: string; data: Record<string, unknown> }
export type EventBatch = { items: Entry[]; next_after: number | null; high_watermark: number }
export type Letter = {
  task_id: string
  node_key: string
  failed_at: string
  reason: string
  failure_class: string
  error_code: string
  attempts: Attempt[]
}
export type Call = {
  id: string
  mode: string
  task_id: string
  attempt_id: string
  capability: string
  model: string | null
  version: string | null
  state: string
  routing: Record<string, string>
  cache_status: string
  charged: number
  usage: string
  latency_ms: number
  policy: string
  input_tokens: number | null
  output_tokens: number | null
  error_code: string | null
}
export type Model = {
  health: string
  model: {
    name: string
    version: string
    provider: string
    context: number
    memory_mib: number
    capabilities: string[]
  }
}
export type Usage = {
  mode: string
  model: string | null
  version: string | null
  requests: number
  failures: number
  hits: number
  active: number
  charged: number
  mean_latency_ms: number | null
}
export type Worker = {
  id: string
  name: string
  state: string
  capacity: number
  active: number
  available: number
  heartbeat_at: string
  protocol: string
}
export type Queue = {
  broker: string
  backlog?: number
  pending?: number
  available: number
  busy: number
  available_slots: number
  active_slots: number
  reclaimed_deliveries: number
  reclaimed_tasks: number
  lease_expirations: number
  outbox_backlog: number
  dispatch_failures: number
  duplicates: number
}
export type Overview = {
  backend: 'local' | 'distributed' | 'serverless'
  workflows: Record<string, number>
  tasks: Record<string, number>
  calls: number
  charged: number
  hits: number
  daily_starts: Record<string, number>
}

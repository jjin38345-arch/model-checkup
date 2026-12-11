export type Protocol = 'chat' | 'responses' | 'messages'
export interface AppStatus { configured: boolean; unlocked: boolean; version: string }
export interface Profile { id: string; name: string; masked: string; protocol: Protocol; base_url: string }
export interface Model { id: string }
export interface TestModule { id: string; name: string; description: string }
export interface TestCase {
  id: string; title: string; module: string; description: string
  estimated_input_tokens: number; max_output_tokens: number
  manual?: boolean; requires_vision?: boolean
}
export interface Catalog { version: string; modules: TestModule[]; cases: TestCase[] }
export interface RunConfig {
  profile_id: string; models: string[]; case_ids: string[]; repeats: number
  max_output_tokens: number; concurrency: number; context_size: 4096 | 8192
  judge?: { profile_id: string; model: string }
}
export interface Preview { requests: number; max_output_tokens: number; estimated_input_tokens: number; warnings: string[] }
export type RunStatus = 'queued' | 'running' | 'completed' | 'cancelled' | 'interrupted'
export interface RunSummary {
  id: string; status: RunStatus; created_at: string; models: string[]; total: number; completed: number
}
export type ResultStatus = 'passed' | 'failed' | 'error' | 'unsupported' | 'review' | 'cancelled' | 'observed'
export interface FingerprintResult {
  verdict?: 'matched' | 'unknown' | 'insufficient'
  name?: string | null; score?: number | null; reason?: string; used_outputs?: number
  candidates?: { name: string; id?: string; score?: number | null; engine_weight?: number | null }[]
  diagnostics?: { index: number; name?: string; parsed_numbers?: number; minimum_numbers?: number; expected_count?: number; accepted: boolean; reason?: string }[]
  [key: string]: unknown
}
export interface JudgeResult {
  model?: string; score?: number; reason?: string; error?: string
  [key: string]: unknown
}
export interface TestResult {
  id: string; model: string; case_id: string; title: string; module: string
  status: ResultStatus; score: number | null; max_score: 100; answer: string; reason: string
  metrics: { first_event_ms?: number | null; first_text_ms?: number | null; total_ms?: number | null; input_tokens?: number | null; output_tokens?: number | null; tokens_per_second?: number | null }
  attempts?: unknown[]; artifact_url?: string; fingerprint?: FingerprintResult | null; judge?: JudgeResult | null; reviews?: unknown[]; repeat?: number; previous_errors?: string[]
  case_snapshot?: { messages?: { role: string; content: string | { type: string; text?: string; image_url?: { url: string } }[] }[]; expected?: unknown; scorer?: string; pack_version?: string; source?: string }
}
export interface RunDetail extends RunSummary {
  config: RunConfig; fingerprint_version: string; results: TestResult[]
  pack_version?: string; scoring_version?: string; protocol?: Protocol
  retry_history?: { at: string; items: number; endpoint: string; protocol: Protocol }[]
}
export interface FingerprintStatus {
  active: string
  versions: { id: string; created_at: string; models: number; source: string; commit?: string; sha256?: string; origin?: string; in_use: boolean; can_delete: boolean; report_count: number }[]
  coverage: string[]; source: string; note: string
}
export interface UpdateCheck { status: 'current' | 'available' | 'error'; commit: string | null; available: boolean; current: string; message: string; error_code?: string }
export interface AppPreferences { font_size: 14 | 16 | 18 | 20; update_proxy_mode: 'system' | 'direct' | 'custom'; update_proxy_url: string }
export interface RuntimeInfo { mode: 'docker' | 'native' | 'server'; port: number | null; can_change_port: boolean; can_quit?: boolean; port_help: string; data_dir: string }
export interface QuestionPack { id: string; name: string; version: string; hash: string; cases_count: number }

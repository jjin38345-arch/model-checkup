export type Protocol = 'chat' | 'responses' | 'messages'
export interface AppStatus { configured: boolean; unlocked: boolean; version: string }
export interface ProbeSummary { ok: boolean; model: string; at: string; error_kind?: string | null; total_ms?: number | null }
export interface ModelCache { models: string[]; fetched_at: string }
export interface Profile { id: string; name: string; masked: string; protocol: Protocol; base_url: string; connection_version?: string | null; last_probe?: ProbeSummary | null; model_cache?: ModelCache | null }
export interface ProbeResult {
  ok: boolean; model: string; protocol: Protocol; prompt: string; at: string; text?: string; truncated?: boolean; finish_reason?: string | null
  error?: string; detail?: string | null; error_kind?: string; diagnostic?: { rejected_value?: string; supported_values?: string[] } | null
  metrics?: { first_text_ms?: number | null; total_ms?: number | null; input_tokens?: number | null; output_tokens?: number | null }
}
export interface Model { id: string }
export interface ModelList { models: Model[]; fetched_at: string | null; cached: boolean }
export interface TestModule { id: string; name: string; description: string }
export interface TestCase {
  id: string; title: string; module: string; description: string
  estimated_input_tokens: number; max_output_tokens: number
  manual?: boolean; requires_vision?: boolean; timeout_seconds?: number; editable?: boolean; edited?: boolean; title_edited?: boolean; timeout_edited?: boolean; default_timeout_seconds?: number
  watermark?: boolean
}
export interface CaseEdit {
  id: string; title: string; scorer: string; edited: boolean; prompt: string; expected: unknown
  original_title: string; original_prompt: string; original_expected: unknown
}
export interface Catalog { version: string; modules: TestModule[]; cases: TestCase[] }
export interface RunConfig {
  profile_id: string; models: string[]; case_ids: string[]; repeats: number
  max_output_tokens: number; concurrency: number; context_size: 4096 | 8192
  case_output_limits?: Record<string, number>
  source_run_id?: string
  source_result_id?: string
  judge?: { profile_id: string; model: string }
  watermark?: { mode: 'random' | 'custom'; value: string }
  watermark_code?: string | null
  reasoning_effort?: Record<string, string> | null
}
export interface EffortLevels { levels: string[]; labels: Record<string, string>; messages: string[]; models: Record<string, string[]> }
export interface TestPreset { id: string; name: string; config: RunConfig; updated_at: string }
export interface RetestDraft { runId: string; resultId: string; config: RunConfig; outputLimit?: number }
export interface Preview {
  profile?: Profile | null; judge_profile?: Profile | null
  requests: number; worst_requests?: number; max_output_tokens: number; estimated_input_tokens: number | null; warnings: string[]
  revision?: string; case_limits?: Record<string, number>; worst_output_tokens?: number | null
}
export type RunStatus = 'queued' | 'running' | 'completed' | 'cancelled' | 'interrupted' | 'failed'
export interface RunSummary {
  retry_progress?: { completed: number; total: number }
  id: string; status: RunStatus; created_at: string; models: string[]; total: number; completed: number
  profile_name?: string | null; profile_exists?: boolean; protocol?: Protocol | null
  rerun_of?: string | { id: string } | null
  result_counts?: Record<string, number>
}
export interface RunPage {
  items: RunSummary[]; total: number; overall_total: number; live_total: number; limit: number; offset: number
}
export interface RunQuery { limit?: number; offset?: number; status?: string; query?: string; case_id?: string; outcome?: string }
export type ResultStatus = 'passed' | 'failed' | 'error' | 'unsupported' | 'review' | 'cancelled' | 'observed' | 'truncated'
export type FingerprintEngineId = 'dubias' | 'modeltrace' | 'both'
export interface TokenizerClassScore { id: string; series: string; lab: string; exact: number; related: number; matched: number; compared: number; note?: string | null }
export interface TokenizerReport {
  verdict: 'exact' | 'related' | 'unknown' | null; top?: TokenizerClassScore | null; confidence?: number | null
  claim?: { expected: string[]; expected_series?: string[]; vendor: string; first_party: boolean; probability: number; status: 'consistent' | 'inconsistent' | 'uncertain' } | null
  unknown?: number | null; classes: TokenizerClassScore[]; requests: number; answered?: number; baseline_drift?: boolean; error?: string | null
  bank?: { generated_at: string; classes: number; probes: number }
  steps: { probe: string | null; state: string; tokens?: number | null }[]
}
export interface FingerprintResult {
  engine?: FingerprintEngineId
  verdict?: 'matched' | 'unknown' | 'insufficient' | 'ranked' | 'partial' | 'not_model'
  name?: string | null; score?: number | null; reason?: string; used_outputs?: number
  family?: string | null; probability?: number | null; reference_models?: number; built_at?: string
  dubias?: FingerprintResult; modeltrace?: FingerprintResult; tokenizer?: TokenizerReport
  candidates?: { name: string; id?: string; score?: number | null; engine_weight?: number | null; probability?: number | null; family?: string }[]
  diagnostics?: { index: number; name?: string; parsed_numbers?: number; minimum_numbers?: number; expected_count?: number; accepted: boolean; reason?: string }[]
  [key: string]: unknown
}
export interface JudgeResult {
  model?: string; score?: number; reason?: string; error?: string
  [key: string]: unknown
}
export interface RescoreAudit {
  at: string; source: string; scoring_version: string
  previous: { status: ResultStatus; score: number | null; reason: string; scoring_version?: string }
  current?: { status: ResultStatus; score: number | null; reason: string; scoring_version: string }
}
export interface TestResult {
  id: string; model: string; case_id: string; title: string; module: string
  status: ResultStatus; score: number | null; max_score: 100; answer: string; reason: string
  display_status?: ResultStatus; output_limit?: number; case_hash?: string; detail_loaded?: boolean
  finish_reason?: string | null; finish_detail?: string | null
  protocol?: Protocol | null; reasoning_effort?: string | null
  metrics: { reasoning_tokens?: number | null; first_event_ms?: number | null; first_text_ms?: number | null; total_ms?: number | null; input_tokens?: number | null; output_tokens?: number | null; tokens_per_second?: number | null }
  attempts?: unknown[]; artifact_url?: string; fingerprint?: FingerprintResult | null; judge?: JudgeResult | null; reviews?: unknown[]; repeat?: number; previous_errors?: string[]
  scoring_version?: string; score_source?: string; last_rescore?: RescoreAudit; rescore_history?: RescoreAudit[]
  watermark_code?: string | null
  watermark_text_found?: boolean | null
  case_snapshot?: { messages?: { role: string; content: string | { type: string; text?: string; image_url?: { url: string } }[] }[]; expected?: unknown; scorer?: string; pack_version?: string; source?: string }
}
export interface RunDetail extends RunSummary {
  config: RunConfig; fingerprint_version: string; results: TestResult[]
  revision?: number; delta?: boolean; source_result_id?: string; phase?: string; started_at?: string; finished_at?: string
  pack_version?: string; scoring_version?: string; protocol?: Protocol
  retry_history?: { at: string; items: number; endpoint?: string; protocol: Protocol }[]
  fingerprint_engine?: FingerprintEngineId
  fingerprint_summary?: FingerprintRoundSummary[]
  rescored_at?: string; rescore_history?: RescoreSummary[]
}
export interface RescoreSummary { at: string; source: string; scoring_version: string; eligible: number; skipped: number; changed: number; changed_ids: string[] }
export interface RescorePreview {
  revision: number; scoring_version: string; eligible: number; skipped: number; changed: number
  items: { id: string; title: string; model: string; action: 'rescore' | 'skip'; old_status: ResultStatus; old_score: number | null; reason?: string; new_status?: ResultStatus; new_score?: number | null; new_reason?: string; changed?: boolean }[]
}
export interface RerunPreview {
  config: RunConfig
  preview: Preview
  profile_name?: string | null
  protocol: Protocol
  endpoint: string
  pack_version: string
  fingerprint_version: string | null
  revision: string
}
export type ScheduleKind = 'run' | 'probe'
export type ScheduleStatus = 'passed' | 'completed' | 'failed' | 'skipped_locked' | 'skipped_offline' | 'skipped_busy' | 'cancelled' | 'needs_confirmation'
export interface ScheduleResult {
  id?: string
  at: string
  status: ScheduleStatus
  reason?: string | null
  error?: string | null
  total_ms?: number | null
  run_id?: string | null
  result_counts?: Record<string, number>
  display_result_counts?: Record<string, number>
  legacy_counts?: boolean
}
export interface Schedule {
  id: string
  name: string
  kind: ScheduleKind
  enabled: boolean
  interval_minutes: number
  max_results: number
  next_run_at: string | null
  last_run_at: string | null
  last_status: ScheduleStatus | null
  source_run_id?: string | null
  needs_confirmation?: boolean; confirmation_reason?: string
  confirmed_worst_requests?: number; confirmed_output_tokens?: number | null
  profile_id?: string | null
  model?: string | null
  config?: RunConfig | null
  history?: ScheduleResult[]
  deleted_at?: string | null
}
export interface ScheduleConfirmation {
  revision: string | null
  config_hash: string
  worst_requests: number
  interval_minutes: number
  accepted: boolean
}
export interface SchedulePreview {
  profile?: Profile | null; judge_profile?: Profile | null
  case_limits?: Record<string, number | null>
  worst_output_tokens?: number | null
  kind: ScheduleKind
  interval_minutes: number
  config: RunConfig | { kind: 'probe'; profile_id: string; model: string }
  requests: number
  worst_requests: number
  warnings: string[]
  confirmation: ScheduleConfirmation
  profile_name?: string | null
  protocol?: Protocol
  model?: string
  pack_version?: string | null
  fingerprint_version?: string | null
}
export interface ScheduleCreate {
  request_id?: string
  name: string
  kind: ScheduleKind
  interval_minutes: number
  enabled: boolean
  max_results: number
  source_run_id?: string
  profile_id?: string
  model?: string
  confirmation?: ScheduleConfirmation
}
export interface SchedulePatch {
  name?: string
  interval_minutes?: number
  enabled?: boolean
  max_results?: number
  confirmation?: ScheduleConfirmation
}
export interface FingerprintRoundSummary {
  model: string; case_id: string; engine: 'dubias' | 'modeltrace'; rounds: number; decided: number
  top: string | null; agree: number; consistency: number; family: string | null; family_agree: number
  mean_probability: number | null; votes: { name: string; count: number }[]
}
export interface FingerprintStatus {
  active: string; engine?: 'dubias' | 'modeltrace'; selected_engine?: FingerprintEngineId
  versions: { id: string; created_at: string; models: number; source: string; commit?: string; sha256?: string; origin?: string; built_at?: string; in_use: boolean; can_delete: boolean; report_count: number }[]
  coverage: string[]; source: string; note: string; families?: { name: string; count: number }[]
}
export interface DubiasCheck { status: 'current' | 'available' | 'error'; available: boolean; current: string; message: string; remote?: { built_at: string; models: number; sha256: string }; error_code?: string }
export interface UpdateCheck { status: 'current' | 'available' | 'error'; commit: string | null; available: boolean; current: string; message: string; error_code?: string }
export interface AppPreferences { font_size: 14 | 16 | 18 | 20; update_proxy_mode: 'system' | 'direct' | 'custom'; update_proxy_url: string; fingerprint_engine: FingerprintEngineId; tokenizer_probe: boolean }
export interface RuntimeInfo { mode: 'docker' | 'native' | 'server'; port: number | null; can_change_port: boolean; can_quit?: boolean; can_open_data_dir?: boolean; port_help: string; data_dir: string }
export interface QuestionPack { id: string; name: string; version: string; hash: string; cases_count: number }

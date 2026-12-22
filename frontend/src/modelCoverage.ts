// 指纹库「模型覆盖」的展示分组。只读 coverage 名单，不改测试请求、指纹算法或后端的可用集合。
// 最新 / 较新 / 较早仅是当前参考库同一系列里版本代号的相对排序，不是官方生命周期判断；
// Claude 的 Opus、Sonnet、Haiku、Fable 是不同定位的系列，分开比较，避免把仍在更新的 Fable 误当成旧款。
// 只有 OFFICIAL_LIFECYCLE 中人工核实过的型号才标记“官方已公布弃用”。

export type CoverageTier = 'latest' | 'recent' | 'unversioned' | 'older' | 'deprecated'

export interface OfficialLifecycle {
  /** 规范化后的型号 ID；不按通配符匹配无关型号。 */
  id: string
  status: 'deprecated'
  note: string
  source: string
  verifiedOn: string
}

export interface CoverageGroup {
  tier: CoverageTier
  label: string
  hint: string
  /** 顶层直接展示；false 表示默认折叠，仍可展开查看并用于测试。 */
  expanded: boolean
  models: string[]
}

// 只登记已在官方弃用文档中核对到的型号；不存在于这里的型号并不代表一定仍受官方支持。
// 2026-12-22 核对：gpt-5.4 本体不在 OpenAI 弃用表，不能仅凭版本号把它标成已下架。
export const OFFICIAL_LIFECYCLE: readonly OfficialLifecycle[] = [
  {
    id: 'gpt-4o', status: 'deprecated',
    note: 'OpenAI 弃用列表列为 Deprecated（替代型号 gpt-6-luna，公布关停日期 2027-01-14）。',
    source: 'https://platform.openai.com/docs/deprecations', verifiedOn: '2026-12-22',
  },
  {
    id: 'gemini-2.5-pro', status: 'deprecated',
    note: 'Google Gemini API 弃用表列为 Deprecated，AI Studio 已不再提供选择，请求转接至 gemini-3.8-flash。',
    source: 'https://ai.google.dev/gemini-api/docs/deprecations', verifiedOn: '2026-12-22',
  },
]

const TIER_ORDER: readonly CoverageTier[] = ['latest', 'recent', 'unversioned', 'older', 'deprecated']
const TIER_META: Record<CoverageTier, { label: string; hint: string; expanded: boolean }> = {
  latest: { expanded: true, label: '最新', hint: '各系列在当前参考库中版本代号最高的一档（Claude 的 Opus、Sonnet、Haiku、Fable 分别比较）。' },
  recent: { expanded: true, label: '较新', hint: '各系列版本代号次高的一档，仍可能是仍在服务的型号。' },
  unversioned: { expanded: true, label: '未标代次', hint: '名称不含可比较的版本代号，保留展示，不自动归为较早型号。' },
  older: { expanded: false, label: '较早代次', hint: '版本代号更早，默认收起以免干扰浏览；不代表已停用或下架，仍可测试。' },
  deprecated: { expanded: false, label: '官方已公布弃用', hint: '仅收录能在官方弃用文档核实的型号；参考数据仍保留，是否可调用取决于服务商。' },
}

interface ModelVersion { familyId: string; familyName: string; value: string; version: [number, number] | null }

/** 把厂商的两种写法对齐，例如 claude-opus-4-6 与 claude-opus-4.6，日期快照后缀不参与比较。 */
export function canonicalModelId(model: string): string {
  const value = model.trim().toLowerCase()
  const claude = /^claude-(opus|sonnet|haiku|fable)-(.+)$/.exec(value)
  if (!claude) return value
  const parts = claude[2]!.split('-')
  if (parts.length > 1 && /^\d{8}$/.test(parts[parts.length - 1]!)) parts.pop()
  return `claude-${claude[1]}-${parts.join('.')}`
}

function pair(match: RegExpExecArray): [number, number] {
  return [Number(match[1]), match[2] ? Number(match[2]) : 0]
}

// 解析一个不带家族前缀的版本代号；不接受 gpt-4o 这类「4o」变体名当成 4.0。
function aliasVersion(text: string): [number, number] | null {
  const match = /^(\d+)(?:\.(\d+))?(?=$|[-/])/.exec(text.trim())
  return match ? pair(match) : null
}

// 只解析常见的「家族 + 版本代号」写法。无法可靠解析就归为未标代次，不猜。
function describe(model: string): ModelVersion {
  const id = canonicalModelId(model)
  const rules: [string, string, RegExp][] = [
    ['gpt', 'GPT', /^gpt-(\d+)(?:\.(\d+))?/ ],
    ['claude-opus', 'Claude Opus', /^claude-opus-(\d+)(?:\.(\d+))?/ ],
    ['claude-sonnet', 'Claude Sonnet', /^claude-sonnet-(\d+)(?:\.(\d+))?/ ],
    ['claude-haiku', 'Claude Haiku', /^claude-haiku-(\d+)(?:\.(\d+))?/ ],
    ['claude-fable', 'Claude Fable', /^claude-fable-(\d+)(?:\.(\d+))?/ ],
    ['gemini', 'Gemini', /^gemini-(\d+)(?:\.(\d+))?/ ],
    ['grok', 'Grok', /^grok-(\d+)(?:\.(\d+))?/ ],
    ['deepseek', 'DeepSeek', /^deepseek-v(\d+)(?:\.(\d+))?/ ],
    ['glm', 'GLM', /^glm-(\d+)(?:\.(\d+))?/ ],
    ['qwen', 'Qwen', /^qwen(\d+)(?:\.(\d+))?/ ],
    ['kimi', 'Kimi', /^kimi-k(\d+)(?:\.(\d+))?/ ],
    ['hunyuan', 'Hunyuan', /^hy(\d+)/ ],
    ['muse', 'Muse', /^muse-[a-z]+-(\d+)(?:\.(\d+))?/ ],
    ['mimo', 'MiMo', /^mimo-v(\d+)(?:\.(\d+))?/ ],
    ['step', 'Step', /^step-(\d+)(?:\.(\d+))?/ ],
    ['seed', 'Seed', /^seed-(\d+)(?:\.(\d+))?/ ],
    ['minimax', 'MiniMax', /^minimax-m(\d+)(?:\.(\d+))?/ ],
    ['mistral', 'Mistral', /^mistral-(\d+)(?:\.(\d+))?/ ],
    ['swe', 'SWE', /^swe-(\d+)(?:\.(\d+))?/ ],
    ['ergo', 'Ergo', /^ergo-(\d+)(?:\.(\d+))?/ ],
  ]
  for (const [familyId, familyName, pattern] of rules) {
    const match = pattern.exec(id)
    if (!match) continue
    // sdk 的 display_name 可用斜杠附上同一条目的另一个型号（例如 gpt-6-astra/6.1-sol）。
    // 此时取明确列出的最高版本，用于本库内的相对分档；原始展示名始终不拆不改。
    const boundary = id.charAt(match[0].length)
    if (boundary && !['-', '/'].includes(boundary)) return { familyId, familyName, value: id, version: null }
    let version = pair(match)
    const slash = id.indexOf('/', match[0].length)
    if (slash >= 0) {
      for (const alias of id.slice(slash + 1).split('/')) {
        const next = aliasVersion(alias)
        if (next && (next[0] > version[0] || (next[0] === version[0] && next[1] > version[1]))) version = next
      }
    }
    return { familyId, familyName, value: id, version }
  }
  return { familyId: 'other', familyName: '其他', value: id, version: null }
}

/** 原始名单每项恰好分到一组一次；返回的 models 仍是原始 ID，不修改传入数组。 */
export function groupModelCoverage(models: readonly string[]): CoverageGroup[] {
  const official = new Map(OFFICIAL_LIFECYCLE.map(entry => [entry.id, entry]))
  const described = models.map(model => ({ model, ...describe(model), official: official.get(canonicalModelId(model)) }))
  // 只按本库实际出现的版本分档：最高一档为最新，次高一档为较新。
  // 不预设相邻小版本一定存在，也不把缺少次高版本就当成下架证据。
  const ranks = new Map<string, [number, number][]>()
  for (const item of described) {
    if (!item.version || item.official?.status === 'deprecated') continue
    const list = ranks.get(item.familyId) || []
    if (!list.some(value => value[0] === item.version![0] && value[1] === item.version![1])) list.push(item.version)
    ranks.set(item.familyId, list)
  }
  for (const list of ranks.values()) list.sort((a, b) => b[0] - a[0] || b[1] - a[1])
  function tierOf(item: ModelVersion): CoverageTier {
    if (!item.version) return 'unversioned'
    // 同一版本的多个变体（如 Flash / Pro / 日期快照）属于同一档，一并展示。
    const list = ranks.get(item.familyId)! // 至少包含自己的版本，除非已归入官方弃用
    if (list.length && item.version[0] === list[0]![0] && item.version[1] === list[0]![1]) return 'latest'
    if (list.length > 1 && item.version[0] === list[1]![0] && item.version[1] === list[1]![1]) return 'recent'
    return 'older'
  }
  const buckets = new Map<CoverageTier, string[]>(TIER_ORDER.map(tier => [tier, []]))
  for (const item of described) {
    let tier: CoverageTier
    if (item.official?.status === 'deprecated') tier = 'deprecated'
    else if (!item.version) tier = 'unversioned'
    else tier = tierOf(item)
    buckets.get(tier)!.push(item.model)
  }
  return TIER_ORDER.map(tier => ({ tier, ...TIER_META[tier], models: buckets.get(tier)! }))
}

export function officialLifecycle(model: string): OfficialLifecycle | undefined {
  const id = canonicalModelId(model)
  return OFFICIAL_LIFECYCLE.find(entry => entry.id === id)
}
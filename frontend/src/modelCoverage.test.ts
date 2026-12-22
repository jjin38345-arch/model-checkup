// @ts-nocheck
// 输入取自 2026-12-22 本机已激活指纹数据的只读副本：Dubias 88 个、ModelTrace 23 个。
// 与后端 coverage 一致使用 display_name，包含 SWE-2.1 和复合名称 gpt-6-astra/6.1-sol。
// 这是当时版本的回归夹具，不是对仓库内置旧数据或未来在线更新的断言。
import { describe, expect, it } from 'vitest'
import { OFFICIAL_LIFECYCLE, canonicalModelId, groupModelCoverage, officialLifecycle } from './modelCoverage'

const DUBIAS = ["claude-haiku-4.5","claude-sonnet-4.6","claude-sonnet-5","claude-opus-4.6","claude-opus-4.7","claude-opus-4.8","claude-opus-5","claude-fable-5.1","claude-fable-5","gemini-2.5-pro","gemini-3.1-pro-preview","gemini-3.5-flash","gemini-3.6-flash","gemini-3.7-flash","gemini-3.8-flash","grok-4.5","grok-4.6","gpt-4o","glm-5.2","glm-5.3","qwen3.8-max-0902","qwen3.8-27b","kimi-k3","hy4-preview","muse-spark-1.2","muse-spark-1.3","kimi-k2.8-preview","grok-4.7","mimo-v2.5","mimo-v2.5-pro","mimo-v2.6-flash","mimo-v2.6-pro","step-5-preview","claude-opus-5.5","gpt-6-luna","glm-5.3-flashx","glm-5.3-flash","deepseek-v4.1-flash","deepseek-v4-flash","deepseek-v4-pro-0813","deepseek-v4-pro","deepseek-v4-flash-0731","deepseek-v3.2","gpt-6-sol","claude-sonnet-5.5","gpt-6-astra/6.1-sol","gpt-5.4","gpt-5.5","gpt-5.6-sol","gpt-5.6-terra","gpt-5.6-luna","seed-2.0-mini","seed-2.0-lite","qwen3.8-omni-flash","seed-2.1-turbo","qwen3.8-flash","claude-haiku-5.5","muse-wonder","deepseek-v4.1-flash-1017","kimi-k3.1-pro","gemini-3.5-flash-lite","minimax-m3.1-flash","gpt-6.1-terra","muse-ember","claude-fable-5.2","gemini-4-carbon","gemini-4-argon","gemini-4-hydrogen","gpt-6.2-sol","gpt-6.2-astra","gemini-4-neon","hy4","hy4-flash","glm-5.4","SWE-2.1","qwen4-max","step-5","ergo-1.0","minimax-m4","qwen4-35b-a3b","muse-ember-1.1","gpt-6.3-astra","deepseek-v4.1-flash-1214","gemini-helium","claude-opus-5.6","claude-sonnet-5.6","mistral-5-flash","mistral-5-nano"] as const
const MODELTRACE = ["gpt-5.4","gpt-5.5","gpt-5.6-sol","gpt-5.6-terra","gpt-5.6-luna","gpt-6-astra","gpt-6-sol","gpt-6-luna","gpt-6.1-sol","gpt-6.1-terra","gpt-6.2-astra","gpt-6.2-sol","gpt-6.3-astra","claude-haiku-4-5-20251001","claude-sonnet-4-6","claude-sonnet-5","claude-opus-4-6","claude-opus-4-7","claude-opus-4-8","claude-opus-5","claude-opus-5-5","claude-sonnet-5-5","claude-haiku-5-5"] as const
function bucket(models, tier) { return groupModelCoverage(models).find(group => group.tier === tier).models }
function assertPartition(source) {
  const groups = groupModelCoverage(source)
  expect(groups.flatMap(group => group.models).length).toBe(source.length)
  expect(new Set(groups.flatMap(group => group.models))).toEqual(new Set(source))
  for (const model of source) expect(groups.filter(group => group.models.includes(model))).toHaveLength(1)
  return groups
}

describe('指纹库模型覆盖的展示分层', () => {
  it('本次读取的本机指纹快照（Dubias 88 个）全部保留，默认收起旧代与已核实弃用的型号', () => {
    const groups = assertPartition(DUBIAS)
    const visible = groups.filter(group => group.expanded).flatMap(group => group.models)
    const hidden = groups.filter(group => !group.expanded).flatMap(group => group.models)
    expect(groups.map(group => [group.tier, group.models.length])).toEqual([['latest', 31], ['recent', 26], ['unversioned', 3], ['older', 26], ['deprecated', 2]])
    expect(visible).toHaveLength(60)
    expect(hidden).toHaveLength(28)
    expect(bucket(DUBIAS, 'latest')).toEqual(expect.arrayContaining(['gpt-6.3-astra', 'hy4', 'SWE-2.1', 'deepseek-v4.1-flash', 'deepseek-v4.1-flash-1214']))
    expect(bucket(DUBIAS, 'older')).toContain('gpt-6-astra/6.1-sol')
    expect(bucket(DUBIAS, 'latest')).toEqual(expect.arrayContaining(['claude-opus-5.6', 'claude-sonnet-5.6', 'claude-fable-5.2', 'claude-haiku-5.5']))
    expect(bucket(DUBIAS, 'recent')).toEqual(expect.arrayContaining(['gpt-6.2-sol', 'claude-opus-5.5', 'claude-sonnet-5.5', 'claude-fable-5.1', 'claude-haiku-4.5', 'gemini-3.8-flash', 'deepseek-v4-flash']))
    expect(bucket(DUBIAS, 'older')).toEqual(expect.arrayContaining(['claude-opus-4.6', 'claude-sonnet-4.6', 'claude-sonnet-5', 'claude-fable-5']))
    expect(bucket(DUBIAS, 'latest')).not.toContain('claude-fable-5.1')
    expect(hidden).not.toContain('claude-fable-5.2')
    expect(bucket(DUBIAS, 'unversioned')).toEqual(['muse-wonder', 'muse-ember', 'gemini-helium'])
    expect(bucket(DUBIAS, 'latest')).not.toContain('gpt-5.4')
    expect(bucket(DUBIAS, 'deprecated')).toEqual(['gemini-2.5-pro', 'gpt-4o'])
    for (const old of ['gpt-5.4', 'gpt-5.5', 'gpt-4o', 'gemini-2.5-pro', 'claude-opus-4.6', 'gemini-3.1-pro-preview', 'deepseek-v3.2', 'glm-5.2', 'grok-4.5']) expect(hidden).toContain(old)
  })
  it('本次读取的本机指纹快照（ModelTrace 23 个）全部保留，两种 Claude 命名都识别', () => {
    const groups = assertPartition(MODELTRACE)
    expect(groups.map(group => [group.tier, group.models.length])).toEqual([['latest', 4], ['recent', 5], ['unversioned', 0], ['older', 14], ['deprecated', 0]])
    expect(bucket(MODELTRACE, 'latest')).toEqual(['gpt-6.3-astra', 'claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5'])
    expect(bucket(MODELTRACE, 'recent')).toEqual(expect.arrayContaining(['gpt-6.2-astra', 'gpt-6.2-sol', 'claude-opus-5', 'claude-sonnet-5', 'claude-haiku-4-5-20251001']))
    expect(bucket(MODELTRACE, 'recent')).toHaveLength(5)
    const hidden = groups.filter(group => !group.expanded).flatMap(group => group.models)
    expect(hidden).toEqual(expect.arrayContaining(['gpt-5.4', 'gpt-5.5', 'gpt-6-astra', 'claude-opus-4-6', 'claude-sonnet-4-6']))
    expect(hidden).not.toContain('claude-haiku-4-5-20251001')
    expect(bucket(MODELTRACE, 'latest')).not.toContain('claude-opus-4-6')
    expect(canonicalModelId('claude-haiku-4-5-20251001')).toBe('claude-haiku-4.5')
    expect(canonicalModelId('claude-opus-4-6')).toBe('claude-opus-4.6')
    expect(canonicalModelId('claude-haiku-4-5-20251001')).toBe('claude-haiku-4.5')
    expect(canonicalModelId('claude-opus-4.6')).toBe('claude-opus-4.6')
  })
})

describe('官方生命周期元数据与边界', () => {
  it('只把官方核实过的条目称为已公布弃用，不按版本号猜测', () => {
    expect(OFFICIAL_LIFECYCLE.map(entry => entry.id).sort()).toEqual(['gemini-2.5-pro', 'gpt-4o'])
    for (const entry of OFFICIAL_LIFECYCLE) { expect(entry.source.startsWith('https://')).toBe(true); expect(entry.verifiedOn).toMatch(/^\d{4}-\d{2}-\d{2}$/) }
    expect(officialLifecycle('gpt-5.4')).toBeUndefined()
    expect(officialLifecycle('gpt-5.5')).toBeUndefined()
    expect(officialLifecycle('gemini-3.1-pro-preview')).toBeUndefined()
    expect(officialLifecycle('gpt-4o')).toBeTruthy()
    expect(officialLifecycle('gpt-4o-2024-08-06')).toBeUndefined()
    for (const entry of OFFICIAL_LIFECYCLE) { expect(entry.note.length).toBeGreaterThan(10); expect(entry.source).toContain('deprecations') }
    expect(bucket(['gpt-4o-2024-08-06', 'gpt-4o'], 'deprecated')).toEqual(['gpt-4o'])
    expect(bucket(['gpt-4o', 'gpt-5.4', 'gpt-5.2'], 'deprecated')).toEqual(['gpt-4o'])
    expect(bucket(['gpt-4o'], 'latest')).toEqual([])
  })
  it('相对分档按本次名单实际出现的版本：最高最新、次高较新，其余较早', () => {
    expect(bucket(['grok-9.9', 'grok-9.8'], 'latest')).toEqual(['grok-9.9'])
    expect(bucket(['grok-9.9', 'grok-9.8'], 'recent')).toEqual(['grok-9.8'])
    expect(bucket(['grok-9.9', 'grok-9.8'], 'unversioned')).toEqual([])
    expect(bucket(['vendor-x-9.9', 'vendor-x-9.8'], 'unversioned')).toEqual(['vendor-x-9.9', 'vendor-x-9.8'])
    expect(groupModelCoverage(['gpt-6']).filter(group => group.models.length).map(group => group.tier)).toEqual(['latest'])
    expect(bucket(['gpt-6.3', 'gpt-6.1'], 'latest')).toEqual(['gpt-6.3'])
    expect(bucket(['gpt-6.3', 'gpt-6.1'], 'recent')).toEqual(['gpt-6.1'])
    // 只有两段版本代号才参与代次比较；第三段以下归未标代次并保持可见，不凭猜测分类。
    expect(bucket(['gpt-6.3', 'gpt-5.4.2'], 'unversioned')).toEqual(['gpt-5.4.2'])
    expect(bucket(['gpt-6.3', 'gpt-6.1', 'gpt-5.4.2'], 'unversioned')).toEqual(['gpt-5.4.2'])
    expect(bucket(['gpt-6.3', 'gpt-5.4.2'], 'recent')).toEqual([])
    expect(bucket(['gpt-6.3', 'gpt-6.1', 'gpt-5.9'], 'older')).toEqual(['gpt-5.9'])
    expect(bucket(['gpt-6.3', 'gpt-6.1', 'gpt-5.9'], 'recent')).toEqual(['gpt-6.1'])
    expect(bucket(['gpt-6.3', 'gpt-6.2', 'gpt-6.1'], 'older')).toEqual(['gpt-6.1'])
  })
  it('同版本多种变体和日期快照保留；不认识的命名放未标代次组而不是静默丢弃', () => {
    const ids = ['grok-4.6-flash', 'grok-4.6-mini', 'grok-4.6', 'grok-4.5', 'mystery-model', 'acme-next', 'hy4-preview', 'hy4-flash', 'hy4', 'Gemini-Pro', 'gpt-6.3-astra', 'gpt-6.3-astra']
    const groups = assertPartition(ids)
    expect(groups.find(group => group.tier === 'latest').models).toEqual(['grok-4.6-flash', 'grok-4.6-mini', 'grok-4.6', 'hy4-preview', 'hy4-flash', 'hy4', 'gpt-6.3-astra', 'gpt-6.3-astra'])
    expect(groups.find(group => group.tier === 'unversioned').models).toEqual(['mystery-model', 'acme-next', 'Gemini-Pro'])
    expect(groups.find(group => group.tier === 'unversioned').expanded).toBe(true)
    expect(groups.find(group => group.tier === 'recent').models).toEqual(['grok-4.5'])
  })
  it('不修改传入数组；空名单返回空各组，不会误报模型数量', () => {
    const source = Object.freeze([...DUBIAS])
    const snapshot = [...source]
    const groups = groupModelCoverage(source)
    expect(source).toEqual(snapshot)
    expect(new Set(groups.flatMap(group => group.models))).toEqual(new Set(source))
    expect(groups.flatMap(group => group.models)).toHaveLength(source.length)
    const empty = groupModelCoverage([])
    expect(empty.map(group => group.tier)).toEqual(['latest', 'recent', 'unversioned', 'older', 'deprecated'])
    expect(empty.every(group => group.models.length === 0)).toBe(true)
    expect(bucket(['', 'gpt-5.4'], 'unversioned')).toEqual([''])
    expect(bucket(['', 'gpt-5.4'], 'latest')).toEqual(['gpt-5.4'])
    expect(groupModelCoverage(['UNKNOWN-vendor-model']).find(group => group.tier === 'unversioned').models).toEqual(['UNKNOWN-vendor-model'])
  })
})
describe('展示层额外边界', () => {
  it('复合展示名按实际列出的最高版本比较，原始标签原样保留', () => {
    expect(bucket(['gpt-6-astra/6.1-sol', 'gpt-6', 'gpt-5.9'], 'latest')).toEqual(['gpt-6-astra/6.1-sol'])
    expect(bucket(['gpt-6-astra/6.1-sol', 'gpt-6', 'gpt-5.9'], 'recent')).toEqual(['gpt-6'])
    expect(bucket(['gpt-6-astra/6.1-sol', 'gpt-6', 'gpt-5.9'], 'older')).toEqual(['gpt-5.9'])
    expect(bucket(['gpt-6-astra/6.1-sol', 'gpt-6.3-astra'], 'recent')).toEqual(['gpt-6-astra/6.1-sol'])
    expect(bucket(['gpt-6-astra/6.1-sol', 'gpt-6.3-astra'], 'older')).toEqual([])
    expect(bucket(['gpt-6-astra/6.1-sol'], 'latest')).toEqual(['gpt-6-astra/6.1-sol'])
    expect(bucket(['SWE-2.1', 'swe-2.0'], 'latest')).toEqual(['SWE-2.1'])
  })
  it('看起来像版本但带不支持后缀的字符名不瞎归类', () => {
    // gpt-4o 已人工核实弃用，优先进入官方弃用组，不参与版本分档。
    expect(bucket(['gpt-4o', 'gpt-4.1', 'gpt-6.3'], 'deprecated')).toEqual(['gpt-4o'])
    expect(bucket(['gpt-4o', 'gpt-4.1', 'gpt-6.3'], 'older')).toEqual([])
    // 4o 中的 o 不是 .0；若仅按前缀截断就会误把它当成 gpt-4.0 去比较。
    expect(bucket(['gpt-6.3', 'gpt-4o-test', 'gpt-4.1'], 'unversioned')).toEqual(['gpt-4o-test'])
    expect(bucket(['gpt-6.3', 'gpt-4o-test', 'gpt-4.1'], 'latest')).toEqual(['gpt-6.3'])
    expect(bucket(['gpt-6.3', 'gpt-4o-test', 'gpt-4.1'], 'recent')).toEqual(['gpt-4.1'])
  })
})
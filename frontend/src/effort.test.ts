import { describe, expect, it } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import EffortSelect from './components/EffortSelect.vue'
import type { EffortLevels, Protocol } from './types'

const levels: EffortLevels = {
  levels: ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'],
  messages: ['low', 'medium', 'high', 'xhigh', 'max'],
  labels: { high: '高' },
  models: { 'gpt-6.3-astra': ['max', 'xhigh', 'high', 'medium', 'low'], 'demo': ['high', 'none'], 'vendor/demo:lite': ['low'] },
}
function render(model: string, protocol: Protocol = 'chat', modelValue?: string) {
  return renderToString(createSSRApp(EffortSelect, { model, protocol, levels, modelValue }))
}

describe('按原始模型名选择推理档位', () => {
  it.each(['gpt-6.3-astra', 'openai/gpt-6.3-astra', 'OpenAI/GPT-6.3-ASTRA:free'])('识别 %s 且默认选中不指定', async model => {
    const html = await render(model)
    expect(html).toContain(model)
    expect(html).toMatch(/<option[^>]*selected[^>]*>默认（不指定）<[/]option>/)
    expect(html.match(/<option /g)).toHaveLength(6)
    expect(html).toContain('高 · high')
    expect(html).not.toContain('value="minimal"')
    expect(html).not.toContain('未收录')
  })
  it('完整名称优先于基础型号，保留不同路由的档位', async () => {
    const html = await render('vendor/demo:lite', 'responses', 'low')
    expect(html).toContain('value="low"')
    expect(html).not.toContain('value="high"')
    expect(html).not.toMatch(/<option[^>]*selected[^>]*>默认/)
  })
  it('先识别型号再过滤 Messages，未知型号也只展示协议支持的档位', async () => {
    const known = await render('vendor/DEMO:free', 'messages')
    expect(known.match(/<option /g)).toHaveLength(2)
    expect(known).not.toContain('value="none"')
    const unknown = await render('vendor/unknown', 'messages')
    expect(unknown.match(/<option /g)).toHaveLength(6)
    expect(unknown).toContain('未收录')
    expect(unknown).not.toContain('value="minimal"')
  })
  it('参考表未就绪时仍显示默认选项', async () => {
    const html = await renderToString(createSSRApp(EffortSelect, { model: 'test', protocol: 'chat', levels: null }))
    expect(html.match(/<option /g)).toHaveLength(1)
    expect(html).toMatch(/<option[^>]*selected[^>]*>默认/)
  })
})

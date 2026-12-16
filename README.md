# 模型检测 · Model Checkup

本地运行的大模型测试工具。填入 Base URL 和 API Key，一次跑完能力题、行为指纹、兼容性和测速，结果分项给出，不合成一个“IQ 分”。行为指纹可识别 GPT、Claude、Gemini、Grok、DeepSeek、Qwen、GLM、Kimi 等 17 个家族的 84 个模型。

[下载最新版](https://github.com/jjin38345-arch/model-checkup/releases/latest) · [快速上手](#快速上手) · [功能](#功能) · [支持的模型](#支持检测的模型) · [更新日志](CHANGELOG.md) · [反馈问题](https://github.com/jjin38345-arch/model-checkup/issues)

## 功能

- **常用四项一键测** —— 鹈鹕骑车动画、模型行为指纹、经典糖果题、gpt-6.3-astra专用检测；秦始皇复杂场景耗时长、费用高，放在「其他测试」里按需选
- **28 个测试项目** —— 推理、数学、幻觉、协议兼容、测速、SVG 绘图、看图、代码阅读、长上下文；客观题可以自己改标题、题面和答案，随时恢复原题
- **gpt-6.3-astra专用检测** —— 向 gpt-6.3-astra 发一次 persistent（effort=disabled）请求，被拒绝即疑似降智路由，单次请求、不用等生成，型号和参数可自己改（思路来自 [@awe0_io](https://x.com/awe0_io)）
- **行为指纹** —— 默认用 [Dubias](https://github.com/Ikaleio/dubias) 参考库（17 个模型家族、84 个模型），也可选 [ModelTrace](https://github.com/xqy2006/ModelTrace) 或两个都跑；在「指纹库」页一键切换；多轮测试自动汇总一致率，可选分词器探测
- **作品直接看** —— SVG 图片和 HTML 动画在报告里直接展示，可人工打分，也可让另一个模型当裁判；生成慢的作品题会等足时间（秦始皇最长 60 分钟，可自行调整）
- **测试连接（探活）** —— 在密钥管理里一键给某个模型发 "hi"，几秒看出接口通不通、模型回不回，并记下最近一次结果
 - **模型列表本地缓存** —— 每把密钥获取过的模型列表会保存在本机，之后选中密钥自动显示，点击「重新获取」才更新
- **失败一键重试** —— 只重跑失败的项目，已成功的不重复请求；报错显示上游原始内容（自动隐藏密钥），方便排查
- **多模型对比与记录管理** —— 同一份报告横向比较，支持导出 JSON / CSV；测试记录显示所用密钥，可搜索、全选批量删除、自动刷新
- **密钥只存本地** —— API Key 加密保存在本机，不上传、不回显

## 支持检测的模型

**能力题、兼容性、测速、作品类测试**：任何兼容 OpenAI Chat Completions、OpenAI Responses 或 Anthropic Messages 协议的模型都能测，包括中转站和本地部署的模型。

**行为指纹（判断接口背后可能是哪个模型）**：只能识别参考库里收录的模型。内置 Dubias 参考库（2026-12-11 版）共 17 个家族、84 个模型：

| 家族 | 数量 | 模型 |
|---|---:|---|
| GPT | 13 | `gpt-4o`、`gpt-6-luna`、`gpt-6-sol`、`gpt-6-astra/6.1-sol`、`gpt-5.4`、`gpt-5.5`、`gpt-5.6-sol`、`gpt-5.6-terra`、`gpt-5.6-luna`、`gpt-6.1-terra`、`gpt-6.2-sol`、`gpt-6.2-astra`、`gpt-6.3-astra` |
| Claude | 13 | `claude-haiku-4.5`、`claude-sonnet-4.6`、`claude-sonnet-5`、`claude-opus-4.6`、`claude-opus-4.7`、`claude-opus-4.8`、`claude-opus-5`、`claude-fable-5.1`、`claude-fable-5`、`claude-opus-5.5`、`claude-sonnet-5.5`、`claude-haiku-5.5`、`claude-fable-5.2` |
| Gemini | 11 | `gemini-2.5-pro`、`gemini-3.1-pro-preview`、`gemini-3.5-flash`、`gemini-3.6-flash`、`gemini-3.7-flash`、`gemini-3.8-flash`、`gemini-3.5-flash-lite`、`gemini-4-carbon`、`gemini-4-argon`、`gemini-4-hydrogen`、`gemini-4-neon` |
| Grok | 3 | `grok-4.5`、`grok-4.6`、`grok-4.7` |
| DeepSeek | 7 | `deepseek-v4.1-flash`、`deepseek-v4-flash`、`deepseek-v4-pro-0813`、`deepseek-v4-pro`、`deepseek-v4-flash-0731`、`deepseek-v3.2`、`deepseek-v4.1-flash-1017` |
| Qwen（通义千问） | 6 | `qwen3.8-max-0902`、`qwen3.8-27b`、`qwen3.8-omni-flash`、`qwen3.8-flash`、`qwen4-max`、`qwen4-35b-a3b` |
| GLM（智谱） | 5 | `glm-5.2`、`glm-5.3`、`glm-5.3-flashx`、`glm-5.3-flash`、`glm-5.4` |
| Kimi（月之暗面） | 3 | `kimi-k3`、`kimi-k2.8-preview`、`kimi-k3.1-pro` |
| MiMo（小米） | 4 | `mimo-v2.5`、`mimo-v2.5-pro`、`mimo-v2.6-flash`、`mimo-v2.6-pro` |
| Muse | 5 | `muse-spark-1.2`、`muse-spark-1.3`、`muse-wonder`、`muse-ember`、`muse-ember-1.1` |
| Hunyuan（混元） | 3 | `hy4-preview`、`hy4`、`hy4-flash` |
| Seed（字节跳动） | 3 | `seed-2.0-mini`、`seed-2.0-lite`、`seed-2.1-turbo` |
| Step（阶跃） | 2 | `step-5-preview`、`step-5` |
| MiniMax | 2 | `minimax-m3.1-flash`、`minimax-m4` |
| openPangu（盘古） | 2 | `openpangu-2.0-flash`、`openpangu-2.0-pro` |
| SWE | 1 | `SWE-2.1` |
| Amazon Ergo | 1 | `ergo-1.0` |

- 参考库可以在「指纹库」页面在线更新，更新后收录的模型以页面显示为准。
- 不在库里的模型，Dubias 也会给出一个「最像」的候选，所以排名不能当作身份证明。
- 选用 ModelTrace 引擎时只覆盖 GPT 和 Claude 两个家族（22 个模型），库外模型会直接拒判。
- 分词器探测（可选）收录 62 类开源分词器，用来核对上游的分词器是否和所填模型相符。

## 截图

**开始测试**：常用四项置顶，作品类题目标出最长等待时间

![开始测试：常用四项、连接与模型、本次检测预览](docs/images/start.png)

**检测结果**：概览、逐题结果、动画作品直接播放、专用检测结论、Dubias 指纹候选与逐样本诊断

<p align="center"><img src="docs/images/report.png" alt="检测结果：鹈鹕动画、糖果题、gpt-6.3-astra专用检测、Dubias 行为指纹" width="560"></p>

## 赞助

> <img src="docs/images/maxdle.png" height="20" align="absmiddle"> **[Maxdle](https://maxdle.com/register?aff=C3WXYGQ4VNNY)** · 多模型 API 中转
>
> 自营 GPT 渠道，不降智GPT 倍率 0.13，轮询检测，降智账号自动踢出；1:1 充值，缓存命中率 90%+。也提供 Claude、Grok、DeepSeek 等模型。

## 快速上手

**Windows 免安装版**

1. 从 [Releases](https://github.com/jjin38345-arch/model-checkup/releases/latest) 下载 `ModelCheckup-x.y.z-windows-x64.zip`
2. 解压到**纯英文路径**（如 `D:\Tools\ModelCheckup`），双击 `ModelCheckup.exe`
3. 浏览器自动打开，设置口令 → 添加密钥 → 获取模型 → 开始测试

首次运行 Windows 可能提示“未知发布者”，点「更多信息 → 仍要运行」。数据保存在程序旁的 `data` 文件夹。

**Docker**

```sh
docker compose up -d --build
```

打开 <http://127.0.0.1:8789>。数据保存在命名卷 `model-bench_model_bench_data`。

## 声明

- 测试结果仅供参考。指纹排名和置信度只在参考库内比较，不是模型身份认证；库里没有的模型也可能被归到“最像”的候选（ModelTrace 会直接拒判）。分词器一致也不能证明身份。
- gpt-6.3-astra专用检测依赖 OpenAI 当前的路由行为，只对 gpt-6.3-astra 有效；中转站若丢弃或改写推理参数，结果不可信。
- 测试题目会发送到你配置的模型服务，按该服务的规则计费。
- 只监听本机地址，没有遥测；请勿直接暴露到公网。

## 致谢

- [Ikaleio/dubias](https://github.com/Ikaleio/dubias)：默认指纹引擎、参考库与分词器探测算法（MIT）
- [xqy2006/ModelTrace](https://github.com/xqy2006/ModelTrace)：行为指纹引擎与指纹库（MIT）
- 功能设计参考了 CodexRadar、ModelTool、Hvoy AI，未使用其题库或检测算法

## 开发

构建、打包与目录说明见 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)。

## 许可证

[MIT](LICENSE)。原创题目和题图为 CC0-1.0；经典糖果题来自用户提供，不在 CC0 范围内。

# 模型检测 · Model Checkup

本地运行的大模型测试工具。填入 Base URL 和 API Key，一次跑完能力题、行为指纹、兼容性和测速，结果分项给出，不合成一个“IQ 分”。内置 Dubias 基线可识别 GPT、Claude、Gemini、Grok、DeepSeek、Qwen、GLM、Kimi、Mistral 等 17 个家族的 89 个模型；当前参考库以「指纹库」页面为准。

[下载最新版](https://github.com/jjin38345-arch/model-checkup/releases/latest) · [快速上手](#快速上手) · [功能](#功能) · [支持的模型](#支持检测的模型) · [更新日志](CHANGELOG.md) · [反馈问题](https://github.com/jjin38345-arch/model-checkup/issues)

## 功能

- **配色主题** —— 在「设置 → 配色主题」选择暖樱、海盐、松林、暮紫、琥珀，点选立即生效并记住选择；每套都有浅色与深色外观
- **动态特效可控** —— 「设置 → 界面显示 → 动态特效」可选跟随系统、强制开启或减少动态效果；概览卡片图标、呼吸光与侧栏状态点保留柔和动效
- **概览首页** —— 默认进入概览，汇总已配置连接、启用中的计划、当前指纹库和可选测试项目，并列出最近测试摘要；暖色界面支持明暗主题和键盘操作
- **常用四项一键测** —— 鹈鹕骑车动画、模型行为指纹、经典糖果题、gpt-6.3-astra专用检测；秦始皇复杂场景耗时长、费用高，放在「其他测试」里按需选
- **28 个测试项目** —— 推理、数学、幻觉、协议兼容、测速、SVG 绘图、看图、代码阅读、长上下文；客观题可改标题、题面和答案，随时恢复原题
- **gpt-6.3-astra专用检测** —— 发一次 reasoning effort=disabled 的请求，被拒绝即疑似降智路由；单次请求、不用等生成，型号和参数可改（思路来自 [@awe0_io](https://x.com/awe0_io)）
- **行为指纹** —— 默认用 [Dubias](https://github.com/Ikaleio/dubias) 参考库（17 个家族、89 个模型），也可选 [ModelTrace](https://github.com/xqy2006/ModelTrace) 或两个都跑；在「指纹库」页一键切换；多轮测试自动汇总一致率，可选分词器探测
- **作品直接看** —— SVG 图片和 HTML 动画在报告里直接展示；静态 SVG 可人工打分或让另一个模型当裁判，HTML 动画只进行人工评审；慢作品题可调最长等待时间（1–120 分钟）
- **鹈鹕校验码水印 · 推理档位** —— 鹈鹕动画可要求在画面右下角显示随机或自定义校验码，报告提示静态文字匹配情况，画面显示请看预览；开始页可按模型选择推理档位（不同模型支持的档位不同）
- **测试连接（探活）** —— 给某个模型发一条 "hi"，几秒看出接口通不通、模型回不回，并记下最近一次结果；测试中可以随时关闭取消
- **模型列表本地缓存** —— 每把密钥获取过的模型列表会保存在本机，之后选中密钥自动显示，点击「重新获取」才更新
- **失败一键重试** —— 只重跑失败的项目，已成功的不重复请求；报错显示上游原始内容（自动隐藏密钥），方便排查
- **整份重测与定时测试** —— 可把已有报告的全部模型和题目重跑为新报告，保留原记录（原报告不动，新报告标注来源）；定时页面可设固定间隔探活或整份重测计划，默认暂停，所有启用入口统一确认频率和最坏请求量，锁库、离线或任务繁忙时跳过不补跑。归档计划会停止执行并保留计划快照、调度历史和报告；活跃计划引用的密钥需先归档计划才能编辑或删除
- **历史分页与归档统计** —— 测试记录按摘要分页，支持服务端搜索、状态筛选、跨页选择和批量删除；超过 200 条也不会被自动清理。定时页显示近期成功率、平均耗时和最近成功时间，并区分“流程完成”和“逐题通过”
- **指纹自动补采** —— 每个引擎先取 3 条样本；遇到请求失败、拒答、截断或有效数字不足时只补缺失的样本，凑齐 3 条有效即停，最多尝试 6 条
- **多模型对比与记录管理** —— 同一份报告横向比较，支持导出 JSON / CSV；测试记录显示所用密钥，可搜索、筛选、跨页选择、批量删除和自动刷新
- **离线重新判分** —— 按最新规则重新评阅报告里已保存的客观题回答，先预览再确认，不重新取题、不请求模型、不改变原回答；逐项保留前后结果、规则版本、时间和来源，人工、指纹、测速、作品及请求错误等项目保持原结果
- **一致性备份** —— 「设置 → 数据与备份」可导出 SQLite 一致性快照和受控数据文件，Windows 免安装版还可打开数据目录；备份含加密密钥配置和明文报告，必须按私人数据保管
- **密钥只存本地** —— API Key 加密保存在本机，不上传、不回显；题目与回答等测试记录目前以明文保存在本机，请妥善保护数据目录、Docker 数据卷和备份文件

## 支持检测的模型

**能力题、兼容性、测速、作品类测试**：任何兼容 OpenAI Chat Completions、OpenAI Responses 或 Anthropic Messages 协议的模型都能测，包括中转站和本地部署的模型。

**行为指纹（判断接口背后可能是哪个模型）**：只能识别参考库里收录的模型。下表是内置 Dubias 基线（2026-12-22 版，评分内核 SDK 0.4.0），共 17 个家族、89 个模型；在线更新或切换版本后的实际覆盖以「指纹库」页面为准，不要求本表随在线更新自动变化。重点近期型号加粗，较早的型号已折叠到表格下方：

| 家族 | 数量 | 近期模型 |
|---|---:|---|
| GPT | 13 | `gpt-6-luna`、`gpt-6-sol`、`gpt-6-astra`、**`gpt-6.2-sol`**、**`gpt-6.2-astra`**、**`gpt-6.3-astra`** |
| Claude | 15 | `claude-sonnet-4.6`、`claude-sonnet-5`、`claude-opus-5`、`claude-fable-5.1`、**`claude-opus-5.5`**、**`claude-sonnet-5.5`**、**`claude-haiku-5.5`**、**`claude-fable-5.2`**、**`claude-opus-5.6`**、**`claude-sonnet-5.6`** |
| Gemini | 12 | `gemini-3.7-flash`、`gemini-3.8-flash`、**`gemini-4-carbon`**、**`gemini-4-argon`**、**`gemini-4-hydrogen`**、**`gemini-4-neon`**、**`gemini-helium`** |
| DeepSeek | 8 | **`deepseek-v4.1-flash`**、`deepseek-v4-pro-0813`、`deepseek-v4-pro`、**`deepseek-v4.1-flash-1017`**、**`deepseek-v4.1-flash-1214`** |
| Qwen（通义千问） | 6 | `qwen3.8-max-0902`、`qwen3.8-omni-flash`、**`qwen4-max`**、**`qwen4-35b-a3b`** |
| GLM（智谱） | 5 | `glm-5.3-flashx`、`glm-5.3-flash`、**`glm-5.4`** |
| Kimi（月之暗面） | 4 | `kimi-k3`、`kimi-k2.8-preview`、**`kimi-k3.1-pro`**、**`kimi-k3.2-flash`** |
| MiMo（小米） | 4 | `mimo-v2.5`、`mimo-v2.5-pro`、**`mimo-v2.6-flash`**、**`mimo-v2.6-pro`** |
| Muse | 5 | **`muse-wonder`**、**`muse-ember`**、**`muse-ember-1.1`** |
| Hunyuan（混元） | 3 | `hy4-preview`、`hy4`、**`hy4-flash`** |
| Seed（字节跳动） | 3 | `seed-2.0-mini`、`seed-2.0-lite`、**`seed-2.1-turbo`** |
| Step（阶跃） | 2 | `step-5-preview`、**`step-5`** |
| MiniMax | 2 | `minimax-m3.1-flash`、**`minimax-m4`** |
| Grok | 3 | `grok-4.5`、`grok-4.6`、**`grok-4.7`** |
| SWE | 1 | `swe-2.1` |
| Amazon Ergo | 1 | `ergo-1.0` |
| Mistral | 2 | **`mistral-5-flash`**、**`mistral-5-nano`** |

<details>
<summary>较早的模型（按家族折叠）</summary>

- **GPT**：`gpt-6.1-terra`、`gpt-5.6-sol`、`gpt-5.6-terra`、`gpt-5.6-luna`、`gpt-5.5`、`gpt-5.4`、`gpt-4o`
- **Claude**：`claude-fable-5`、`claude-opus-4.8`、`claude-opus-4.7`、`claude-opus-4.6`、`claude-haiku-4.5`
- **Gemini**：`gemini-3.6-flash`、`gemini-3.5-flash`、`gemini-3.5-flash-lite`、`gemini-3.1-pro-preview`、`gemini-2.5-pro`
- **DeepSeek**：`deepseek-v4-flash`、`deepseek-v4-flash-0731`、`deepseek-v3.2`
- **Qwen**：`qwen3.8-27b`、`qwen3.8-flash`
- **GLM**：`glm-5.3`、`glm-5.2`
- **Muse**：`muse-spark-1.3`、`muse-spark-1.2`

</details>


- 参考库可以在「指纹库」页面在线更新，更新后收录的模型以页面显示为准。
- 不在库里的模型，Dubias 也会给出一个「最像」的候选，所以排名不能当作身份证明。
- 选用 ModelTrace 引擎时只覆盖 GPT 和 Claude 两个家族（23 个模型，含 `gpt-6.3-astra`），库外模型会直接拒判。
- 分词器探测（可选）收录 62 类开源分词器，用来核对上游的分词器是否和所填模型相符。

## 截图

**配色主题**：在设置中选择配色，五套主题各有浅色与深色外观，每套都带主题色环境光与卡片动态反馈

![设置页的配色主题：暖樱、海盐、松林、暮紫、琥珀](docs/images/themes.png)

**概览**：连接、计划、指纹库和最近测试，一屏掌握本地检测状态

![概览：连接、计划、指纹库和最近测试](docs/images/overview.png)

**开始测试**：常用四项以 2×2 排列置顶，模型列表会记住上次获取的结果，作品类题目标出最长等待时间

![开始测试：常用四项、连接与模型、本次检测预览](docs/images/start.png)

**检测结果**：逐题结果、客观题通过率、专用检测结论、Dubias 指纹候选与逐样本诊断；右上角是「离线重新判分」入口

<p align="center"><img src="docs/images/report.png" alt="检测结果：专用检测、糖果题、Dubias 行为指纹与离线重新判分入口；连接和标识已脱敏" width="560"></p>

截图均为 0.7.x 界面的脱敏合成演示（mock-astra-6.3 等演示名称），不是任何真实模型的实测成绩。

## 赞助

> <img src="docs/images/maxdle.png" height="20" align="absmiddle"> **[Maxdle](https://maxdle.com/register?aff=C3WXYGQ4VNNY)** · 多模型 API 中转
>
> 自营 GPT 渠道，不降智GPT 倍率 0.13，轮询检测，降智账号自动踢出；1:1 充值，缓存命中率 90%+。也提供 Claude、Grok、DeepSeek 等模型。

## 快速上手

**Windows 免安装版**

1. 从 [Releases](https://github.com/jjin38345-arch/model-checkup/releases/latest) 下载 `ModelCheckup-x.y.z-windows-x64.zip`
2. 解压到**纯英文路径**（如 `D:\Tools\ModelCheckup`），双击 `ModelCheckup.exe`
3. 浏览器自动打开，依次完成：设置口令 → 添加密钥 → 获取模型 → 选择测试 → 预览并确认开始

首次运行 Windows 可能提示“未知发布者”，这表示当前包没有可验证的 Authenticode 发布者签名；只运行从本项目 Release 获取且已核对 SHA-256 的包。数据保存在程序旁的 `data` 文件夹。

**Docker**

```sh
docker compose up -d --build
```

打开 <http://127.0.0.1:8789>，首次使用同样按「设置口令 → 添加密钥 → 获取模型 → 开始测试」操作。数据保存在命名卷 `model-bench_model_bench_data`。

**使用提示**

- 模型列表每把密钥只需获取一次，之后自动显示；需要更新时点「重新获取」。
- 测试连接（测活）只发一条短消息；等待中可随时关闭弹窗取消。
- 测试记录会持续占用本地磁盘，不会自动清理超过 200 条的记录；可在「测试记录」分页搜索、跨页选择并手动删除。
- 「离线重新判分」只处理已保存回答，不调用模型；预览确认后才会写入重判结果与审计，原始回答不变。
- 「设置 → 数据与备份」可导出一致性备份。备份和 JSON / CSV 导出都可能含题目、回答等私人内容，分享或存放前先检查。

## 声明

- 测试结果仅供参考。指纹排名和置信度只在参考库内比较，不是模型身份认证；库里没有的模型也可能被归到“最像”的候选（ModelTrace 会直接拒判）。分词器一致也不能证明身份。新增模型以「指纹库」页面显示为准，程序升级会带来新的内置版本。
- gpt-6.3-astra专用检测依赖 OpenAI 当前的路由行为，只对 gpt-6.3-astra 有效；中转站若丢弃或改写推理参数，结果不可信。
- 测试题目会发送到你配置的模型服务，按该服务的规则计费。
- 鹈鹕校验码水印只检查作品的静态文字与常见行内样式，不执行脚本，也不判断遮挡、定位与动画；结果以预览画面为准。
- 只监听本机地址，没有遥测；请勿直接暴露到公网。

## 致谢

- [Ikaleio/dubias](https://github.com/Ikaleio/dubias)：默认指纹引擎、参考库与分词器探测算法（MIT）
- [xqy2006/ModelTrace](https://github.com/xqy2006/ModelTrace)：行为指纹引擎与指纹库（MIT）
- 功能设计参考了 CodexRadar、ModelTool、Hvoy AI，未使用其题库或检测算法

## 开发

构建、打包与目录说明见 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)。

## 许可证

[MIT](LICENSE)。原创题目和题图为 CC0-1.0；经典糖果题来自用户提供，不在 CC0 范围内。

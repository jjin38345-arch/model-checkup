# 模型检测 · Model Checkup

在本机测试大模型接口。填入 Base URL 和 API Key，按需测试能力、行为指纹、协议兼容性和速度。报告逐项展示结果，不合成一个“IQ 分”。内置 Dubias 参考库覆盖 17 个家族、90 个模型。

[下载最新版](https://github.com/jjin38345-arch/model-checkup/releases/latest) · [Windows 免安装版](#windows-免安装版) · [Docker 安装](#docker-安装) · [AI 一键安装](#ai-一键安装) · [功能](#功能) · [支持的模型](#支持检测的模型) · [更新日志](CHANGELOG.md) · [反馈问题](https://github.com/jjin38345-arch/model-checkup/issues)

## 快速上手

**选一种即可。** Windows x64 用户可直接解压运行；已有 Docker 的用户可[手动部署](#docker-安装)，或[复制提示词让 AI 安装](#ai-一键安装)。

### Windows 免安装版

1. 从[官方发布页](https://github.com/jjin38345-arch/model-checkup/releases/tag/v0.8.0)下载 [ModelCheckup-0.8.0-windows-x64.zip](https://github.com/jjin38345-arch/model-checkup/releases/download/v0.8.0/ModelCheckup-0.8.0-windows-x64.zip)，按下方方法核对 SHA-256。无需安装 Python、Node.js 或 Docker。
2. 右键选择「全部解压」，放到可写的**纯英文路径**，例如 `D:\Tools\ModelCheckup`。保留 `_internal` 文件夹，不要在压缩包里运行，也不要单独拖出 EXE。
3. 双击 `ModelCheckup.exe`，等待浏览器自动打开。程序在后台运行，没有单独的主窗口。

**第一次启动弹窗怎么选？**

| 看到的提示 | 怎么处理 |
|---|---|
| 「Windows 已保护你的电脑」或「未知发布者」 | 本版未签名。先按下方步骤核对来源和文件摘要。确认可信后，若 SmartScreen 提供「更多信息」→「仍要运行」，再选择运行。 |
| Windows 防火墙询问是否允许网络访问 | 只在本机使用，选「取消」即可，无需开放公用网络。 |
| 「模型检测已经在运行」 | 不必重复启动，打开提示中的本机地址即可。 |
| `Could not load PyInstaller's embedded PKG archive` | 确认所有上级目录也不含中文，把整个 ZIP 重新解压到新的英文目录。 |

<details>
<summary>如何核对 Windows 下载包的 SHA-256？</summary>

在 ZIP 所在文件夹打开 PowerShell，运行：

```powershell
(Get-FileHash -LiteralPath .\ModelCheckup-0.8.0-windows-x64.zip -Algorithm SHA256).Hash
```

将输出的 64 位字符与[发布页](https://github.com/jjin38345-arch/model-checkup/releases/tag/v0.8.0) → **Assets** 中同名 ZIP 的 `sha256:` 后的值比对，大小写不影响结果。来源不明、摘要不符或安全软件报告威胁时，请勿运行，也不要关闭系统防护。

</details>

**浏览器没打开？** 默认地址是 <http://127.0.0.1:8789>。端口被占用时会尝试附近端口，请以 `data\logs\modelcheckup.log` 中最近一条「ModelCheckup 已启动」记录为准。若提示启动失败，按弹窗路径查看日志。

**退出程序：** 关闭网页不会停止后台服务。请在网页「设置 → 服务端口 → 退出程序」中关闭。数据默认保存在 EXE 旁的 `data` 文件夹。

### Docker 安装

以下是**在当前电脑首次安装**的步骤。Windows / macOS 请先启动 [Docker Desktop](https://docs.docker.com/desktop/)，Linux 请安装 Docker Engine 和 [Compose 插件](https://docs.docker.com/compose/install/linux/)。如果已有旧版，请先[备份数据](#从旧版升级)，不要直接覆盖。

**1. 检查环境。** 在本机终端（Windows 可用 PowerShell）运行以下两条命令，确认能看到 Docker 的 `Server` 信息和 Compose 版本号。

```sh
docker version
```

```sh
docker compose version
```

**2. 获取 v0.8.0 源码。** 装有 Git 时，在想放置项目的目录依次运行：

```sh
git clone --depth 1 --branch v0.8.0 https://github.com/jjin38345-arch/model-checkup.git
```

```sh
cd model-checkup
```

不用 Git 也可以：下载 [ModelCheckup-0.8.0-source.zip](https://github.com/jjin38345-arch/model-checkup/releases/download/v0.8.0/ModelCheckup-0.8.0-source.zip)，解压后在能看到 `compose.yml` 的目录打开终端，从下一步继续。

**3. 构建并启动。** 首次构建需要联网下载依赖。默认只允许本机访问。若 8789 已被其他应用占用，可在 `compose.yml` 同目录新建或编辑 `.env`，单独一行写入 `BENCH_PORT=8790`，访问时也改用 8790。

```sh
docker compose up -d --build
```

**4. 检查是否成功。**

```sh
docker compose ps
```

等 `model-bench` 显示 `healthy` 后，打开 <http://127.0.0.1:8789>。若仍是 `starting`，稍后再检查。

<details>
<summary>日常停止和启动（首次安装不用执行）</summary>

在同一目录中执行。数据保存在命名卷 `model-bench_model_bench_data`，请勿删除此卷。先等测试结束，再停止服务：

```sh
docker compose stop
```

下次启动：

```sh
docker compose start
```

</details>

### AI 一键安装

将下面**整段**复制给有本机终端权限的 AI 助手，适用于首次使用 Docker 部署。无需把 API Key 或保险箱口令发给 AI。

```text
请在本机首次部署「模型检测」v0.8.0，用 Docker Compose，完成后给我网页地址。

1. 检查 Docker 和 docker compose，确认当前 Docker 连接的是本机。
   如果缺少依赖、需要提权、端口 8789 被占用，或已有 model-checkup 目录、
   model-bench 项目或 model-bench_model_bench_data 卷，先停下告诉我。
   不要覆盖文件、删除数据或停止其他服务。

2. 从 https://github.com/jjin38345-arch/model-checkup.git 克隆 v0.8.0 标签。
   没有 Git 时，从该仓库 v0.8.0 的发布页下载 ModelCheckup-0.8.0-source.zip，
   比对官方 SHA-256，一致后再解压到新建的 model-checkup 目录。

3. 在含 compose.yml 的目录用 docker compose config 确认只映射到 127.0.0.1:8789。
   不得开放公网端口或修改防火墙。确认无冲突后执行 docker compose up -d --build。

4. 等 docker compose ps 显示 healthy，再访问 http://127.0.0.1:8789/api/status，
   核对 version 为 0.8.0。成功后告诉我访问地址、安装目录和停止、启动方法。
   失败时报告脱敏错误；不要设置口令、录入密钥或调用模型。
```

### 第一次测试

打开网页 → 设置保险箱口令 → 添加连接 → 获取模型 → 选择模型和题目 → 预览用量 → 确认开始。**模型请求可能产生费用**，第一次可以先选一道客观题。

### 从旧版升级

**先备份，再替换程序。** 0.7.0 及以上版本可在「设置 → 数据与备份」导出备份；更早版本请先退出程序或停止容器，再完整备份原数据目录或 Docker 数据卷。不要用新包覆盖 `data`，也不要删除原卷。

旧鹈鹕配置缺少额度时沿用 8,192，不会自动提额。原有整份重测计划如显示「待重新确认」，请到「定时测试」核对频率、连接和最坏请求量后再启用。

## 功能

- **从概览开始**：查看本地服务状态、在跑的任务和需要处理的结果。暖樱、海盐、松林、暮紫、琥珀五套配色均支持明暗切换，可调字号和动效。
- **选题与方案**：内置 28 道题。常用的鹈鹕骑车、模型指纹、经典糖果和 gpt-6.3-astra 专用检测放在最前。可改客观题、按模型设推理档位，把常用组合存成方案。套用只填表，不会发请求。
- **先看用量，再决定是否测试**：预览列出基础和最坏请求数、各题输出上限、补采和裁判等额外开销。只在手动获取时刷新连接的模型列表，也可手动核对模型 ID。
- **分项看报告**：区分客观题、测速、兼容性、作品和行为指纹。静态 SVG 可请模型裁判给建议；HTML 动画在禁网沙箱里预览，只供人工评分。
- **行为指纹**：默认 [Dubias](https://github.com/Ikaleio/dubias)，可切到 [ModelTrace](https://github.com/xqy2006/ModelTrace) 或两个都跑。每个引擎先采 3 条，只补缺失样本，最多尝试 6 条；同时列出有效样本和拒判原因。
- **历史与对比**：按题目或结果找记录，选择 2–3 份报告核对题目、预算、档位和评分依据。支持导出 JSON / CSV、跨页选择、批量删除和本地一致性备份。
- **定时测试**：可定时探活或整份重测，默认暂停。启用前确认频率和用量；锁定、离线或繁忙时跳过，不补跑。归档不删除历史。

### 鹈鹕动画没画完怎么办？

新建测试默认 **32,768 tokens**，可改为 16,384 或 8,192。推理也可能占用输出额度。延长等待时间不能增加额度，调高额度可能增加费用，也不保证服务商支持。

上游明确报告达到上限时，报告显示**输出截断**，不再计零分。旧记录保留原判，缺少的作品不能离线补回。展开该题，点「调整预算，只重测这题」，核对实际额度和当前计费账户再确认。它只新建一份关联报告，不续写、不覆盖原记录，不会自动提额重发。

| 操作 | 发起模型请求 | 对原报告的影响 |
|---|---|---|
| 只重测这题 / 整份重测 | 可能计费 | 新建关联报告，保留原报告 |
| 补测失败项 | 可能计费 | 仅补请求错误和中断未返回项，保留旧错误 |
| 离线重新判分 | 不请求 | 只重判可复核的客观题，保留原回答与前后判定 |

## 支持检测的模型

**能力题、兼容性、测速、作品类测试**：任何兼容 OpenAI Chat Completions、OpenAI Responses 或 Anthropic Messages 协议的模型都能测，包括中转站和本地部署的模型。

**行为指纹（判断接口背后可能是哪个模型）**：只能识别参考库里收录的模型。下表是内置 Dubias 基线（2026-12-27 版，评分内核 SDK 0.4.0），共 17 个家族、90 个模型；在线更新或切换版本后的实际覆盖以「指纹库」页面为准，不要求本表随在线更新自动变化。重点近期型号加粗，较早的型号已折叠到表格下方：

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
| Hunyuan（混元） | 4 | `hy4-preview`、`hy4`、**`hy4-flash`**、**`hy4.1-flash`** |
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

以下为 0.8.0 界面的合成演示，使用模拟连接、回答和示例动画，不代表任何模型的实测成绩。

![概览：服务状态、指纹库、计划和最近测试](docs/images/overview.png)

![开始测试：常用四项、选择模型和本次预算](docs/images/start.png)

![检测报告：分项结论和逐题证据](docs/images/report.png)

<details>
<summary>查看输出截断、完整动画和深色外观</summary>

![旧记录：保留原判，单独调整预算重测](docs/images/truncated.png)

![正常作品：展开后加载的鹈鹕骑车示例动画](docs/images/animation.png)

![设置：配色、字号与动效](docs/images/themes.png)

</details>

## 赞助

> <img src="docs/images/maxdle.png" height="20" align="absmiddle"> **[Maxdle](https://maxdle.com/register?aff=C3WXYGQ4VNNY)** · 多模型 API 中转
>
> 自营 GPT 渠道，不降智GPT 倍率 0.13，轮询检测，降智账号自动踢出；1:1 充值，缓存命中率 90%+。也提供 Claude、Grok、DeepSeek 等模型。

## 使用提示

- 模型列表按连接保存在本机，切换连接会读取对应缓存。更换密钥、地址或协议后需重新获取。
- 测试连接（测活）只发一条短消息；等待中可随时关闭弹窗取消。
- 测试记录会持续占用本地磁盘，不会自动清理超过 200 条的记录；可在「测试记录」分页搜索、跨页选择并手动删除。
- 密钥加密保存在本机；题目与回答以明文保存，请妥善保管数据目录和 Docker 卷。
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

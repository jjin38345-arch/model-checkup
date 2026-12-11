# 模型体检台 · Model Checkup

一个本地优先、独立部署的模型测试工作台。配置 **Base URL + API Key + 协议**，获取模型后按需测试；不依赖 Sub2API 或其他特定网关，不收集模型服务的账号密码。

## 能做什么

- 27 个测试项目（含原创题与 ModelTrace 指纹专项），覆盖推理、数学、信息不足/幻觉、协议兼容、测速、SVG、视觉、代码阅读/模拟工具和长上下文。
- 开始页置顶「鹈鹕动画」「秦始皇」「模型指纹」「经典糖果」，可一键选中四项；进阶项目默认折叠，选中不会自动发起请求。
- 鹈鹕动画：让模型写一个 HTML，用 SVG 做鹈鹕骑自行车的 2D 动画，报告里在隔离沙箱（不能联网、读不到工作台数据）中直接播放。秦始皇：复杂多角色 SVG 场景，画中鹈鹕要喊出糖果题的答案，自动检查画面文字和说明里是否给出 21，画面质量人工评审。糖果题使用原题原文，从推导过程中提取最终答案。
- ModelTrace 三挑战行为指纹：候选匹配、库外拒判、数据更新、离线导入/导出、已保存版本的切换和删除。
- 结果先显示每项结论、客观题通过率、指纹候选和性能指标，再按需展开题面、回答、尝试记录与评分依据；旧报告无需重测。
- 多模型与历史共同题对比；报告支持导出 JSON/CSV，已结束的历史可单独删除。
- 报告页「重试失败项」：只重新请求失败或未完成的项目，已成功的项目跳过；结果原位替换并保留失败原因。
- SVG 安全图像预览、人工评分、可选视觉模型裁判；裁判单独记录额外消耗。
- 在「设置」管理自定义 JSON 题包、下载示例，以及调整字号、更新网络或更改保险箱口令。

能力、行为指纹、兼容性和性能分别展示，不合成“真实 IQ”。指纹相似度不是身份认证或真假概率。N/A、请求错误、答错分别处理。编程模块只包含代码阅读和白名单确定性工具，不运行模型生成的代码。

## Windows 免安装版

将 Windows x64 ZIP 完整解压到一个**纯英文路径**的文件夹（如 `D:\Tools\ModelCheckup`；路径含中文时 EXE 可能无法启动），双击 `ModelCheckup.exe`。不需要安装 Docker、Python 或 Node.js。程序在后台静默运行，不显示黑色命令行窗口，启动后自动用浏览器打开工作台。再次双击 `ModelCheckup.exe` 会直接打开正在运行的页面，不会重复启动。要退出，在网页「设置 → 服务端口 → 退出程序」中操作（有测试正在运行时需先完成或取消）。启动失败会弹窗提示原因，运行日志在 `data\logs\modelcheckup.log`。

默认端口为 `8789`；如果被占用，程序会尝试附近端口，不关闭现有进程，也不打开占用者的页面。「设置 → 服务端口」可选择其他未占用端口；切换后会重启本机服务，需要重新解锁。也可用 `ModelCheckup.exe --port 8790` 指定启动端口。

数据默认保存在程序旁边的 `data` 文件夹（`ModelCheckup\data`），包含密钥库、历史报告、指纹和端口设置，整个文件夹拷走即可带走全部数据。更新时先退出应用，把新版解压到新目录，再把旧目录的 `data` 文件夹复制过去；不要删除或覆盖 `data`。如果程序放在不可写的位置（如 `Program Files`），会自动改存到 `%LOCALAPPDATA%\ModelCheckup` 并在启动窗口提示。0.2.0 及更早版本的数据在 `%LOCALAPPDATA%\ModelCheckup`，新版首次启动时会自动复制过来，原目录保留。`--data-dir` 可指定其他目录。

## Docker 快速开始

安装 Docker 与 Compose，在项目根目录运行：

```sh
docker compose up -d --build
```

打开 **http://127.0.0.1:8789**，设置本地解锁口令，添加连接。默认没有账号、默认口令或预置 API 密钥。

持久化使用命名卷 `model-bench_model_bench_data`。不要执行 `docker compose down -v`，该命令会删除卷中的密钥库和历史。Windows + WSL2 建议把实际构建/部署副本放在 WSL 原生主目录，不用 `/mnt/c`、`/mnt/d` 或 Windows bind mount 保存运行数据。

Docker 版的「设置 → 服务端口」只显示当前宿主端口。要更改映射，在 Compose 目录复制 `.env.example` 为 `.env`，设置 `BENCH_PORT`，确认该端口未占用后运行 `docker compose up -d`。容器内部端口和命名卷不变；不要在 `.env` 填写 API 密钥。

```sh
docker compose ps
docker compose logs --tail=50 model-bench
```

只监听本机回环地址；没有第三方遥测、远程字体或评测网站嵌入。不要未经额外鉴权、HTTPS 和安全评估直接开放公网。

## 配置连接

每个连接独立设置：名称、Base URL、API Key、协议（Chat Completions / Responses / Messages）。已保存的连接可点击编辑；API Key 留空保留原值，填写新值则替换，完整密钥不会回显。编辑后需重新获取模型；正在被测试或裁判使用的连接需先完成或取消任务再修改。

- Base URL 可填服务根地址或以 `/v1` 结尾的地址；如有反代路径前缀会保留。
- 公网服务必须使用 HTTPS；HTTP 仅接受本机、私网 IP 或内部主机名，明文 HTTP 不提供传输加密。
- Docker 内访问宿主机的网关，使用 `http://host.docker.internal:端口`。容器里的 `localhost` 指容器自身，不是宿主机。
- 不允许 URL 中附带账号、密码、查询参数或片段，不跟随重定向，不从模型回答中执行请求。
- 模型目录使用该连接的 `/v1/models`；目录返回并不代表每个模型都支持所有测试。
- 三种协议显式选择，不通过自动遍历协议产生隐藏测试费用。Messages 不具备通用 JSON mode 时明确显示 N/A。

首次添加连接和点击获取模型不会运行能力测试；开始前必须确认模型、题目和调用规模。只在本地保存不代表模型离线运行：题目会发往你配置的模型服务，费用以该服务实际计费为准。

## 密钥与数据

- Argon2id 派生加密密钥，AES-256-GCM 加密 API Key，并将其与连接地址/协议绑定。
- 不存储明文口令、API Key；浏览器只收到密钥掩码。口令遗失无法恢复已加密的密钥。
- 「设置 → 更改口令」需输入原口令。没有进行中的测试时，应用会用新口令重加密所有已保存的 API Key，并锁定保险箱；无需重新添加连接。
- 重启后需要重新解锁。锁定会取消当前会话任务；取消连接不保证上游立即停止计费。
- 密钥不会加入请求网址、日志、报告或指纹更新请求。
- 测试历史包含题面、回答等内容，**不是全库加密**；请将 ZIP 版数据目录、Docker 命名卷及备份作为私人数据保管。
- 更新前先停止本应用再备份数据。不要删除卷或用较旧应用直接打开未经确认兼容的数据版本。

## 指纹库

复用 MIT 项目 [ModelTrace](https://github.com/xqy2006/ModelTrace)，算法固定到 `09a0ae5009d943aa6cb5dd3c914b83b7e70826ac`。首发参考库覆盖 22 个 GPT/Claude 标签；其他模型仍可做能力测试，但不保证有可用指纹。

“检查更新”比较固定来源的指纹数据，而非仓库最新提交。发现新版后须确认安装；只下载数据并经大小、格式、张量和离线推理校验。失败保留原库。算法不兼容时需升级应用，不会下载执行远程 Python 或自动建库。

如果连不上 GitHub，可在「设置 → 指纹更新网络」选择跟随系统代理、直连或手动填写 HTTP(S) 代理。Docker 若走宿主机代理，须用 `host.docker.internal`，且代理应允许容器访问。此设置只作用于指纹更新，不用于模型 API；默认不指定自定义代理。

每次测试固定其开始时的版本。你可切换、导出或删除本地版本；当前启用的版本和测试进行期间的版本受保护。删除版本不会删除历史报告，但无法用已删除的版本在本地重新核验。离线包的 SHA-256 用于完整性与追溯，不是发布者签名；来源声明也不是真实性证明。库的参考采样来源与局限以 ModelTrace 说明为准。

## 本地开发与测试

Python 3.12+、Node.js 24+。以下命令适用于 Bash/WSL：

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -c backend/constraints.txt -e './backend[test]'
npm --prefix frontend ci
PYTHONPATH=backend uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8789 --no-access-log
```

另一个终端启动前端：

```sh
npm --prefix frontend run dev
```

访问 http://127.0.0.1:5173。开发数据默认在 `.data/`，不要提交该目录。

```sh
PYTHONPATH=backend python -m pytest backend/tests -q
npm --prefix frontend run test
npm --prefix frontend run build
```

纯模拟端到端服务（不可用于真实模型测评）：

```sh
PYTHONPATH=backend uvicorn mock_server:create_mock_app --factory --app-dir backend/tests --host 127.0.0.1 --port 8789 --no-access-log
```

它返回 `mock-*` 模型、使用临时数据、不调用真实上游；不要将模拟报告当作模型成绩。

### 构建 Windows 免安装包

在 Windows x64 使用 64 位 Python 和 Node.js，安装依赖并打包：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c backend/constraints.txt -e './backend[test,native]'
npm --prefix frontend ci
.\.venv\Scripts\python.exe scripts/build_native.py
```

Windows 上也可以直接双击 `scripts\build_windows.cmd`：先跑后端测试再打包。它绕开了 `.venv` 启动器（项目路径含中文时会报 `failed to locate pyvenv.cfg`），用 `-S` 隔离 Anaconda 等全局包，并把前端复制到纯英文临时目录构建（esbuild 在含中文的路径下会报 `Cannot read directory ".."`）。

源码包：`python scripts/make_source.py`，生成 `release/ModelCheckup-<版本>-source.zip`，自动排除 `.venv`、`node_modules`、`dist`、运行数据和 `.env`。

输出位于 `release/`，脚本会打印 ZIP 的 SHA-256。归档仅包含程序、静态资源、题库、参考指纹、运行时与许可，不带任何本机配置或记录。

## 项目结构

- `frontend/`：Vue 3 + TypeScript 工作台。
- `backend/app/`：FastAPI、加密库、协议适配、任务、评分和更新。
- `backend/vendor/modeltrace/`：锁版 ModelTrace 代码、数据、许可证及来源哈希。
- `packs/`：题库、PNG 题图及可复现生成脚本；许可按题包与单题元数据标注。
- `backend/tests/`：模拟协议、安全边界、评分、指纹和完整流程测试。
- `compose.yml` / `Dockerfile`：独立 Docker 交付，不要求其他容器或专用网络。

## 发布到 GitHub 前

本项目没有预设远程仓库。可以把源码放入自己的仓库，但必须排除 `.env`、`.data/`、`.tmp/`、`.venv/`、`node_modules/`、运行日志、备份和导出的私人报告；不要提交 Docker 命名卷内容。仓库中仅保留 `.env.example` 的非秘密示例设置。

不上传真实测试密钥、实际模型回答或用户数据；收到缺陷反馈时也应先脱敏。运行付费测试必须由使用者明确启动，自动化测试默认使用 mock。

## 许可证与第三方归属

本项目代码采用 [MIT License](LICENSE)。原创题目和题图标记为 CC0-1.0；经典糖果题按用户提供的题意整理，单题未声明独立许可，不在原创 CC0 声明范围内。

ModelTrace 保留其自身 MIT 版权与 [许可全文](backend/vendor/modeltrace/LICENSE)，来源与文件哈希见 `backend/vendor/modeltrace/provenance.json`。本项目未打包 CodexRadar、ModelTool 或 Hvoy 的未授权题图、整套题库及非公开检测算法；这些网站仅为功能设计参考。

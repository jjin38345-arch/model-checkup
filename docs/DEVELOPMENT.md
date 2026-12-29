# 开发说明

## 本地运行

```sh
python -m venv .venv
.venv/Scripts/python -m pip install -c backend/constraints.txt -e "./backend[test,native]"
npm --prefix frontend ci
PYTHONPATH=backend .venv/Scripts/python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8789
```

前端开发：`npm --prefix frontend run dev`（Vite 会把 `/api` 代理到 8789）。

## 测试

```sh
PYTHONPATH=backend python -m pytest backend/tests -q
npm --prefix frontend run test
```

自动化测试只使用模拟接口，不调用真实模型。测试依赖使用 `httpx2`（Starlette TestClient 的兼容测试传输），运行时仍使用 `httpx`；`scripts/build_windows.cmd` 会在缺失时按 `backend/constraints.txt` 安装。

## 打包

| 脚本 | 作用 |
|---|---|
| `scripts/build_windows.cmd` | 跑后端测试、构建守卫 → 前端 Vitest / 类型检查 / Vite 构建 → 打包 Windows 免安装版 → 生成源码包，输出到 `release/` |
| `scripts/make_source.py` | 只生成源码包 |
| `scripts/upgrade_docker.sh` | 在 WSL 中构建新镜像并切换容器，数据卷保留；默认 `BACKUP=1` 先停服并校验一致性备份，任一步失败非零退出并尝试回滚旧镜像 |
| `scripts/version_check.py` | 统一版本检查：五处版本号（含 lock 根与包内）必须一致；打包与发布脚本共用 |
| `scripts/sign_windows.py` | 可选 Authenticode 签名与验证：只接受证书库 SHA-1 指纹 `MODELCHECKUP_SIGN_THUMBPRINT`，拒绝 PFX/密码参数；无证书时明确标记未签名 |
| `scripts/docker_status.sh` | 只读查看容器、镜像、数据卷与可清理空间 |
| `scripts/publish_github.cmd` | 检查无密钥和运行数据后，提交并推送到 GitHub |

发布前在 `backend/pyproject.toml` 修改版本号；`scripts/version_check.py` 会检查 `backend/app/main.py` 的 `APP_VERSION`、`compose.yml`、`frontend/package.json`、`frontend/package-lock.json`（根与包内）是否一致。

项目路径含中文时，`build_windows.cmd` 会绕开 `.venv` 启动器、用 `-S` 隔离全局包，并在项目内 `.tmp/packaging` 下的独立副本中构建前端、运行前端测试与类型检查。免安装版本身需要放在纯英文路径运行。

Docker 升级只操作当前 Compose 项目；`COMPOSE_PROJECT_NAME`、`MODELCHECKUP_CONTAINER`、`MODELCHECKUP_VOLUME` 可用于隔离验证。`scripts/docker_status.sh` 是真正只读的：不创建临时容器，没有运行中容器时明确跳过数据卷内容读取。

## 免安装版参数

- `--port 8790`：指定端口（默认 8789，被占用时自动尝试附近端口）
- `--data-dir 路径`：指定数据目录（默认程序旁的 `data`；目录不可写时改用 `%LOCALAPPDATA%\ModelCheckup`）
- `--no-browser`：启动时不打开浏览器

程序后台运行，在网页「设置 → 服务端口 → 退出程序」退出；日志在 `data/logs/modelcheckup.log`。

## Docker

- 改端口：复制 `.env.example` 为 `.env`，修改 `BENCH_PORT`
- 访问宿主机上的模型网关：Base URL 填 `http://host.docker.internal:端口`
- 不要执行 `docker compose down -v`，会删除密钥库和历史记录

## 目录

```
backend/app/              FastAPI 服务：加密、协议适配、任务调度、评分、指纹更新
backend/vendor/dubias/    锁定版本的 Dubias 评分代码、参考数据、分词器库；tokenizer.py 是分词器探测的 Python 移植
backend/vendor/modeltrace/ 锁定版本的 ModelTrace 代码与数据（含许可与来源哈希）
backend/tests/            模拟接口、安全边界、评分与完整流程测试
frontend/                 Vue 3 + TypeScript 工作台
packs/                    题库、题图及生成脚本
scripts/                  打包、升级、发布脚本
```

## 指纹引擎

- 在「指纹库」页选择 Dubias（默认）、ModelTrace 或两个都跑（存为设置项 `fingerprint_engine`）；每次测试开始时固定引擎和数据版本，补测时版本不同会拒绝。
- 界面动效偏好存于浏览器本地 `localStorage` 键 `model-checkup-motion`（`system` / `on` / `off`，默认 `system`），由 `frontend/public/boot-theme.js` 在首屏恢复为 `<html data-motion>`；`style.css` 的减少动态效果规则只对 `off` 或 `system` + 系统减少动画生效（同时清零动画/过渡延迟并停止 `.spin` 旋转，保留文字状态）。
- ModelTrace 的内置数据提交号由 `validation.py` 的 `BUNDLED_COMMIT` 记录（与算法代码锁 `CODE_COMMIT` 分开），内置数据版本 ID 形如 `mt-<BUNDLED_COMMIT>-<SHA256>`；更换内置参考库时必须同步 `BUNDLED_COMMIT` 和 `BUNDLED_SHA256`，否则「检查更新」会把同一份数据误报为新版本。Dubias 需在 `provenance.json` 同步 `data_built_at`（在线更新判断以 `built_at` 与检测器 SHA-256 为准，`data_commit` 仅作溯源记录）。
- Dubias 数据更新只下载 `bundle.json` 和检测器分片（jsDelivr → 国内镜像 → lm.ikale.io 依次尝试），校验 SHA-256 并跑离线自检后才启用；程序内置的版本随程序升级。
- `backend/tests/dubias_conformance.json` 是上游 SDK 的一致性用例，换新的内置数据时要同步更新它和 `vendor/dubias/provenance.json`。
- 作品类题目可在题包里设 `timeout_seconds`（秦始皇 3600、鹈鹕 1800、糖果 900），同时放宽整次请求和读取间隔的超时；这类超时不自动重发。
- 分词器探测（可选）按上游算法自适应挑选测试文本，只读接口返回的输入 token 数，结果只作参考、不影响排名。

## 题目与连接

- 本地改题：客观题和 gpt-6.3-astra专用检测可改标题、题面、参考答案（专用检测只改适用型号和思考强度值），存在本机 `case_overrides`；改过的题版本号带 `+edit-<hash>`。
- 等待时间：带 `timeout_seconds` 的题可在开始页改为 1–120 分钟（`case_timeouts`）。
- 测试连接：`POST /api/profiles/{id}/probe`，发一条短消息（默认 "hi"，256 tokens、60 秒、不重试），最近一次结果显示在连接列表。
- 报错：`GatewayError.message` 是本地分类说明，`.detail` 是上游原始内容（最多 1500 字，本次密钥和常见密钥格式会被遮挡），界面按纯文本显示。

## 0.8.0：预算、执行与报告

### 工作台与接口

- 前端 `App.vue` 管理路由和会话；`useService.ts` 读服务状态，`useRunDraft.ts` 管理预览与重测参数，`useRunReport.ts` 订阅报告，`useHistory.ts` 管理筛选、跨页选择与对比。`boot-theme.js` 在挂载前恢复配色、明暗、动效和字号。
- 后端 `runs_api.py` 负责报告接口，`execution.py` 计算预算，`launch_guard.py` 核对预览与重复请求，`runner.py` 编排任务，`gateway.py` 处理三种流协议，`outcomes.py` 统一终止信号与旧判说明。`storage.py` 与 `run_index.py` 分离文档、摘要和在途写入。
- 本地方案：`GET /api/presets`、`POST /api/presets {name,config}`、`PATCH /api/presets/{id} {name}`、`DELETE /api/presets/{id}`。上限 20，名称最长 40 字。只保存连接引用、模型和题目 ID、可复用的运行参数；不保存凭据、校验码、回答、重测来源或确认。
- `GET /api/profiles` 返回脱敏连接和 `connection_version`。刷新列表与手动探活传 `X-Connection-Version`；更换连接后拒绝旧请求写回。切换连接只读取本地缓存，手动核对的列表外模型不会加入缓存。

### 有费用的操作

| 操作 | 预览 | 确认提交 |
|---|---|---|
| 新建或单题重测 | `POST /api/runs/preview`，请求体为运行配置 | `POST /api/runs`，提交同一配置 |
| 原位补测 | `POST /api/runs/{id}/retry-preview` | `POST /api/runs/{id}/retry` |
| 整份重测 | `GET /api/runs/{id}/rerun-preview` | `POST /api/runs/{id}/rerun`，请求体 `{revision}` |

三种提交都传 `X-Request-Id`（12–80 位字母、数字、下划线或连字符，每次新确认使用新编号）。前两种另传 `X-Preview-Revision`，值来自预览的 `revision`。预览不发模型请求。提交在维护锁内复核当前连接、配置、题目、指纹版本和额度；过期或缺少必要确认头返回 409。响应丢失时仅重试原提交，不换编号；进程内按会话保留最近 1,024 份回执。服务重启或重新解锁后先核对历史，不盲目重提。

- `requests` 为基础逻辑请求，`worst_requests` 含工具、允许的重发、补采、裁判，最多 240 次。`case_limits` 是逐题输出上限；`worst_output_tokens=null` 表示含未设置上限的探测。Messages 不支持的显式 JSON 模式等本地跳过项不计请求。每次上游生成都受全局并发 3 和任务并发 1–3 限制。
- 只选中 `svg.pelican` 时才允许该题的 `case_output_limits` 键；新建界面显式填 32768，可改 16384 或 8192，旧配置缺失回退 8192。上游明确达到上限记 `truncated`、`score=null`；不按用量、残缺标签或超时猜测。旧报告只按明确旧判解释，`status`、`score` 和原审计不变。
- 单题重测带 `source_run_id` 与 `source_result_id`，沿用原连接引用、模型、档位和题号，单次无裁判，按当前题目创建关联报告。连接地址、协议或原凭据版本不符时拒绝；旧库缺少凭据版本则显式提示用户核对。指纹挑战是动态输入，`estimated_input_tokens` 为 `null`。原位补测仅限请求错误和未返回项，原条件无法还原则改用新建；整份重测不动原件。
- SSE 事件仅通知阶段与修订号。`GET /api/runs/{id}?view=summary&since=N` 返回 `revision`、`delta` 和轻结果；首次不传 `since`。按模型、题号、轮次合并，不能按可替换的结果 ID 合并。断线或跳修订重取摘要。展开时按 `GET /api/runs/{id}/results/{result_id}` 取单项，作品独立加载。原完整读取仍可用。
- 取消、人工评分、离线重判可传 `?view=receipt`，前两项仅返回 204，后者只返回 `summary`。默认完整响应兼容旧客户端。`retry_progress` 仅在补测中显示本轮进度，不改变报告总项数。

### 定时计划：费用确认与归档

- 预览接口：`POST /api/schedules/preview`（新建）与 `POST /api/schedules/{id}/preview`（编辑），只计算预估、返回 `confirmation`（`revision`、`config_hash`、`worst_requests`、`interval_minutes`）。
- 启用校验：`POST /api/schedules`（`enabled=true`）与 `PATCH /api/schedules/{id}`（暂停转启用或修改频率）必须带回同一份确认（`accepted=true`）。配置、来源报告修订号或预估变化后返回 400，需重新预览确认；暂停、改名、改历史上限不要求费用确认。
- 归档：`DELETE /api/schedules/{id}` 不再物理删除，而是设置 `deleted_at`、`enabled=false`、`next_run_at=null`，保留计划快照、`history` 与关联报告；归档计划不占用 50 个活跃计划上限，也不再阻止密钥编辑或删除。
- 结果语义：整份重测成功生成报告记为 `completed`（界面显示「已完成」），并带 `result_counts` 逐题统计（界面「说明」列显示「通过 N · 未通过 N · 请求错误 N · 不支持 N」）；只有探活才会是 `passed`（「成功」）。旧数据里的整份 `passed` 仍按已完成显示。
- 新建时直接启用须传 `request_id`（16–80 位，字符规则同提交号）。同号同参重放返回原计划，不同参返回 409。每次执行复核已确认条件；缺少可信快照的旧整份重测计划须重新确认。旧探活仅在固定 1 次、256 tokens 条件下迁入。

### 历史记录分页

- `GET /api/runs` 不带参数时保留旧行为；带 `limit`（1–100）、`offset`、`status`、`q`、`case_id`、`outcome` 任一时返回摘要分页 `{items,total,overall_total,live_total,limit,offset}`，只查 两张摘要表，不解析 `results` / 回答 / 题目快照。
- `GET /api/runs/ids` 用于「全选当前筛选结果」，只返回 ID；`exclude_live=true` 排除运行中与排队中。`Storage.interrupt_runs` 改为只查在途记录，不再受旧 200 条限制。
- `run_summaries` 和 `run_result_summaries` 在启动事务内按需回填；`run_pending` 保存逐题在途结果，终态或重启恢复时合并一次。旧文档不因回填而改写。`reviewed` 筛选已评分作品（包括 0 分），`review` 筛选待评审。批量删除确认时冻结 ID，按每批最多 500 个提交。

### 离线重新判分（不发任何模型请求）

- `GET /api/runs/{id}/rescore-preview`：只读预览，返回可重判/跳过/会变化数量与逐项说明，附带当前报告 `revision`。
- `POST /api/runs/{id}/rescore {revision}`：在同一维护锁内复核修订号，`revision` 不一致返回 409。只支持客观题评分器（`json / json_set / number / text_exact / final_number`）；人工评分、指纹、测速、裁判、作品、专用检测、请求错误、取消、不支持、截断或工具闭环失败项目跳过并保持原结果。
- 每题写入 `rescore_history`（`previous` 与 `current` 的状态/分数/理由/规则版本）、`last_rescore`；报告级写 `rescored_at` 与 `scoring_version`。`SCORING_VERSION = "rules-v3"`。CSV 导出含「评分规则」「重判时间」「重判来源」；被跳过的项目保留原来的逐项规则版本（旧报告无逐项版本时回填 `rules-v1`），不会被标成 `rules-v3`。

### 备份与诊断日志

- `GET /api/backup`：在维护锁内调用 `backup.create_backup`，用 SQLite 在线备份 API 在数据目录生成临时快照并做 integrity_check，再打包 `manifest.json`、`bench.sqlite3`、`native.json`（如有）以及 `fingerprints/`、`dubias/` 下非隐藏、非符号链接、非锁/临时文件；不会打包 WAL、SHM、日志或会话。压缩包校验通过后返回下载，后台任务删除临时产物。备份含加密密钥配置与明文报告，不提供一键恢复。
- 备份含明文报告；`scripts/upgrade_docker.sh` 默认 `BACKUP=1`，脚本内 `umask 077` 且成功后 `chmod 600` 备份文件，在 Windows 挂载路径上另须检查底层 ACL。
- `POST /api/settings/open-data-dir`：仅 Windows 免安装版（`runtime_mode == "native"` 且 `os.name == "nt"`）可打开数据目录，其它运行方式返回 400 明确说明。
- `backend/app/diagnostics.py`：SafeTracebackFormatter 丢弃异常原文只留异常类型与文件名/行号/函数名堆栈；任务级、单题级、裁判级、调度循环异常写日志（带 run_id/case_id 等安全上下文）。免安装版无控制台时先把 stderr 重定向到轮换日志再初始化应用。

### 升级与验收

- 升级前先在独立项目、临时卷和不同本机端口演练。`scripts/upgrade_docker.sh` 从源码包构建，仅复用 `org.modelcheckup.source-sha256` 与包一致的镜像。端口按 `BENCH_PORT`、项目环境文件、原实际端口顺序取值。预检卷与备份位置后停服；校验备份和目标服务的镜像 ID、卷、端口、健康以及状态版本。失败后保留卷与有效备份，退出 1 表示未完成，退出 2 表示回退未通过核验，需人工检查。
- 在 Linux/WSL 另跑 `backend/tests/test_upgrade.py` 的隔离故障模拟。用合成库验证旧版升级、健康故障回退和从备份独立恢复，不能把试验数据写进正式卷。Windows 旧库先同盘暂存再检查，遇目标空库冲突停止，不覆盖旧库。
- 验收使用模拟网关。三轮模块和全局复核后独立终审；检查三种流协议、重复确认、旧数据兼容、恢复、1,200 条历史与 100 项长回答。浏览器检查窄屏到宽屏、十套明暗、大字号、键盘、减少动效、断线和空状态。测试、浏览器与打包临时文件只放项目内专用目录。

## 安全设计

- API Key 用 Argon2id 派生密钥 + AES-256-GCM 加密；浏览器只看到掩码，导出前再次脱敏
- 只监听 127.0.0.1，校验 Host / Origin / CSRF，Cookie 为 HttpOnly + SameSite=Strict
- 公网地址强制 HTTPS，拒绝元数据地址，不跟随重定向，不读取系统代理
- 上游报错原样显示前先遮挡密钥，只当纯文本展示
- SVG 作品移除脚本与外链；HTML 动画在禁止联网的沙箱中运行；不执行模型生成的代码
- 测试记录（题目与回答）未加密，请把 `data` 目录和 Docker 数据卷当作私人数据保管；一致性备份也含明文报告，下载后按私人数据保管
- 诊断日志与上游报错：内部异常只写异常类型、堆栈定位和安全上下文，不写异常原文；上游真实报错仍在报告内显示并自动遮挡密钥
- 数据目录恢复（受控手动流程）：先停止服务（保留现有备份不覆盖）→ 解压备份到新目录，核对 `manifest.json` → 确认 `bench.sqlite3` 与指纹库文件完整 → 用 `--data-dir` 或替换数据卷内容指向恢复后的目录 → 启动后核对报告数与版本。不要在服务运行时覆盖数据库文件

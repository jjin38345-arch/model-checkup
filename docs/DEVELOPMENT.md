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

自动化测试只使用模拟接口，不调用真实模型。

## 打包

| 脚本 | 作用 |
|---|---|
| `scripts/build_windows.cmd` | 跑测试 → 打包 Windows 免安装版 → 生成源码包，输出到 `release/` |
| `scripts/make_source.py` | 只生成源码包 |
| `scripts/upgrade_docker.sh` | 在 WSL 中构建新镜像并切换容器，数据卷保留；`BACKUP=1` 先备份 |
| `scripts/docker_status.sh` | 只读查看容器、镜像、数据卷与可清理空间 |
| `scripts/publish_github.cmd` | 检查无密钥和运行数据后，提交并推送到 GitHub |

发布前在 `backend/pyproject.toml` 修改版本号；打包脚本会检查状态接口、`compose.yml`、`frontend/package.json` 的版本号是否一致。

项目路径含中文时，`build_windows.cmd` 会绕开 `.venv` 启动器、用 `-S` 隔离全局包，并在英文临时目录构建前端。免安装版本身需要放在纯英文路径运行。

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
- Dubias 数据更新只下载 `bundle.json` 和检测器分片（jsDelivr → 国内镜像 → lm.ikale.io 依次尝试），校验 SHA-256 并跑离线自检后才启用；程序内置的版本随程序升级。
- `backend/tests/dubias_conformance.json` 是上游 SDK 的一致性用例，换新的内置数据时要同步更新它和 `vendor/dubias/provenance.json`。
- 作品类题目可在题包里设 `timeout_seconds`（秦始皇 3600、鹈鹕 1800、糖果 900），同时放宽整次请求和读取间隔的超时；这类超时不自动重发。
- 分词器探测（可选）按上游算法自适应挑选测试文本，只读接口返回的输入 token 数，结果只作参考、不影响排名。

## 题目与连接

- 本地改题：客观题和 gpt-6.3-astra专用检测可改标题、题面、参考答案（专用检测只改适用型号和思考强度值），存在本机 `case_overrides`；改过的题版本号带 `+edit-<hash>`。
- 等待时间：带 `timeout_seconds` 的题可在开始页改为 1–120 分钟（`case_timeouts`）。
- 测试连接：`POST /api/profiles/{id}/probe`，发一条短消息（默认 "hi"，256 tokens、60 秒、不重试），最近一次结果显示在密钥列表。
- 报错：`GatewayError.message` 是本地分类说明，`.detail` 是上游原始内容（最多 1500 字，本次密钥和常见密钥格式会被遮挡），界面按纯文本显示。

## 安全设计

- API Key 用 Argon2id 派生密钥 + AES-256-GCM 加密；浏览器只看到掩码，导出前再次脱敏
- 只监听 127.0.0.1，校验 Host / Origin / CSRF，Cookie 为 HttpOnly + SameSite=Strict
- 公网地址强制 HTTPS，拒绝元数据地址，不跟随重定向，不读取系统代理
- 上游报错原样显示前先遮挡密钥，只当纯文本展示
- SVG 作品移除脚本与外链；HTML 动画在禁止联网的沙箱中运行；不执行模型生成的代码
- 测试记录（题目与回答）未加密，请把 `data` 目录和 Docker 数据卷当作私人数据保管

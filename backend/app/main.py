import asyncio
import csv
import io
import json
import os
import re
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field, ValidationError, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .question_packs import EXAMPLE, QuestionPacks
from .config import Settings
from .endpoints import normalize_base_url
from .dubias_store import DubiasStore
from .fingerprint import FingerprintEngine, fingerprint_summary
from .fingerprint_updates import FingerprintStore, FingerprintUpdateError
from .preferences import Preferences, PreferencesPatch
from .runner import RunConfig, Runner
from .schedules import ScheduleCreateBody, ScheduleUpdateBody, ScheduleService
from .rescore import apply_rescore, rescore_preview
from .diagnostics import configure_diagnostics
from .backup import create_backup

APP_VERSION = "0.7.2"
from .storage import Storage, utcnow
from .gateway import Gateway, GatewayError
from .vault import Vault
from .model_cache import ModelCache
from .effort import all_levels

COOKIE = "modelbench_session"


class PasswordBody(BaseModel):
    password: str = Field(min_length=10, max_length=128)


class PasswordChangeBody(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class PortBody(BaseModel):
    port: int = Field(strict=True, ge=1024, le=65535)


class ProfileBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    key: str = Field(min_length=8, max_length=4096)
    protocol: Literal["chat", "responses", "messages"] = "chat"
    base_url: str = Field(min_length=8, max_length=512)

    @field_validator("base_url")
    @classmethod
    def endpoint(cls, value):
        return normalize_base_url(value)

    @field_validator("name", "key")
    @classmethod
    def trim(cls, value):
        value = value.strip()
        if not value or "\r" in value or "\n" in value or any(ord(c) < 32 for c in value):
            raise ValueError("内容为空或包含非法控制字符")
        return value


class ProfileUpdateBody(ProfileBody):
    key: str | None = Field(default=None, max_length=4096)

    @field_validator("name", "key")
    @classmethod
    def trim(cls, value, info):
        if info.field_name == "key" and (value is None or not value.strip()):
            return None
        value = super().trim(value)
        if info.field_name == "key" and len(value) < 8:
            raise ValueError("新密钥至少需要 8 个字符，留空则保留原密钥")
        return value


class ReviewBody(BaseModel):
    score: float = Field(ge=0, le=100, allow_inf_nan=False)
    note: str = Field(default="", max_length=2000)


class RescoreBody(BaseModel):
    revision: int = Field(strict=True, ge=1)


class RerunBody(BaseModel):
    revision: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")


class CaseEditBody(BaseModel):
    prompt: str = Field(min_length=1, max_length=32000)
    expected: Any = None
    title: str | None = Field(default=None, min_length=1, max_length=100)


class DeleteRunsBody(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)

    @field_validator("ids")
    @classmethod
    def check_ids(cls, value):
        if any(not re.fullmatch(r"[0-9a-f]{24}", item) for item in value):
            raise ValueError("记录 ID 不合法")
        return value


class TimeoutBody(BaseModel):
    minutes: int | None = Field(default=None, ge=1, le=120)


class ProbeBody(BaseModel):
    model: str = Field(min_length=1, max_length=512)
    prompt: str = Field(default="hi", min_length=1, max_length=2000)


async def probe_with_disconnect(request: Request, call):
    """等待上游探活结果；客户端关闭弹窗（断开连接）时取消上游请求并返回 None。"""
    task = asyncio.create_task(call())
    try:
        while not task.done():
            if await request.is_disconnected():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                return None
            await asyncio.wait({task}, timeout=0.1)
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


class UpdateBody(BaseModel):
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")


class RollbackBody(BaseModel):
    version: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._-]+$")


def create_app(settings: Settings | None = None, gateway=None):
    settings = settings or Settings()
    configure_diagnostics()
    storage = Storage(settings.data_dir / "bench.sqlite3")
    vault = Vault(storage, settings.session_seconds)
    preferences = Preferences(storage)
    store = FingerprintStore(settings.data_dir, network_provider=preferences.network)
    dubias_store = DubiasStore(settings.data_dir, network_provider=preferences.network)
    engine = FingerprintEngine(settings.data_dir, mode_provider=preferences.fingerprint_mode)
    packs = QuestionPacks(storage)
    runner = Runner(storage, vault, gateway, engine, packs)
    model_cache = ModelCache(storage)
    storage.interrupt_runs()
    maintenance = asyncio.Lock()
    schedules = ScheduleService(storage, runner, vault, maintenance, gateway=gateway)
    restarting = False
    cookie_name = f"{COOKIE}_native_{settings.listen_port}" if settings.runtime_mode == "native" else COOKIE

    @asynccontextmanager
    async def lifespan(app):
        schedules.start()
        yield
        await schedules.shutdown()
        await runner.shutdown()
        vault.sessions.clear()
        storage.close()

    app = FastAPI(title="本地模型检测", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.storage, app.state.vault, app.state.runner = storage, vault, runner
    app.state.fingerprint_store = store
    app.state.schedules = schedules
    app.state.model_cache = model_cache
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        fields = "; ".join(".".join(str(p) for p in e["loc"]) + ": " + e["msg"] for e in error.errors())
        return JSONResponse({"detail": f"输入格式不正确，请检查：{fields}"}, status_code=422)

    @app.exception_handler(ValueError)
    async def value_error(request, error):
        return JSONResponse({"detail": str(error)[:500]}, status_code=400)

    @app.exception_handler(FingerprintUpdateError)
    async def fingerprint_error(request, error):
        status = 404 if error.code == "version_not_found" else 409 if error.code in {"active_version", "protected_version"} else 400
        return JSONResponse({"detail": str(error), "error_code": error.code}, status_code=status)

    @app.exception_handler(GatewayError)
    async def gateway_error(request, error):
        return JSONResponse({"detail": str(error), "kind": error.kind}, status_code=502)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if origin and origin not in settings.allowed_origins:
                return JSONResponse({"detail": "不允许的请求来源"}, status_code=403)
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "不允许跨站访问本地测试台"}, status_code=403)
            if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                chunks, size = [], 0
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > settings.max_body_bytes:
                        return JSONResponse({"detail": "请求超过允许的大小"}, status_code=413)
                    chunks.append(chunk)
                request._body = b"".join(chunks)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers.setdefault("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        return response

    async def session(request: Request):
        current = vault.get_session(request.cookies.get(cookie_name))
        if not current:
            raise HTTPException(401, "请先解锁本地密钥库")
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if not vault.check_csrf(current, request.headers.get("x-csrf-token")):
                raise HTTPException(403, "安全校验失败，请刷新页面重试")
            if restarting:
                raise HTTPException(409, "应用正在切换到新端口")
        return current

    def require_idle():
        # 只等真正的测试任务或定时执行；手动探活最多 60 秒，不阻塞改题/删指纹库等无关操作。
        if runner.tasks or schedules.executing():
            raise HTTPException(409, "请先完成或取消正在排队、运行的测试")

    def check_session(current):
        if not vault.is_active(current):
            raise HTTPException(401, "会话已失效，请重新解锁")
        if restarting:
            raise HTTPException(409, "应用正在切换到新端口")

    def fingerprint_status(data):
        # "Both engines" runs record "<dubias>+<modeltrace>"; count each part.
        report_counts: dict = {}
        for key, count in storage.fingerprint_references().items():
            for part in str(key).split("+"):
                report_counts[part] = report_counts.get(part, 0) + count
        live_versions = {part for rid in runner.tasks if (run := storage.run(rid))
                         for part in str(run.get("fingerprint_version")).split("+")}
        for version in data["versions"]:
            version["in_use"] = version["id"] in live_versions
            version["can_delete"] = (version["id"] != data["active"] and not runner.tasks
                                     and not (data.get("engine") == "dubias" and version.get("origin") == "bundled"))
            version["report_count"] = report_counts.get(version["id"], 0)
        data["engine"] = data.get("engine", "modeltrace")
        data["selected_engine"] = preferences.fingerprint_mode()["engine"]
        return data

    def get_run(run_id):
        run = storage.run(run_id)
        if not run:
            raise HTTPException(404, "测试记录不存在")
        return run

    def require_rescore_idle(run_id, run):
        if run_id in runner.tasks or run.get("status") in {"queued", "running"}:
            raise HTTPException(409, "运行中或排队中的报告不能重判，请先完成或取消测试")

    def present_run(run):
        document = dict(run)
        document["results"] = []
        for item in run["results"]:
            result = {k: v for k, v in item.items() if k not in {"artifact_svg", "artifact_html"}}
            if item.get("artifact_html") and item.get("watermark_code") and "watermark_text_found" not in item:
                # 旧版只匹配源码；仅修正展示提示，不重判或改写历史记录。
                code = item["watermark_code"]
                reason = item.get("reason") or ""
                for legacy in (f"校验码 {code} 已出现在作品中 ✓", f"未找到校验码 {code} ✗"):
                    reason = reason.replace(legacy, f"校验码 {code}：旧版仅检查源码，请在画面右下角人工核对")
                result["reason"] = reason
            if item.get("artifact_svg"):
                result["artifact_url"] = f"/api/runs/{run['id']}/results/{item['id']}/artifact.svg"
            elif item.get("artifact_html"):
                result["artifact_url"] = f"/api/runs/{run['id']}/results/{item['id']}/artifact.html"
            document["results"].append(result)
        document["fingerprint_summary"] = fingerprint_summary(run["results"])
        return document

    def login_response(token, current):
        response = JSONResponse({"csrf": current.csrf})
        response.set_cookie(cookie_name, token, httponly=True, samesite="strict", path="/api", max_age=settings.session_seconds)
        return response

    @app.get("/api/status")
    async def status(request: Request):
        return {"configured": vault.configured, "unlocked": vault.get_session(request.cookies.get(cookie_name)) is not None, "version": APP_VERSION}

    @app.post("/api/vault/setup")
    async def setup(body: PasswordBody):
        return login_response(*vault.setup(body.password))

    @app.post("/api/vault/unlock")
    async def unlock(body: PasswordBody):
        return login_response(*vault.unlock(body.password))

    @app.get("/api/session")
    async def get_session(current=Depends(session)):
        return {"csrf": current.csrf}

    @app.post("/api/vault/lock")
    async def lock(current=Depends(session)):
        async with maintenance:
            await schedules.cancel_owner(current.token_hash)
            await runner.cancel_owner(current.token_hash)
            vault.lock(current)
        response = JSONResponse({"locked": True})
        response.delete_cookie(cookie_name, path="/api")
        return response

    @app.post("/api/vault/change-password")
    async def change_password(body: PasswordChangeBody, current=Depends(session)):
        async with maintenance:
            check_session(current)
            require_idle()
            try:
                vault.change_password(current, body.old_password, body.new_password)
            except sqlite3.Error:
                raise HTTPException(500, "无法写入密钥库，口令和原有密钥均未修改") from None
        response = JSONResponse({"locked": True})
        response.delete_cookie(cookie_name, path="/api")
        return response

    @app.get("/api/settings")
    async def get_preferences(current=Depends(session)):
        return preferences.get()

    @app.patch("/api/settings")
    async def save_preferences(body: PreferencesPatch, current=Depends(session)):
        try:
            return preferences.save(body.model_dump(exclude_none=True))
        except ValidationError as error:
            message = error.errors(include_input=False, include_context=False, include_url=False)[0]["msg"]
            raise HTTPException(422, message.removeprefix("Value error, ")) from None

    @app.get("/api/settings/runtime")
    async def runtime(request: Request, current=Depends(session)):
        mode = settings.runtime_mode
        help_text = {
            "native": "修改后将重启本机服务并打开新地址，需重新解锁。",
            "docker": "在 Compose 目录修改 .env 的 BENCH_PORT（如 BENCH_PORT=8790），确认端口未占用后运行 docker compose up -d。容器内部仍用 8789，命名卷不变。",
            "server": "启动服务时修改 --port，并把 BENCH_ORIGINS 更新为新地址，再重启。",
        }
        return {"mode": mode, "port": settings.public_port or request.url.port, "can_change_port": mode == "native" and settings.native_control is not None, "can_quit": mode == "native" and settings.native_control is not None, "can_open_data_dir": mode == "native" and os.name == "nt", "port_help": help_text.get(mode, help_text["server"]), "data_dir": str(settings.data_dir)}

    @app.get("/api/backup")
    async def download_backup(current=Depends(session)):
        async with maintenance:
            path, download_name = await asyncio.to_thread(create_backup, storage, settings.data_dir, APP_VERSION)
        return FileResponse(path, media_type="application/zip", filename=download_name, background=BackgroundTask(lambda: path.unlink(missing_ok=True)))

    @app.post("/api/settings/open-data-dir", status_code=204)
    async def open_data_dir(current=Depends(session)):
        if settings.runtime_mode != "native" or os.name != "nt":
            raise HTTPException(400, "只有 Windows 免安装版支持打开数据目录；Docker 数据由命名卷管理，请使用备份导出。")
        await asyncio.to_thread(os.startfile, settings.data_dir)
        return Response(status_code=204)

    @app.post("/api/settings/port", status_code=202)
    async def change_port(body: PortBody, background: BackgroundTasks, current=Depends(session)):
        nonlocal restarting
        async with maintenance:
            check_session(current)
            control = settings.native_control
            if settings.runtime_mode != "native" or control is None:
                raise HTTPException(409, "当前运行方式需通过启动配置修改端口")
            require_idle()
            new_url = control.prepare_port_change(body.port)
            restarting = True
            background.add_task(control.restart)
            response = JSONResponse({"new_url": new_url, "restarting": True}, status_code=202)
            response.delete_cookie(cookie_name, path="/api")
            return response

    @app.post("/api/app/quit", status_code=202)
    async def quit_app(background: BackgroundTasks, current=Depends(session)):
        nonlocal restarting
        async with maintenance:
            check_session(current)
            control = settings.native_control
            if settings.runtime_mode != "native" or control is None:
                raise HTTPException(409, "只有 Windows 免安装版可以从网页退出")
            require_idle()
            restarting = True
            background.add_task(control.close)
            response = JSONResponse({"quitting": True}, status_code=202)
            response.delete_cookie(cookie_name, path="/api")
            return response

    @app.get("/api/profiles")
    async def profiles(current=Depends(session)):
        probes = storage.meta("profile_probes") or {}
        return [{**p, "last_probe": probes.get(p["id"]), "model_cache": model_cache.get(p["id"])} for p in storage.profiles()]

    @app.post("/api/profiles/{profile_id}/probe")
    async def probe_profile(profile_id: str, body: ProbeBody, request: Request, current=Depends(session)):
        """探活：用这把密钥发一条很短的请求（默认 "hi"），看接口能否连通、模型能否正常回复。"""
        profile = storage.profile(profile_id)
        if not profile:
            raise HTTPException(404, "密钥配置不存在")
        if schedules.busy():
            raise HTTPException(409, "定时任务或另一次探活正在进行，请稍后再手动探活")
        key = vault.decrypt_profile(current, profile_id)
        gateway = runner.gateway or Gateway(profile["base_url"])
        result = {"model": body.model, "protocol": profile["protocol"], "prompt": body.prompt, "at": utcnow()}
        # 手动探活也计入忙碌：到期的定时计划在你完成这次探测前只会跳过，不并发发起请求。
        schedules.begin_manual_probe()
        try:
            response = await probe_with_disconnect(request, lambda: gateway.generate(
                key=key, model=body.model, protocol=profile["protocol"],
                messages=[{"role": "user", "content": body.prompt}], max_tokens=256, timeout=60))
            if response is None:
                # 客户端关闭了弹窗：中止上游请求，不把这次取消记成探测结果。
                return Response(status_code=499)
            text = response.get("text") or ""
            result.update(ok=True, text=text[:2000], truncated=len(text) > 2000, finish_reason=response.get("finish_reason"),
                          metrics=response.get("metrics") or {})
        except GatewayError as error:
            result.update(ok=False, error=error.message, detail=error.detail, error_kind=error.kind,
                          metrics=error.metrics or {}, diagnostic=error.diagnostic)
        finally:
            schedules.end_manual_probe()
        summary = {k: result.get(k) for k in ("ok", "model", "at", "error_kind")}
        summary["total_ms"] = (result.get("metrics") or {}).get("total_ms")
        probes = storage.meta("profile_probes") or {}
        known = {p["id"] for p in storage.profiles()}
        probes = {k: v for k, v in probes.items() if k in known}
        probes[profile_id] = summary
        storage.set_meta("profile_probes", probes)
        return result

    @app.post("/api/profiles")
    async def add_profile(body: ProfileBody, current=Depends(session)):
        if len(storage.profiles()) >= 100:
            raise HTTPException(400, "最多保存 100 个密钥配置")
        return vault.encrypt_profile(current, body.name, body.key, body.protocol, body.base_url)

    @app.put("/api/profiles/{profile_id}")
    async def update_profile(profile_id: str, body: ProfileUpdateBody, current=Depends(session)):
        existing = storage.profile(profile_id)
        if not existing:
            raise HTTPException(404, "密钥配置不存在")
        if schedules.executing():
            raise HTTPException(409, "请先等待正在执行的定时任务结束，再进行编辑")
        if schedules.in_use(profile_id):
            raise HTTPException(409, "有定时计划引用此密钥；请先归档相关计划，再进行编辑")
        if any(storage.run(rid)["config"].get("profile_id") == profile_id or (storage.run(rid)["config"].get("judge") or {}).get("profile_id") == profile_id for rid in runner.tasks):
            raise HTTPException(409, "请先完成或取消使用此密钥的测试，再进行编辑")
        result = vault.update_profile(current, profile_id, body.name, body.key, body.protocol, body.base_url)
        # 换密钥、地址或协议后，旧模型列表不再代表这把密钥能调用的模型。
        if body.key is not None or body.base_url != existing["base_url"] or body.protocol != existing["protocol"]:
            model_cache.drop(profile_id)
        return {**result, "model_cache": model_cache.get(profile_id)}

    @app.delete("/api/profiles/{profile_id}")
    async def remove_profile(profile_id: str, current=Depends(session)):
        if not storage.profile(profile_id):
            raise HTTPException(404, "密钥配置不存在")
        if schedules.executing():
            raise HTTPException(409, "请先等待正在执行的定时任务结束，再进行删除")
        if schedules.in_use(profile_id):
            raise HTTPException(409, "有定时计划引用此密钥；请先归档相关计划，再删除密钥")
        if any(storage.run(rid)["config"].get("profile_id") == profile_id or (storage.run(rid)["config"].get("judge") or {}).get("profile_id") == profile_id for rid in runner.tasks):
            raise HTTPException(409, "请先完成或取消使用此密钥的测试")
        storage.delete_profile(profile_id)
        model_cache.drop(profile_id)
        return {"deleted": True}

    @app.get("/api/profiles/{profile_id}/models")
    async def models(profile_id: str, current=Depends(session)):
        if not storage.profile(profile_id):
            raise HTTPException(404, "密钥配置不存在")
        cached = model_cache.get(profile_id)
        if not cached:
            return {"models": [], "fetched_at": None, "cached": False}
        return {"models": [{"id": item} for item in cached["models"]], "fetched_at": cached["fetched_at"], "cached": True}

    @app.post("/api/profiles/{profile_id}/models/refresh")
    async def refresh_models(profile_id: str, current=Depends(session)):
        profile = storage.profile(profile_id)
        if not profile:
            raise HTTPException(404, "密钥配置不存在")
        key = vault.decrypt_profile(current, profile_id)
        gateway = runner.gateway or Gateway(profile["base_url"])
        fetched = await model_cache.fetch(profile_id, lambda: gateway.models(key))
        ids = [item["id"] for item in fetched]
        saved = model_cache.save(profile_id, ids)
        return {"models": [{"id": item} for item in saved["models"]], "fetched_at": saved["fetched_at"], "cached": True}

    @app.get("/api/effort-levels")
    async def effort_levels(current=Depends(session)):
        return all_levels()

    @app.get("/api/catalog")
    async def catalog(current=Depends(session)):
        return packs.public()

    @app.get("/api/packs")
    async def list_packs(current=Depends(session)):
        return packs.summaries()

    @app.delete("/api/packs/{digest}", status_code=204)
    async def delete_pack(digest: str, current=Depends(session)):
        require_idle()
        packs.delete(digest)
        return Response(status_code=204)

    @app.get("/api/packs/example")
    async def example_pack(current=Depends(session)):
        return Response(json.dumps(EXAMPLE, ensure_ascii=False, indent=2), media_type="application/json", headers={"Content-Disposition": 'attachment; filename="example-pack.json"'})

    @app.post("/api/packs/import")
    async def import_pack(body: dict, current=Depends(session)):
        return packs.import_pack(body)

    @app.get("/api/cases/{case_id}/edit")
    async def case_editor(case_id: str, current=Depends(session)):
        return packs.editor(case_id)

    @app.put("/api/cases/{case_id}/edit")
    async def save_case_edit(case_id: str, body: CaseEditBody, current=Depends(session)):
        # 测试运行中逐题读取题目，改题会让同一份报告混用新旧题面，所以要求空闲。
        require_idle()
        return packs.save_override(case_id, body.prompt, body.expected, body.title)

    @app.put("/api/cases/{case_id}/timeout")
    async def set_case_timeout(case_id: str, body: TimeoutBody, current=Depends(session)):
        # minutes 为空或等于默认值即恢复默认
        require_idle()
        return packs.set_timeout(case_id, body.minutes)

    @app.delete("/api/cases/{case_id}/edit")
    async def reset_case_edit(case_id: str, current=Depends(session)):
        require_idle()
        return packs.reset_override(case_id)

    @app.post("/api/runs/preview")
    async def preview(body: RunConfig, current=Depends(session)):
        return runner.preview(body)

    @app.post("/api/runs")
    async def start_run(body: RunConfig, current=Depends(session)):
        async with maintenance:
            check_session(current)
            return {"id": runner.create(body, current)}

    @app.get("/api/runs")
    async def list_runs(
        limit: int | None = Query(default=None, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        status: Literal["queued", "running", "completed", "cancelled", "interrupted", "failed"] | None = None,
        q: str | None = Query(default=None, max_length=200),
        current=Depends(session),
    ):
        # 指定分页/筛选参数时只提取摘要；无参数响应保留给旧版内部调用与兼容测试。
        if limit is not None or status is not None or q is not None or offset:
            query = q.strip() if q and q.strip() else None
            return storage.run_page(limit or 25, offset, status, query)
        names = {p["id"]: p["name"] for p in storage.profiles()}
        rows = []
        for run in storage.runs():
            row = {k: run[k] for k in ("id", "status", "created_at", "models", "total", "completed")}
            profile_id = (run.get("config") or {}).get("profile_id")
            row["profile_name"] = run.get("profile_name") or names.get(profile_id)
            row["profile_exists"] = profile_id in names
            row["protocol"] = run.get("protocol")
            rows.append(row)
        return rows

    @app.get("/api/runs/ids")
    async def list_run_ids(
        status: Literal["queued", "running", "completed", "cancelled", "interrupted", "failed"] | None = None,
        q: str | None = Query(default=None, max_length=200),
        exclude_live: bool = False,
        current=Depends(session),
    ):
        query = q.strip() if q and q.strip() else None
        ids = storage.run_ids(status, query, exclude_live)
        return {"ids": ids, "total": len(ids)}

    @app.post("/api/runs/delete")
    async def delete_runs(body: DeleteRunsBody, current=Depends(session)):
        """批量删除记录；排队或运行中的记录跳过，不会中断任务。"""
        async with maintenance:
            check_session(current)
            deleted, skipped = [], []
            for run_id in dict.fromkeys(body.ids):
                run = storage.run(run_id)
                if not run:
                    continue
                if run_id in runner.tasks or run["status"] in {"queued", "running"}:
                    skipped.append(run_id)
                    continue
                storage.delete_run(run_id)
                deleted.append(run_id)
        return {"deleted": deleted, "skipped": skipped}

    @app.get("/api/runs/{run_id}")
    async def run_detail(run_id: str, current=Depends(session)):
        return present_run(get_run(run_id))

    @app.delete("/api/runs/{run_id}", status_code=204)
    async def delete_run(run_id: str, current=Depends(session)):
        async with maintenance:
            check_session(current)
            run = get_run(run_id)
            if run_id in runner.tasks or run["status"] in {"queued", "running"}:
                raise HTTPException(409, "请先完成或取消该测试，再删除记录")
            storage.delete_run(run_id)
        return Response(status_code=204)

    @app.post("/api/runs/{run_id}/retry", status_code=202)
    async def retry_run(run_id: str, current=Depends(session)):
        async with maintenance:
            check_session(current)
            get_run(run_id)
            return runner.retry(run_id, current)

    @app.post("/api/runs/{run_id}/rerun", status_code=202)
    async def rerun_run(run_id: str, body: RerunBody, current=Depends(session)):
        """按原配置重跑全部模型与题目，作为一条独立的新记录。"""
        async with maintenance:
            check_session(current)
            get_run(run_id)
            try:
                return {"id": runner.rerun(run_id, current, body.revision)}
            except ValueError as error:
                if "预估已过期" in str(error):
                    raise HTTPException(409, str(error)) from None
                raise

    @app.get("/api/runs/{run_id}/rerun-preview")
    async def rerun_preview(run_id: str, current=Depends(session)):
        get_run(run_id)
        check_session(current)
        return runner.rerun_preview(run_id, current)

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel(run_id: str, current=Depends(session)):
        get_run(run_id)
        return present_run(await runner.cancel(run_id))

    @app.get("/api/schedules")
    async def list_schedules(current=Depends(session)):
        return schedules.list()

    @app.get("/api/schedules/{schedule_id}")
    async def get_schedule(schedule_id: str, current=Depends(session)):
        try:
            return schedules.get(schedule_id)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.post("/api/schedules/preview")
    async def preview_schedule(body: ScheduleCreateBody, current=Depends(session)):
        check_session(current)
        return schedules.preview_create(body, current)

    @app.post("/api/schedules", status_code=201)
    async def create_schedule(body: ScheduleCreateBody, current=Depends(session)):
        async with maintenance:
            check_session(current)
            return schedules.create(body, current)

    @app.post("/api/schedules/{schedule_id}/preview")
    async def preview_schedule_update(schedule_id: str, body: ScheduleUpdateBody, current=Depends(session)):
        check_session(current)
        try:
            return schedules.preview_update(schedule_id, body, current)
        except ValueError as error:
            raise HTTPException(404 if str(error) == "定时计划不存在" else 400, str(error)) from None

    @app.patch("/api/schedules/{schedule_id}")
    async def update_schedule(schedule_id: str, body: ScheduleUpdateBody, current=Depends(session)):
        async with maintenance:
            check_session(current)
            try:
                return await schedules.update(schedule_id, body, current)
            except ValueError as error:
                raise HTTPException(404 if str(error) == "定时计划不存在" else 400, str(error)) from None

    @app.delete("/api/schedules/{schedule_id}", status_code=204)
    async def delete_schedule(schedule_id: str, current=Depends(session)):
        async with maintenance:
            check_session(current)
            try:
                await schedules.delete(schedule_id)
            except ValueError as error:
                raise HTTPException(404, str(error)) from None
        return Response(status_code=204)

    @app.get("/api/schedules/{schedule_id}/results")
    async def schedule_results(schedule_id: str, current=Depends(session)):
        try:
            return schedules.results(schedule_id)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str, request: Request, current=Depends(session)):
        get_run(run_id)

        async def generate():
            revision = -1
            while not await request.is_disconnected():
                if vault.get_session(request.cookies.get(cookie_name)) is None:
                    yield 'data: {"type":"done"}\n\n'
                    return
                latest = storage.revision(run_id)
                if not latest:
                    yield 'data: {"type":"done"}\n\n'
                    return
                if latest != revision:
                    revision = latest
                    finished = get_run(run_id)["status"] not in {"running", "queued"}
                    data = {"type": "done" if finished else "update"}
                    yield f"id: {revision}\ndata: {json.dumps(data)}\n\n"
                    if finished:
                        return
                await asyncio.sleep(0.5)
        return StreamingResponse(generate(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.get("/api/runs/{run_id}/rescore-preview")
    async def rescore_run_preview(run_id: str, current=Depends(session)):
        async with maintenance:
            run = get_run(run_id)
            require_rescore_idle(run_id, run)
            result = rescore_preview(run)
            result["revision"] = storage.revision(run_id)
            return result

    @app.post("/api/runs/{run_id}/rescore")
    async def rescore_run(run_id: str, body: RescoreBody, current=Depends(session)):
        async with maintenance:
            run = get_run(run_id)
            require_rescore_idle(run_id, run)
            if body.revision != storage.revision(run_id):
                raise HTTPException(409, "报告在预览后已变化，请重新预览再重判")
            updated, summary = apply_rescore(run)
            if not summary["eligible"]:
                raise HTTPException(400, "这份报告没有支持离线重判的客观题")
            storage.save_run(updated)
            return {"run": present_run(updated), "summary": summary}

    @app.post("/api/runs/{run_id}/results/{result_id}/review")
    async def review(run_id: str, result_id: str, body: ReviewBody, current=Depends(session)):
        async with maintenance:
            run = get_run(run_id)
            result = next((r for r in run["results"] if r["id"] == result_id), None)
            if result is None:
                raise HTTPException(404, "题目记录不存在")
            if result["module"] != "svg" or not (result.get("artifact_svg") or result.get("artifact_html")):
                raise HTTPException(400, "此结果不支持主观作品评分")
            result.setdefault("reviews", []).append({"score": body.score, "note": body.note, "created_at": utcnow(), "source": "human"})
            result["score"] = body.score
            result["score_source"] = "human"
            result["status"] = "review"
            storage.save_run(run)
            return present_run(run)

    @app.get("/api/runs/{run_id}/results/{result_id}/artifact.svg")
    async def artifact(run_id: str, result_id: str, current=Depends(session)):
        result = next((r for r in get_run(run_id)["results"] if r["id"] == result_id), None)
        if not result or not result.get("artifact_svg"):
            raise HTTPException(404, "作品不存在")
        return Response(result["artifact_svg"], media_type="image/svg+xml", headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox", "Content-Disposition": 'inline; filename="artwork.svg"'})

    @app.get("/api/runs/{run_id}/results/{result_id}/artifact.html")
    async def artifact_html(run_id: str, result_id: str, current=Depends(session)):
        result = next((r for r in get_run(run_id)["results"] if r["id"] == result_id), None)
        if not result or not result.get("artifact_html"):
            raise HTTPException(404, "作品不存在")
        # 模型写的网页：只在 sandbox 里运行脚本（不同源、读不到 Cookie），并禁止一切联网和表单。
        policy = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
                  "font-src data:; media-src data: blob:; connect-src 'none'; form-action 'none'; base-uri 'none'; sandbox allow-scripts")
        # 注入一小段脚本，把页面实际高度告诉报告页，让预览框自动撑开到能完整展示。
        # 只在内容超出可视区域时才请求加高：很多页面用 100vh 撑满窗口，按 scrollHeight 直接放大会越撑越高。
        reporter = ("<script>(function(){function s(){var d=document.documentElement,b=document.body;"
                    "parent.postMessage({modelcheckupHeight:Math.max(d.scrollHeight,b?b.scrollHeight:0),"
                    "modelcheckupViewport:innerHeight},'*')}"
                    "addEventListener('load',s);setTimeout(s,300);setTimeout(s,1500);"
                    "if(window.ResizeObserver)new ResizeObserver(s).observe(document.documentElement)})();</script>")
        html = result["artifact_html"]
        index = html.lower().rfind("</body>")
        html = html[:index] + reporter + html[index:] if index >= 0 else html + reporter
        return Response(html, media_type="text/html; charset=utf-8",
                        headers={"Content-Security-Policy": policy, "Content-Disposition": 'inline; filename="animation.html"'})

    @app.get("/api/runs/{run_id}/export/{format}")
    async def export(run_id: str, format: Literal["json", "csv"], current=Depends(session)):
        run = present_run(get_run(run_id))
        if format == "json":
            content, media = json.dumps(run, ensure_ascii=False, indent=2), "application/json"
        else:
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(["模型", "题目", "模块", "状态", "评分", "理由", "回答", "总耗时毫秒", "输入tokens", "输出tokens", "评分规则", "重判时间", "重判来源"])
            for result in run["results"]:
                last_rescore = result.get("last_rescore") or {}
                values = [result["model"], result["title"], result["module"], result["status"], result["score"], result["reason"], result["answer"], result["metrics"].get("total_ms"), result["metrics"].get("input_tokens"), result["metrics"].get("output_tokens"), result.get("scoring_version") or run.get("scoring_version"), last_rescore.get("at"), last_rescore.get("source")]
                writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else v for v in values])
            content, media = "\ufeff" + output.getvalue(), "text/csv; charset=utf-8"
        return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="model-bench-{run_id}.{format}"'})

    @app.get("/api/fingerprints")
    async def fingerprints(current=Depends(session)):
        return fingerprint_status(await asyncio.to_thread(store.status))

    @app.get("/api/fingerprints/export")
    async def export_fingerprints(version: str | None = None, current=Depends(session)):
        bundle = await asyncio.to_thread(store.export_bundle, version)
        return Response(json.dumps(bundle), media_type="application/json", headers={"Content-Disposition": 'attachment; filename="modeltrace-offline-bundle.json"'})

    @app.post("/api/fingerprints/check")
    async def check_fingerprints(current=Depends(session)):
        return await store.check()

    @app.post("/api/fingerprints/update")
    async def update_fingerprints(body: UpdateBody, current=Depends(session)):
        return fingerprint_status(await store.update(body.commit))

    @app.post("/api/fingerprints/activate")
    @app.post("/api/fingerprints/rollback")
    async def activate_fingerprints(body: RollbackBody, current=Depends(session)):
        return fingerprint_status(await asyncio.to_thread(store.rollback, body.version))

    @app.delete("/api/fingerprints/{version}")
    async def delete_fingerprints(version: str, current=Depends(session)):
        async with maintenance:
            check_session(current)
            require_idle()
            deletion = asyncio.create_task(asyncio.to_thread(store.delete, version))
            try:
                data = await asyncio.shield(deletion)
            except asyncio.CancelledError:
                await asyncio.gather(deletion, return_exceptions=True)
                raise
        return fingerprint_status(data)

    @app.get("/api/fingerprints/dubias")
    async def dubias_fingerprints(current=Depends(session)):
        return fingerprint_status(await asyncio.to_thread(dubias_store.status))

    @app.post("/api/fingerprints/dubias/check")
    async def check_dubias(current=Depends(session)):
        return await asyncio.to_thread(dubias_store.check)

    @app.post("/api/fingerprints/dubias/update")
    async def update_dubias(current=Depends(session)):
        return fingerprint_status(await asyncio.to_thread(dubias_store.update))

    @app.post("/api/fingerprints/dubias/activate")
    async def activate_dubias(body: RollbackBody, current=Depends(session)):
        return fingerprint_status(await asyncio.to_thread(dubias_store.activate, body.version))

    @app.delete("/api/fingerprints/dubias/{version}")
    async def delete_dubias(version: str, current=Depends(session)):
        async with maintenance:
            check_session(current)
            require_idle()
            deletion = asyncio.create_task(asyncio.to_thread(dubias_store.delete, version))
            try:
                data = await asyncio.shield(deletion)
            except asyncio.CancelledError:
                await asyncio.gather(deletion, return_exceptions=True)
                raise
        return fingerprint_status(data)

    @app.post("/api/fingerprints/import")
    async def import_fingerprints(body: dict, current=Depends(session)):
        return fingerprint_status(await asyncio.to_thread(store.import_bundle, body))

    @app.get("/{path:path}")
    async def frontend(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "接口不存在")
        base = settings.dist_dir.resolve()
        requested = (base / path).resolve()
        if not requested.is_relative_to(base):
            raise HTTPException(404)
        if requested.is_file():
            return FileResponse(requested)
        if path and Path(path).suffix:
            raise HTTPException(404)
        index = base / "index.html"
        if index.is_file():
            return FileResponse(index)
        return JSONResponse({"detail": "前端尚未构建；开发时访问 Vite 地址"}, status_code=503)

    return app

"""定时计划：只保存设置与有限结果，不保存密钥或会话令牌。

参考 Sub2API 的计划 / 执行 / 历史分离；本机实现采用固定间隔与单执行队列，
避免非原子到期查询造成重复请求。服务离线或密钥库锁定时跳过，不补跑。
"""
from __future__ import annotations

import asyncio
import copy
import logging
import secrets
import time
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .diagnostics import log_internal_error
from .execution import connection_view, digest
from .gateway import Gateway, GatewayError
from .runner import RunConfig, redact
from .outcomes import history_outcome

MAX_SCHEDULES = 50
PROBE_OUTPUT_LIMIT = 256
LEGACY_REASON = "旧计划没有完整的费用确认，请重新预览并确认后再启用"
CONFIRMATION_FIELDS = {"confirmed_revision", "confirmed_config_hash", "confirmed_interval_minutes",
                       "confirmed_worst_requests", "confirmed_output_tokens"}
LOGGER = logging.getLogger(__name__)


class ScheduleConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str | None = Field(default=None, max_length=128)
    config_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    worst_requests: int = Field(strict=True, ge=0, le=240)
    interval_minutes: int = Field(strict=True, ge=5, le=10080)
    accepted: bool = Field(default=False, strict=True)


def _clean_name(value: str) -> str:
    value = value.strip()
    if not value or any(ord(c) < 32 for c in value):
        raise ValueError("计划名称不能为空或包含控制字符")
    return value


class ScheduleCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{16,80}$")
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["run", "probe"]
    interval_minutes: int = Field(strict=True, ge=5, le=10080)
    enabled: bool = Field(default=False, strict=True)
    max_results: int = Field(default=50, strict=True, ge=1, le=200)
    source_run_id: str | None = Field(default=None, max_length=100)
    profile_id: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=512)
    confirmation: ScheduleConfirmation | None = None

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        return _clean_name(value)

    @field_validator("source_run_id", "profile_id", "model")
    @classmethod
    def clean_optional(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError("计划字段不能为空或包含控制字符")
        return value

    @model_validator(mode="after")
    def check_kind_fields(self):
        if self.kind == "run":
            if not self.source_run_id:
                raise ValueError("整份重测计划需要来源报告")
            if self.profile_id is not None or self.model is not None:
                raise ValueError("整份重测计划不接受探活密钥或模型字段")
        else:
            if self.source_run_id is not None:
                raise ValueError("定时探活计划不接受来源报告")
            if not self.profile_id or not self.model:
                raise ValueError("定时探活计划需要密钥和模型")
        return self


class ScheduleUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=80)
    interval_minutes: int | None = Field(default=None, strict=True, ge=5, le=10080)
    enabled: bool | None = Field(default=None, strict=True)
    max_results: int | None = Field(default=None, strict=True, ge=1, le=200)
    confirmation: ScheduleConfirmation | None = None

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        return None if value is None else _clean_name(value)

    @model_validator(mode="after")
    def require_change(self):
        if all(getattr(self, name) is None for name in ("name", "interval_minutes", "enabled", "max_results")):
            raise ValueError("没有可更新的计划设置")
        return self


class ScheduleService:
    def __init__(self, storage, runner, vault, maintenance=None, gateway=None, clock=None):
        self.storage = storage
        self.runner = runner
        self.vault = vault
        self.maintenance = maintenance
        self.gateway = gateway
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._started_at: datetime | None = None
        self._loop_task: asyncio.Task | None = None
        self._execution: dict | None = None
        self._closing = False
        self._wake = asyncio.Event()
        self._tick_lock = asyncio.Lock()
        self._manual_probes = 0

    def _now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime):
            raise TypeError("clock 必须返回 datetime")
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _parse(value: str) -> datetime:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None:
            result = result.replace(tzinfo=timezone.utc)
        return result.astimezone(timezone.utc)

    def _next_at(self, now: datetime, minutes: int) -> str:
        return (now + timedelta(minutes=minutes)).isoformat()

    def _public_many(self, docs):
        items = [copy.deepcopy({k: value for k, value in doc.items() if not k.startswith("_")}) for doc in docs]
        # 保留执行时原判；旧报告和后来人工评分的作品从轻量索引批量投影。
        entries = [entry for plan in items if plan.get("kind") == "run" for entry in plan.get("history") or []
                   if isinstance(entry.get("result_counts"), dict)
                   and (entry.get("legacy_counts", True) or entry["result_counts"].get("review"))]
        ids = list(dict.fromkeys(entry["run_id"] for entry in entries if entry.get("run_id")))
        counts = self.storage.result_counts_for(ids) if ids else {}
        for entry in entries:
            entry.setdefault("legacy_counts", True)
            display = counts.get(entry.get("run_id"))
            if display is not None:
                entry["display_result_counts"] = dict(display)
        return items

    def _public(self, doc: dict) -> dict:
        return self._public_many([doc])[0]

    def _mutate(self, schedule_id: str, change):
        for _ in range(8):
            doc = self.storage.schedule(schedule_id)
            if not doc:
                return None
            if change(doc) is False:
                return None
            revision = doc.get("_rev", 1)
            doc["_rev"] = revision + 1
            if self.storage.save_schedule(doc, revision):
                return doc
        return None

    @staticmethod
    def _entry(now, status, reason=None, error=None, total_ms=None, run_id=None, result_counts=None):
        entry = {"id": secrets.token_hex(8), "at": now.isoformat(), "status": status}
        if reason:
            entry["reason"] = reason
        if error:
            entry["error"] = str(error)[:1500]
        if total_ms is not None:
            try:
                entry["total_ms"] = float(total_ms)
            except (TypeError, ValueError):
                pass
        if run_id:
            entry["run_id"] = run_id
        if result_counts:
            entry["result_counts"] = dict(result_counts)
            entry["legacy_counts"] = False
        return entry

    def _finish(self, schedule_id, entry):
        def change(doc):
            history = [entry] + list(doc.get("history") or [])
            doc["history"] = history[: doc["max_results"]]
            doc["last_run_at"] = entry["at"]
            doc["last_status"] = entry["status"]
        return self._mutate(schedule_id, change)

    def _record_and_reschedule(self, schedule_id, status, reason, now, next_at):
        entry = self._entry(now, status, reason=reason)

        def change(doc):
            doc["next_run_at"] = next_at.isoformat() if isinstance(next_at, datetime) else next_at
            history = [entry] + list(doc.get("history") or [])
            doc["history"] = history[: doc["max_results"]]
            doc["last_run_at"] = now.isoformat()
            doc["last_status"] = status
        return self._mutate(schedule_id, change)

    def _source_config(self, source_run_id, session):
        if session is not None:
            preview = self.runner.rerun_preview(source_run_id, session)
        else:
            config = self.runner.rerun_config(source_run_id).model_dump(mode="json")
            preview = {"config": config, "revision": None}
        config = copy.deepcopy(preview["config"])
        config["watermark_code"] = None
        config["source_run_id"] = config["source_result_id"] = None
        return config, preview

    def _preview(self, doc, session, interval_minutes):
        # 仅新建时读取来源报告；以后始终预览已保存的配置，不能跟随来源变化或删除。
        source = {}
        judge = None
        if doc["kind"] == "run":
            if doc.get("_rev") and not isinstance(doc.get("config"), dict):
                raise ValueError("计划缺少已保存的配置，请新建计划")
            if "config" in doc:
                config = doc["config"]
            else:
                config, source = self._source_config(doc["source_run_id"], session)
            run_config = RunConfig.model_validate(copy.deepcopy(config))
            run_config.watermark_code = None
            config = run_config.model_dump(mode="json")
            profile = self.storage.profile(run_config.profile_id)
            if not profile:
                raise ValueError("计划引用的连接已不存在")
            if run_config.judge:
                judge = self.storage.profile(run_config.judge.profile_id)
                if not judge:
                    raise ValueError("计划引用的裁判连接已不存在")
            estimate = self.runner.preview(run_config)
            warnings = list(estimate.get("warnings") or [])
            result = {
                "kind": "run", "config": config, "profile_name": profile["name"], "protocol": profile["protocol"],
                "pack_version": estimate.get("pack_version", source.get("pack_version")),
                "fingerprint_version": estimate.get("fingerprint_version", source.get("fingerprint_version")),
            }
        else:
            profile = self.storage.profile(doc.get("profile_id") or "")
            if not profile:
                raise ValueError("密钥配置不存在")
            config = {"kind": "probe", "profile_id": profile["id"], "model": doc["model"]}
            estimate = {"requests": 1, "worst_requests": 1, "worst_output_tokens": PROBE_OUTPUT_LIMIT}
            warnings = ["每次执行只发送一条短消息；锁定、离线或任务繁忙时跳过，不补跑。"]
            result = {"kind": "probe", "config": config, "profile_name": profile["name"], "protocol": profile["protocol"], "model": doc["model"]}
        if session is not None:
            for ref in (profile, judge):
                if ref:
                    self.vault.decrypt_profile(session, ref["id"])
        worst = estimate["worst_requests"]
        if type(worst) is not int or not 0 <= worst <= 240:
            raise ValueError("单轮最多 240 次预计请求，请减少模型、题目或重复次数")
        output = estimate.get("worst_output_tokens")  # 不用基础用量代替未知的最坏上限。
        if output is not None and (type(output) is not int or output < 0):
            raise ValueError("计划的输出额度无效，请重新预览")
        config_hash = digest(config)
        versions = getattr(self.runner, "_connection_versions", None)
        connections = versions(profile, judge) if callable(versions) else [
            [ref["id"], ref["protocol"], ref["base_url"], self.storage.meta("credential_version:" + ref["id"])]
            for ref in (profile, judge) if ref
        ]
        # 与旧调用方共用原确认结构；额度、逐题上限和连接版本也纳入 revision。
        revision = digest({
            "kind": doc["kind"], "config_hash": config_hash, "plan": estimate.get("revision"),
            "profiles": connections,
            "requests": estimate["requests"], "worst_requests": worst, "worst_output_tokens": output,
            "case_limits": estimate.get("case_limits", {}), "interval_minutes": interval_minutes,
        })
        result.update({
            "revision": revision,
            "interval_minutes": interval_minutes,
            "requests": estimate["requests"],
            "worst_requests": worst, "worst_output_tokens": output,
            "case_limits": estimate.get("case_limits", {}),
            "profile": connection_view(self.storage, profile), "judge_profile": connection_view(self.storage, judge),
            "warnings": warnings,
            "confirmation": {
                "revision": revision, "config_hash": config_hash,
                "worst_requests": worst,
                "interval_minutes": interval_minutes, "accepted": False,
            },
        })
        return result

    @staticmethod
    def _snapshot(preview):
        return {
            "confirmed_revision": preview["revision"],
            "confirmed_config_hash": preview["confirmation"]["config_hash"],
            "confirmed_interval_minutes": preview["interval_minutes"],
            "confirmed_worst_requests": preview["worst_requests"],
            "confirmed_output_tokens": preview["worst_output_tokens"],
        }

    def _confirm(self, doc, preview):
        if doc["kind"] == "run":
            doc["config"] = copy.deepcopy(preview["config"])
        if doc.get("last_status") == "needs_confirmation":
            doc["last_status"] = doc["history"][0]["status"] if doc.get("history") else None
        doc.update(self._snapshot(preview), needs_confirmation=False, confirmation_reason="")

    def _require_confirmation(self, plan, reason):
        # 不往有条数上限的历史塞入系统提示，以免挤掉真实执行记录。
        def pause(doc):
            if doc.get("_rev") != plan.get("_rev") or doc.get("deleted_at"):
                return False
            doc.update(enabled=False, next_run_at=None, needs_confirmation=True, confirmation_reason=reason,
                       last_status="needs_confirmation", updated_at=self._now().isoformat())
        self._mutate(plan["id"], pause)

    def _prepare_existing(self, plan):
        minutes = plan.get("interval_minutes")
        if type(minutes) is not int or not 5 <= minutes <= 10080 or plan.get("needs_confirmation"):
            self._require_confirmation(plan, "计划存在待确认的设置，请重新预览并确认")
            return None
        if CONFIRMATION_FIELDS.issubset(plan) and plan.get("confirmed_revision"):
            return plan
        if plan["kind"] == "probe" and CONFIRMATION_FIELDS.isdisjoint(plan):
            # 老版探活仅授权 1 条 hi、256 tokens；部分缺失的新版快照不能按旧版放行。
            try:
                preview = self._preview(plan, None, plan["interval_minutes"])
            except (ValueError, TypeError, KeyError):
                self._require_confirmation(plan, "计划引用的连接已不可用，请重新预览并确认")
                return None

            def migrate(doc):
                if doc.get("_rev") != plan.get("_rev"):
                    return False
                self._confirm(doc, preview)

            return self._mutate(plan["id"], migrate)
        self._require_confirmation(plan, LEGACY_REASON)
        return None

    def _check_budget(self, plan):
        try:
            current = self._preview(plan, None, plan["interval_minutes"])
        except Exception as error:
            if not isinstance(error, (ValueError, TypeError, KeyError)):
                log_internal_error("定时计划无法复核", error, schedule_id=plan["id"])
            self._require_confirmation(plan, "计划的连接、题目或额度已不可用，请重新预览并确认")
            return False
        if any(key not in plan or plan[key] != value for key, value in self._snapshot(current).items()):
            self._require_confirmation(plan, "计划配置、连接、题目或请求额度已变化，请重新预览并确认")
            return False
        return True

    def _validated_preview(self, doc, confirmation, interval_minutes, session):
        if confirmation is None or not confirmation.accepted:
            raise ValueError("启用定时计划前，请先查看请求量并明确确认费用风险")
        preview = self._preview(doc, session, interval_minutes)
        expected = preview["confirmation"]
        actual = confirmation.model_dump()
        if any(actual.get(key) != expected.get(key) for key in ("revision", "config_hash", "worst_requests", "interval_minutes")):
            raise ValueError("计划配置或预估已变化，请重新预览并确认")
        return preview

    def preview_create(self, body: ScheduleCreateBody, session):
        if session is not None and not self.vault.is_active(session):
            raise ValueError("会话已失效，请重新解锁")
        doc = {"kind": body.kind, "source_run_id": body.source_run_id, "profile_id": body.profile_id, "model": body.model}
        return self._preview(doc, session, body.interval_minutes)

    def preview_update(self, schedule_id, body: ScheduleUpdateBody, session):
        doc = self.storage.schedule(schedule_id)
        if not doc or doc.get("deleted_at"):
            raise ValueError("定时计划不存在")
        if session is not None and not self.vault.is_active(session):
            raise ValueError("会话已失效，请重新解锁")
        updated = copy.deepcopy(doc)
        for key in ("name", "max_results", "interval_minutes", "enabled"):
            value = getattr(body, key)
            if value is not None:
                updated[key] = value
        return self._preview(updated, session, updated["interval_minutes"])

    def create(self, body: ScheduleCreateBody, session=None):
        if session is not None and not self.vault.is_active(session):
            raise ValueError("会话已失效，请重新解锁")
        plans = self.storage.schedules()
        # 创建接口已有维护锁。同一提交的回执随计划持久化，归档后重放也不能重复创建。
        if body.request_id:
            signature = digest(body.model_dump(mode="json", exclude={"request_id"}))
            for prior in plans:
                if prior.get("_request_id") == body.request_id:
                    if prior.get("_request_fingerprint") != signature:
                        raise HTTPException(409, "该提交号已用于另一份计划，请重新打开创建窗口。")
                    return self._public(prior)
        if sum(not plan.get("deleted_at") for plan in plans) >= MAX_SCHEDULES:
            raise ValueError(f"最多保留 {MAX_SCHEDULES} 个定时计划，请先归档不用的计划")
        now = self._now()
        doc = {
            "id": secrets.token_hex(12),
            "name": body.name,
            "kind": body.kind,
            "enabled": body.enabled,
            "interval_minutes": body.interval_minutes,
            "max_results": body.max_results,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "next_run_at": self._next_at(now, body.interval_minutes) if body.enabled else None,
            "last_claimed_at": None,
            "needs_confirmation": False,
            "confirmation_reason": "",
            "last_run_at": None,
            "last_status": None,
            "history": [],
        }
        if body.kind == "run":
            doc["source_run_id"] = body.source_run_id
            if not body.enabled:
                doc["config"], _ = self._source_config(body.source_run_id, session)
        else:
            doc["profile_id"] = body.profile_id
            doc["model"] = body.model
            if not body.enabled:
                self._preview(doc, session, body.interval_minutes)
        if body.enabled:
            validated = self._validated_preview(doc, body.confirmation, body.interval_minutes, session)
            if not body.request_id:
                raise HTTPException(409, "创建启用中的计划必须提供提交号，请重新打开创建窗口。")
            self._confirm(doc, validated)
        if body.request_id:
            doc.update(_request_id=body.request_id, _request_fingerprint=signature)
        doc["_rev"] = 1
        self.storage.save_schedule(doc)
        self._wake.set()
        return self._public(doc)

    def list(self):
        return self._public_many(self.storage.schedules())

    def get(self, schedule_id):
        doc = self.storage.schedule(schedule_id)
        if not doc:
            raise ValueError("定时计划不存在")
        return self._public(doc)

    def results(self, schedule_id):
        return self.get(schedule_id).get("history") or []

    def in_use(self, profile_id):
        for doc in self.storage.schedules():
            if doc.get("deleted_at"):
                continue
            if doc.get("kind") == "probe" and doc.get("profile_id") == profile_id:
                return True
            config = doc.get("config") or {}
            if config.get("profile_id") == profile_id:
                return True
            if (config.get("judge") or {}).get("profile_id") == profile_id:
                return True
        return False

    def executing(self):
        """是否有定时执行仍在进行（不含手动探活）。"""
        execution = self._execution
        if not execution:
            return False
        task = execution.get("task")
        return bool(task is not None and not task.done())

    def busy(self):
        """是否有定时任务或手动探活仍在进行；到期计划遇到忙碌只跳过本次。"""
        return self._manual_probes > 0 or self.executing()

    def begin_manual_probe(self):
        """登记一次手动连接探活，结束（成功、失败或取消）后必须调用 end_manual_probe。"""
        self._manual_probes += 1

    def end_manual_probe(self):
        self._manual_probes = max(0, self._manual_probes - 1)
        self._wake.set()

    async def _cancel_schedule_execution(self, schedule_id):
        execution = self._execution
        if not execution or execution.get("schedule_id") != schedule_id:
            return
        task = execution.get("task")
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass

    async def update(self, schedule_id, body: ScheduleUpdateBody, session=None):
        stored = self.storage.schedule(schedule_id)
        if not stored or stored.get("deleted_at"):
            raise ValueError("定时计划不存在")
        changes = body.model_dump(exclude_unset=True, exclude_none=True)
        changes.pop("confirmation", None)
        if not changes:
            raise ValueError("没有可更新的计划设置")
        now = self._now()
        effective = copy.deepcopy(stored)
        for key in ("name", "max_results", "interval_minutes", "enabled"):
            if key in changes:
                effective[key] = changes[key]
        interval_changed = "interval_minutes" in changes and effective["interval_minutes"] != stored.get("interval_minutes")
        needs_confirmation = bool(effective.get("enabled")) and (not stored.get("enabled") or interval_changed)
        validated = self._validated_preview(effective, body.confirmation, effective["interval_minutes"], session) if needs_confirmation else None

        cancel = False

        def change(doc):
            nonlocal cancel
            if doc.get("deleted_at") or doc.get("_rev") != stored.get("_rev"):
                raise ValueError("定时计划更新冲突，请稍后重试")
            old_enabled = bool(doc.get("enabled"))
            old_interval = doc.get("interval_minutes")
            for key in ("name", "max_results", "interval_minutes", "enabled"):
                if key in changes:
                    doc[key] = changes[key]
            if validated:
                self._confirm(doc, validated)
            enabled = bool(doc.get("enabled"))
            if not enabled:
                doc["next_run_at"] = None
            elif not old_enabled or ("interval_minutes" in changes and doc.get("interval_minutes") != old_interval) or not doc.get("next_run_at"):
                doc["next_run_at"] = self._next_at(now, doc["interval_minutes"])
            # 仅暂停、修改间隔或本次实际减小历史保留数会影响正在执行的计划；
            # 单纯改名称或增大历史上限不打断运行。
            cancel = (old_enabled and not enabled) or ("interval_minutes" in changes and doc.get("interval_minutes") != old_interval) or len(doc.get("history") or []) > doc["max_results"]
            history = list(doc.get("history") or [])
            doc["history"] = history[: doc["max_results"]]
            doc["updated_at"] = now.isoformat()

        updated = self._mutate(schedule_id, change)
        if not updated:
            if self.storage.schedule(schedule_id):
                raise ValueError("定时计划更新冲突，请稍后重试")
            raise ValueError("定时计划不存在")
        if cancel:
            await self._cancel_schedule_execution(schedule_id)
        self._wake.set()
        current = self.storage.schedule(schedule_id) or updated
        return self._public(current)

    async def delete(self, schedule_id):
        doc = self.storage.schedule(schedule_id)
        if not doc or doc.get("deleted_at"):
            raise ValueError("定时计划不存在")
        await self._cancel_schedule_execution(schedule_id)
        now = self._now().isoformat()

        def archive(current):
            current["enabled"] = False
            current["next_run_at"] = None
            current["deleted_at"] = now
            current["updated_at"] = now

        archived = self._mutate(schedule_id, archive)
        if not archived:
            raise ValueError("定时计划更新冲突，请稍后重试")
        self._wake.set()

    async def cancel_owner(self, owner):
        execution = self._execution
        if not execution or execution.get("owner") != owner:
            return
        task = execution.get("task")
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass

    async def _wait_run(self, run_id, session):
        """等待运行记录结束；不依赖 asyncio.Task 引用，避免瞬时完成后被回调清理。"""
        try:
            while True:
                if not self.vault.is_active(session):
                    await self.runner.cancel(run_id)
                    return "cancelled"
                run = self.storage.run_state(run_id)
                if run is None:
                    raise RuntimeError("测试记录不存在")
                if run.get("status") not in {"queued", "running"}:
                    return run.get("status")
                task = self.runner.tasks.get(run_id)
                if task is None or task.done():
                    raise RuntimeError("运行任务已结束但未写入终态，已停止等待")
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            try:
                await self.runner.cancel(run_id)
            except Exception:
                pass
            raise

    async def _wait_probe(self, gateway, key, model, protocol, session):
        async def send():
            async with (getattr(self.runner, "request_gate", None) or _NO_LOCK):
                if not self.vault.is_active(session):
                    return "cancelled"
                return await gateway.generate(
                    key=key, model=model, protocol=protocol,
                    messages=[{"role": "user", "content": "hi"}], max_tokens=PROBE_OUTPUT_LIMIT, timeout=60,
                )

        task = asyncio.create_task(send())
        started = time.monotonic()
        try:
            while not task.done():
                if not self.vault.is_active(session):
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    return "cancelled"
                if time.monotonic() - started > 65:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    raise TimeoutError("探活请求超时")
                await asyncio.wait({task}, timeout=0.25)
            return task.result()
        except asyncio.CancelledError:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise

    async def _execute_claimed(self, plan, session):
        schedule_id = plan["id"]
        kind = plan["kind"]
        run_id = None
        key = None
        try:
            current = self.storage.schedule(schedule_id)
            if (not current or not current.get("enabled") or current.get("deleted_at") or current.get("needs_confirmation")
                    or current.get("kind") != kind
                    or current.get("last_claimed_at") != plan.get("last_claimed_at")):
                return
            plan = current
            if not self.vault.is_active(session):
                self._finish(schedule_id, self._entry(self._now(), "skipped_locked", reason="密钥库已锁定或会话已过期，本次跳过，不补跑"))
                return
            # 最终复核和启动必须共用快照，但不能把锁带入网络等待。
            with getattr(self.runner, "pin_snapshot", nullcontext)():
                if not self._check_budget(plan):
                    return
                if kind == "run":
                    config = RunConfig.model_validate(copy.deepcopy(plan["config"]))
                    config.watermark_code = None
                    run_id = self.runner.create(config, session, source_run_id=plan.get("source_run_id"), schedule_id=schedule_id)
            if kind == "run":
                await self._wait_run(run_id, session)
                run = self.storage.run_summary(run_id)
                if run is None:
                    raise RuntimeError("测试记录不存在")
                results = run.get("results") or []
                result_counts = {}
                for item in results:
                    status = history_outcome(item)
                    result_counts[status] = result_counts.get(status, 0) + 1
                if run.get("status") == "completed":
                    status = "completed"
                    reason = "整份测试已完成，请在报告中查看逐题结果"
                    error = None
                elif run.get("status") == "cancelled":
                    status = "cancelled"
                    reason = "本次整份重测已取消"
                    error = None
                else:
                    status = "failed"
                    reason = "整份测试未正常完成，请查看报告或错误信息"
                    error = run.get("error") or f"记录状态：{run.get('status')}"
                total_ms = sum((r.get("metrics") or {}).get("total_ms") or 0 for r in results)
                self._finish(schedule_id, self._entry(self._now(), status, reason=reason, error=error, total_ms=total_ms, run_id=run_id, result_counts=result_counts))
            else:
                profile = self.storage.profile(plan.get("profile_id") or "")
                if not profile:
                    raise ValueError("密钥配置不存在或已删除")
                key = self.vault.decrypt_profile(session, profile["id"])
                gateway = self.gateway or self.runner.gateway or Gateway(profile["base_url"])
                response = await self._wait_probe(gateway, key, plan["model"], profile["protocol"], session)
                if response == "cancelled":
                    self._finish(schedule_id, self._entry(self._now(), "cancelled", reason="本次探活已取消"))
                    return
                metrics = response.get("metrics") or {} if isinstance(response, dict) else {}
                self._finish(schedule_id, self._entry(self._now(), "passed", reason="连接正常，模型已返回响应", total_ms=metrics.get("total_ms")))
        except asyncio.CancelledError:
            if run_id:
                try:
                    await self.runner.cancel(run_id)
                except Exception:
                    pass
            try:
                self._finish(schedule_id, self._entry(self._now(), "cancelled", reason="计划被暂停、编辑、归档、锁定或服务关闭，本次运行已取消", run_id=run_id))
            except Exception:
                pass
            raise
        except GatewayError as error:
            self._finish(schedule_id, self._entry(self._now(), "failed", reason="模型探活失败", error=redact(str(error), [key])[:1500]))
        except Exception as error:
            log_internal_error("定时计划执行异常", error, schedule_id=schedule_id, kind=kind)
            self._finish(schedule_id, self._entry(self._now(), "failed", reason="定时执行未完成", error="内部处理失败；详情见本地诊断日志"))

    def _claim(self, plan, now, next_at):
        def change(doc):
            if doc.get("_rev") != plan.get("_rev") or not doc.get("enabled") or doc.get("deleted_at"):
                return False
            doc["next_run_at"] = next_at.isoformat()
            doc["last_claimed_at"] = now.isoformat()
            doc["updated_at"] = now.isoformat()
        return self._mutate(plan["id"], change)

    def _dispatch(self, claimed, session):
        task = asyncio.create_task(self._execute_claimed(claimed, session))
        self._execution = {"task": task, "schedule_id": claimed["id"], "owner": session.token_hash}

        def finished(done):
            if self._execution and self._execution.get("task") is done:
                self._execution = None
            self._wake.set()

        task.add_done_callback(finished)

    async def tick(self):
        guard = self.maintenance if self.maintenance is not None else _NO_LOCK
        async with self._tick_lock, guard:
            now = self._now()
            due = [doc for doc in self.storage.schedules()
                   if not doc.get("deleted_at") and doc.get("enabled") and doc.get("next_run_at")
                   and self._parse(doc["next_run_at"]) <= now]
            # 跳过也会刷新 last_run_at，不能用它判断谁最久没有拿到执行机会。
            never = datetime.min.replace(tzinfo=timezone.utc)
            due.sort(key=lambda doc: (self._parse(doc["last_claimed_at"]) if doc.get("last_claimed_at") else never,
                                      self._parse(doc["next_run_at"])))
            started = False
            for doc in due:
                doc = self._prepare_existing(doc)
                if not doc:
                    continue
                next_at = now + timedelta(minutes=doc["interval_minutes"])
                due_at = self._parse(doc["next_run_at"])
                if self._started_at is not None and due_at < self._started_at:
                    self._record_and_reschedule(doc["id"], "skipped_offline", "服务离线期间错过计划，本次跳过，不补跑", now, next_at)
                    continue
                session = self.vault.active_session()
                if session is None:
                    self._record_and_reschedule(doc["id"], "skipped_locked", "密钥库已锁定或会话已过期，本次跳过，不补跑", now, next_at)
                    continue
                if started or self.busy() or any(not task.done() for task in self.runner.tasks.values()):
                    self._record_and_reschedule(doc["id"], "skipped_busy", "已有测试或定时任务正在进行，本次跳过，不补跑", now, next_at)
                    continue
                # 不把机会浪费在过期计划上。异步执行入口还会在收费调用前复核一次。
                if not self._check_budget(doc):
                    continue
                claimed = self._claim(doc, now, next_at)
                if claimed:
                    self._dispatch(claimed, session)
                    started = True

    def _wait_seconds(self):
        now = self._now()
        values = []
        for doc in self.storage.schedules():
            if not doc.get("deleted_at") and doc.get("enabled") and doc.get("next_run_at"):
                try:
                    delta = (self._parse(doc["next_run_at"]) - now).total_seconds()
                    values.append(max(0.0, delta))
                except (TypeError, ValueError):
                    pass
        if not values:
            return 30.0
        return max(0.05, min(30.0, min(values)))

    async def _run_loop(self):
        try:
            while not self._closing:
                self._wake.clear()
                try:
                    await self.tick()
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    log_internal_error("定时调度循环单次处理异常", error)
                if self._closing:
                    break
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=self._wait_seconds())
                except asyncio.TimeoutError:
                    pass
        except asyncio.CancelledError:
            return
        except Exception as error:
            log_internal_error("定时调度循环退出异常", error)
            return

    def start(self):
        if self._loop_task and not self._loop_task.done():
            return
        for doc in self.storage.schedules():
            if doc.get("enabled") and not doc.get("deleted_at"):
                self._prepare_existing(doc)
        self._closing = False
        self._started_at = self._now()
        self._wake.set()
        self._loop_task = asyncio.create_task(self._run_loop())

    async def shutdown(self):
        self._closing = True
        loop = self._loop_task
        self._loop_task = None
        if loop and not loop.done():
            loop.cancel()
        if loop:
            try:
                await loop
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        execution = self._execution
        if execution:
            task = execution.get("task")
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    pass
        self._execution = None


class _NoLock:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


_NO_LOCK = _NoLock()

"""本地测试方案只保存可再次编辑的白名单配置，不包含凭据、回答或运行确认。"""
import secrets
import unicodedata

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .runner import RunConfig
from .storage import utcnow


class PresetName(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=40)

    @field_validator("name")
    @classmethod
    def clean(cls, value):
        value = value.strip()
        if not value or any(unicodedata.category(c) in {"Cc", "Cf"} for c in value):
            raise ValueError("方案名称不能为空或包含控制字符")
        return value


class PresetBody(PresetName):
    config: RunConfig


def register_presets(app, storage, session):
    # 所有写入均在单进程的同步段中完成，中间不 await。
    key = "run_presets_v1"

    def items():
        return storage.meta(key) or []

    def unique(rows, name, excluding=None):
        if any(r["id"] != excluding and r["name"].casefold() == name.casefold() for r in rows):
            raise HTTPException(409, "该方案名称已存在，请换一个名称。")

    def lookup(rows, preset_id):
        for row in rows:
            if row["id"] == preset_id:
                return row
        raise HTTPException(404, "测试方案不存在或已删除")

    @app.get("/api/presets")
    async def list_presets(current=Depends(session)):
        return items()

    @app.post("/api/presets", status_code=201)
    async def save_preset(body: PresetBody, current=Depends(session)):
        rows = items()
        if len(rows) >= 20:
            raise HTTPException(400, "最多保存 20 个测试方案，请先删除不再使用的方案。")
        unique(rows, body.name)
        config = body.config.model_dump(mode="json", exclude_none=True, include={
            "profile_id", "models", "case_ids", "repeats", "concurrency", "context_size",
            "max_output_tokens", "case_output_limits", "judge", "reasoning_effort",
        })
        for profile_id in [config["profile_id"], (config.get("judge") or {}).get("profile_id")]:
            if profile_id and not storage.profile(profile_id):
                raise HTTPException(409, "连接已失效，重新选择后再保存方案。")
        row = {"id": secrets.token_hex(12), "name": body.name, "config": config, "updated_at": utcnow()}
        storage.set_meta(key, [row, *rows])
        return row

    @app.patch("/api/presets/{preset_id}")
    async def rename(preset_id: str, body: PresetName, current=Depends(session)):
        rows = items()
        row = lookup(rows, preset_id)
        unique(rows, body.name, preset_id)
        row.update(name=body.name, updated_at=utcnow())
        storage.set_meta(key, rows)
        return row

    @app.delete("/api/presets/{preset_id}", status_code=204)
    async def remove(preset_id: str, current=Depends(session)):
        rows = items()
        rows.remove(lookup(rows, preset_id))
        storage.set_meta(key, rows)
        return Response(status_code=204)

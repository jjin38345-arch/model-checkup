from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .fingerprint_updates import update_network_options


class AppPreferences(BaseModel):
    font_size: Literal[14, 16, 18, 20] = 16
    update_proxy_mode: Literal["system", "direct", "custom"] = "system"
    update_proxy_url: str = Field(default="", max_length=512)
    fingerprint_engine: Literal["dubias", "modeltrace", "both"] = "dubias"
    tokenizer_probe: bool = False

    @model_validator(mode="after")
    def validate_proxy(self):
        url = self.update_proxy_url.strip()
        if self.update_proxy_mode == "custom" and not url:
            raise ValueError("自定义代理模式需要填写 HTTP(S) 代理地址")
        self.update_proxy_url = update_network_options({"mode": "custom", "url": url})["url"] if url else ""
        return self


class PreferencesPatch(BaseModel):
    font_size: Literal[14, 16, 18, 20] | None = None
    update_proxy_mode: Literal["system", "direct", "custom"] | None = None
    update_proxy_url: str | None = Field(default=None, max_length=512)
    fingerprint_engine: Literal["dubias", "modeltrace", "both"] | None = None
    tokenizer_probe: bool | None = None


class Preferences:
    def __init__(self, storage):
        self.storage = storage

    def _stored(self) -> dict:
        stored = dict(self.storage.meta("app_preferences") or {})
        # 0.3.1 起默认字号为 16。旧版保存其他设置时会顺带写入当时的默认 14，
        # 只有用户亲自改过字号（font_size_chosen）才保留存下的值。
        if not stored.get("font_size_chosen"):
            stored.pop("font_size", None)
        return stored

    def get(self):
        return AppPreferences.model_validate(self._stored()).model_dump()

    def save(self, changes):
        chosen = "font_size" in changes or bool(self._stored().get("font_size_chosen"))
        merged = AppPreferences.model_validate(self.get() | changes).model_dump()
        self.storage.set_meta("app_preferences", {**merged, "font_size_chosen": chosen})
        return merged

    def network(self):
        settings = self.get()
        return {"mode": settings["update_proxy_mode"], "url": settings["update_proxy_url"]}

    def fingerprint_mode(self):
        settings = self.get()
        return {"engine": settings["fingerprint_engine"], "tokenizer_probe": settings["tokenizer_probe"]}

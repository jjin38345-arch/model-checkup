from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .fingerprint_updates import update_network_options


class AppPreferences(BaseModel):
    font_size: Literal[14, 16, 18, 20] = 14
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

    def get(self):
        return AppPreferences.model_validate(self.storage.meta("app_preferences") or {}).model_dump()

    def save(self, changes):
        merged = AppPreferences.model_validate(self.get() | changes).model_dump()
        self.storage.set_meta("app_preferences", merged)
        return merged

    def network(self):
        settings = self.get()
        return {"mode": settings["update_proxy_mode"], "url": settings["update_proxy_url"]}

    def fingerprint_mode(self):
        settings = self.get()
        return {"engine": settings["fingerprint_engine"], "tokenizer_probe": settings["tokenizer_probe"]}

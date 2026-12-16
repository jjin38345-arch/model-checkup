"""Persistent per-profile model list cache, stored in the existing meta table."""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from .storage import utcnow

META_KEY = "profile_models"


class ModelCache:
    """Caches the last successful `/v1/models` result for each profile.

    Only model id strings and the fetch time are stored; never API keys.
    """

    def __init__(self, storage):
        self.storage = storage
        self._inflight: dict[str, asyncio.Task] = {}

    def _data(self) -> dict:
        data = self.storage.meta(META_KEY)
        return data if isinstance(data, dict) else {}

    def get(self, profile_id: str) -> dict | None:
        entry = self._data().get(profile_id)
        if not isinstance(entry, dict):
            return None
        models = entry.get("models")
        fetched_at = entry.get("fetched_at")
        if not isinstance(models, list) or not all(isinstance(item, str) for item in models):
            return None
        if not isinstance(fetched_at, str) or not fetched_at:
            return None
        return {"models": list(models), "fetched_at": fetched_at}

    def prune(self, known: set[str] | None = None) -> None:
        data = self._data()
        if known is None:
            known = {profile["id"] for profile in self.storage.profiles()}
        kept = {key: value for key, value in data.items() if key in known}
        if kept != data:
            self.storage.set_meta(META_KEY, kept)

    def save(self, profile_id: str, models: list[str], fetched_at: str | None = None) -> dict:
        self.prune()
        data = self._data()
        entry = {"models": list(models), "fetched_at": fetched_at or utcnow()}
        data[profile_id] = entry
        self.storage.set_meta(META_KEY, data)
        return {"models": list(entry["models"]), "fetched_at": entry["fetched_at"]}

    def drop(self, profile_id: str) -> None:
        data = self._data()
        if profile_id in data:
            del data[profile_id]
            self.storage.set_meta(META_KEY, data)

    async def fetch(self, profile_id: str, call: Callable[[], Awaitable[list[dict]]]):
        """Run one upstream fetch per profile; concurrent callers share the same task."""
        task = self._inflight.get(profile_id)
        if task is None:
            task = asyncio.ensure_future(call())
            self._inflight[profile_id] = task
            task.add_done_callback(lambda done: self._finish(profile_id, done))
        return await asyncio.shield(task)

    def _finish(self, profile_id: str, task: asyncio.Task) -> None:
        if self._inflight.get(profile_id) is task:
            del self._inflight[profile_id]
        if not task.cancelled():
            task.exception()  # mark retrieved even if every caller went away

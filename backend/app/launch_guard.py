"""在维护锁内将用户确认的预算与实际启动绑定。只缓存本次进程内的提交回执。"""
from collections import OrderedDict
from hashlib import sha256
import json
import re
import secrets

from fastapi import HTTPException


class LaunchGuard:
    def __init__(self, pin_snapshot):
        self.pin_snapshot = pin_snapshot
        self.receipts = OrderedDict()

    def submit(self, request, session, *, revision, payload, estimate, start):
        submit_id = request.headers.get("x-request-id", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", submit_id) or not re.fullmatch(r"[0-9a-f]{64}", revision or ""):
            raise HTTPException(409, "需要先预览并确认当前请求量；请刷新页面后重新预览。")
        # 一次确认对应一个客户端提交号；两个独立预览相同的配置可以各自运行。
        key = (session.token_hash, submit_id)
        material = [request.url.path, revision, payload]
        signature = sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).digest()
        if key in self.receipts:
            digest, receipt = self.receipts[key]
            if not secrets.compare_digest(signature, digest):
                raise HTTPException(409, "本次提交号已用于另一项操作，请重新预览。")
            return receipt

        with self.pin_snapshot():
            try:
                actual = estimate()["revision"]
            except ValueError as exc:
                raise HTTPException(409, f"预览条件已变化，请重新预览：{str(exc)[:300]}") from None
            if not secrets.compare_digest(revision, actual):
                raise HTTPException(409, "预估已过期：连接、题目、指纹设置或费用上限已变化，请重新预览。")
            receipt = start()
        self.receipts[key] = (signature, receipt)
        if len(self.receipts) > 1024:
            self.receipts.popitem(last=False)
        return receipt

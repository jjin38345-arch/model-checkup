"""Each challenge uses an independent conversation and an immutable run snapshot."""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path

from vendor.modeltrace import fingerprint as upstream
from vendor.modeltrace.validation import CACHE_LOCK, SCORE_NOTE, array, integer, obj, require, text

from .fingerprint_updates import FingerprintStore

MAX_OUTPUT_CHARS = 32768
MAX_OUTPUT_NUMBERS = 2048
MAX_TOKENS = 2048


class FingerprintEngine:
    def __init__(self, data_dir: Path):
        self.store = FingerprintStore(data_dir)

    def snapshot(self) -> dict:
        snapshot = self.store.snapshot()
        # Preserve the original randomized prompt wording and 308..342 lengths.
        # Generate exactly once per run; repeated challenges(snapshot) is stable.
        snapshot["challenges"] = [
            {"name": item["id"], "prompt": item["prompt"], "max_tokens": MAX_TOKENS,
             "expected_count": item["expected_count"]}
            for item in upstream.generate_challenges(3)
        ]
        return snapshot

    @staticmethod
    def _challenge_list(snapshot: dict) -> list[dict]:
        require(type(snapshot) is dict, "Invalid fingerprint snapshot")
        challenges = array(snapshot.get("challenges"), 3)
        for challenge in challenges:
            obj(challenge, "name prompt max_tokens expected_count")
            text(challenge["name"], 100)
            text(challenge["prompt"], 2048)
            require(challenge["max_tokens"] == MAX_TOKENS, "Invalid challenge token budget")
            integer(challenge["expected_count"], 308, 342)
        require(len({c["name"] for c in challenges}) == 3
                and len({c["expected_count"] for c in challenges}) == 3, "Challenges must be independent")
        return challenges

    def challenges(self, snapshot: dict) -> list[dict]:
        self.store.bank_for_snapshot(snapshot)
        return copy.deepcopy(self._challenge_list(snapshot))

    def classify(self, outputs: list[str], snapshot: dict) -> dict:
        bank = self.store.bank_for_snapshot(snapshot)
        challenges = self._challenge_list(snapshot)
        require(type(outputs) is list and len(outputs) <= 3 and all(type(s) is str for s in outputs),
                "outputs 必须是按挑战顺序的至多 3 条字符串；不自动重试或补充调用")
        items, diagnostics = [], []
        for index, challenge in enumerate(challenges):
            output = outputs[index] if index < len(outputs) else ""
            expected = challenge["expected_count"]
            minimum = max(80, math.ceil(expected * 0.55))
            # Bounds are a resource safety boundary, not an alternative parser.
            # Every accepted response is parsed and scored by the upstream code.
            oversized = len(output) > MAX_OUTPUT_CHARS
            if not oversized:
                tokens = re.findall(r"\d+", output)
                oversized = len(tokens) > MAX_OUTPUT_NUMBERS or any(len(token) > 100 for token in tokens)
            numbers = [] if oversized else upstream.parse_numbers(output)
            accepted = not oversized and len(numbers) >= minimum
            diagnostics.append({"index": index, "name": challenge["name"], "parsed_numbers": len(numbers),
                                "minimum_numbers": minimum, "expected_count": expected, "accepted": accepted,
                                "reason": "响应超过安全大小上限" if oversized else
                                ("有效整数不足或拒答/截断" if not accepted else "符合原引擎有效长度要求")})
            items.append({"text": "" if oversized else output, "expected_count": expected})
        used = sum(item["accepted"] for item in diagnostics)
        base = {"version": snapshot["version"], "data_commit": snapshot["data_commit"],
                "code_commit": snapshot["code_commit"], "score_note": SCORE_NOTE,
                "used_outputs": used, "diagnostics": diagnostics,
                "thresholds": {"tau_abs": 0.46, "dom_rival": 1.65, "dom_u": 1.40}}
        if not used:
            return {**base, "verdict": "insufficient", "name": None, "score": None, "candidates": [],
                    "reason": "没有达到原引擎最低长度的有效整数回答；不能进行归因。"}
        # The upstream decoded-bank cache is shared; serialize access/inference
        # to keep concurrent to_thread callers deterministic and memory bounded.
        with CACHE_LOCK:
            result = upstream.analyze_outputs(items, bank, operating_point="default")
        candidates = [
            {"name": item["display_name"], "id": item["model"],
             "score": item["profile_similarity"], "score_kind": "Jensen-Shannon profile similarity [0,1]",
             "engine_weight": item["probability"], "within_library_weight": item["in_library_probability"],
             "raw_score": item["score"]}
            for item in result["results"]
        ]
        matched = result["decision"] == "accept" and result["accepted_model"] is not None
        # Candidate ordering and decision use the original v6 weights, NOT the
        # auxiliary profile similarity exposed as the human-readable score.
        answer = {**base, "verdict": "matched" if matched else "unknown", "candidates": candidates,
                  "name": result["accepted_model_name"] if matched else None,
                  "score": candidates[0]["score"] if matched else None,
                  "reason": "通过原引擎默认绝对权重及双优势阈值；仅表示参考库统计匹配。" if matched
                  else f"原引擎拒绝归因：{result['reject_reason_zh']}",
                  "reject_reason": result["reject_reason"], "unknown_weight": result["unknown_probability"],
                  "rival_dominance_ratio": result["rival_dominance_ratio"],
                  "unknown_dominance_ratio": result["unknown_dominance_ratio"],
                  "thresholds": result["thresholds"],
                  "candidate_order": "原始 v6 engine_weight 降序；score 为辅助分布相似度，不用于替换拒判规则"}
        json.dumps(answer, allow_nan=False)
        return answer

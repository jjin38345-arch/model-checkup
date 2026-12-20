"""Fingerprint engines: Dubias (default), the pinned ModelTrace engine, or both side by side.

Each challenge uses an independent conversation and an immutable run snapshot. The optional tokenizer
probe is reference information only and never changes either ranking.
"""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path

import vendor.dubias as dubias
from vendor.dubias import tokenizer as tokenizer_probe
from vendor.modeltrace import fingerprint as upstream
from vendor.modeltrace.validation import CACHE_LOCK, SCORE_NOTE, array, integer, obj, require, text

from .dubias_store import BUNDLED_DIR, NOTE as DUBIAS_NOTE, DubiasStore
from .fingerprint_updates import FingerprintStore

MAX_OUTPUT_CHARS = 32768
MAX_OUTPUT_NUMBERS = 2048
MAX_TOKENS = 2048
DUBIAS_MAX_TOKENS = 8192
ENGINES = ("dubias", "modeltrace", "both")
ENGINE_NAMES = {"dubias": "Dubias", "modeltrace": "ModelTrace", "both": "Dubias + ModelTrace"}
#: Two baselines plus at most 20 probes; upstream averages about 12-13 requests.
TOKENIZER_MAX_REQUESTS = tokenizer_probe.MAXIMUM_PROBES + 2
_TOKENIZER_BANK: dict = {}


def tokenizer_bank() -> dict:
    if "bank" not in _TOKENIZER_BANK:
        raw = (BUNDLED_DIR / "tokenizer_bank.json").read_bytes()
        _TOKENIZER_BANK["bank"] = tokenizer_probe.validate_bank(json.loads(raw))
    return _TOKENIZER_BANK["bank"]


def _bounded(output: str) -> bool:
    """Resource safety bound shared by both engines; not an alternative parser."""
    if len(output) > MAX_OUTPUT_CHARS:
        return False
    tokens = re.findall(r"\d+", output)
    return len(tokens) <= MAX_OUTPUT_NUMBERS and all(len(token) <= 100 for token in tokens)


class FingerprintEngine:
    def __init__(self, data_dir: Path, mode_provider=None):
        self.store = FingerprintStore(data_dir)
        self.dubias = DubiasStore(data_dir)
        self._mode_provider = mode_provider

    def mode(self) -> dict:
        mode = self._mode_provider() if self._mode_provider is not None else {}
        engine = mode.get("engine", "dubias")
        return {"engine": engine if engine in ENGINES else "dubias", "tokenizer_probe": bool(mode.get("tokenizer_probe"))}

    def base_requests_per_case(self) -> int:
        """Before any retries or adaptive sampling: three fingerprint prompts per engine."""
        mode = self.mode()
        return (6 if mode["engine"] == "both" else 3) + (TOKENIZER_MAX_REQUESTS if mode["tokenizer_probe"] else 0)

    def requests_per_case(self) -> int:
        """Worst-case HTTP attempts, including adaptive fingerprint sampling and tokenizer retries."""
        mode = self.mode()
        return (12 if mode["engine"] == "both" else 6) + (2 * TOKENIZER_MAX_REQUESTS if mode["tokenizer_probe"] else 0)

    # ----- snapshots
    def _modeltrace_snapshot(self) -> dict:
        snapshot = self.store.snapshot()
        # Preserve the original randomized prompt wording and 308..342 lengths.
        # Generate exactly once per run; repeated challenges(snapshot) is stable.
        snapshot["engine"] = "modeltrace"
        snapshot["challenges"] = [
            {"name": item["id"], "prompt": item["prompt"], "max_tokens": MAX_TOKENS,
             "expected_count": item["expected_count"]}
            for item in upstream.generate_challenges(6)
        ]
        return snapshot

    def _dubias_snapshot(self) -> dict:
        snapshot = self.dubias.snapshot()
        generated, seen = [], set()
        # Dubias intentionally caps one generator batch at three. Fill a second
        # batch when it provides new lengths, but keep a valid three-prompt pool
        # when a deterministic generator (or test double) repeats its batch.
        for _ in range(8):
            if len(generated) >= 6:
                break
            previous = len(generated)
            for item in dubias.generate_challenges(3):
                if item["expected_count"] in seen:
                    continue
                seen.add(item["expected_count"])
                generated.append(item)
                if len(generated) == 6:
                    break
            if len(generated) == previous:
                break
        snapshot["challenges"] = [
            {"name": f"dubias-{index + 1}", "prompt": item["prompt"], "max_tokens": DUBIAS_MAX_TOKENS,
             "expected_count": item["expected_count"]}
            for index, item in enumerate(generated)
        ]
        return snapshot

    def snapshot(self) -> dict:
        mode = self.mode()
        if mode["engine"] == "modeltrace":
            snapshot = self._modeltrace_snapshot()
        elif mode["engine"] == "dubias":
            snapshot = self._dubias_snapshot()
        else:
            parts = {"dubias": self._dubias_snapshot(), "modeltrace": self._modeltrace_snapshot()}
            snapshot = {"engine": "both", "id": f"{parts['dubias']['id']}+{parts['modeltrace']['id']}", **parts}
            snapshot["version"] = snapshot["id"]
        snapshot["tokenizer_probe"] = mode["tokenizer_probe"]
        return snapshot

    @staticmethod
    def _engine(snapshot: dict) -> str:
        require(type(snapshot) is dict, "Invalid fingerprint snapshot")
        return snapshot.get("engine", "modeltrace")

    @staticmethod
    def _challenge_list(snapshot: dict) -> list[dict]:
        require(type(snapshot) is dict, "Invalid fingerprint snapshot")
        challenges = array(snapshot.get("challenges"), maximum=6)
        require(3 <= len(challenges) <= 6, "Fingerprint challenge pool must contain 3 to 6 prompts")
        dubias_mode = snapshot.get("engine") == "dubias"
        for challenge in challenges:
            obj(challenge, "name prompt max_tokens expected_count")
            text(challenge["name"], 100)
            text(challenge["prompt"], 4096)
            require(challenge["max_tokens"] == (DUBIAS_MAX_TOKENS if dubias_mode else MAX_TOKENS), "Invalid challenge token budget")
            integer(challenge["expected_count"], *((292, 332) if dubias_mode else (308, 342)))
        require(len({c["name"] for c in challenges}) == len(challenges)
                and len({c["expected_count"] for c in challenges}) == len(challenges), "Challenges must be independent")
        return challenges

    def challenges(self, snapshot: dict) -> list[dict]:
        """Return the complete frozen challenge pool (3 prompts in legacy snapshots)."""
        engine = self._engine(snapshot)
        if engine == "both":
            return self.challenges(snapshot["dubias"]) + self.challenges(snapshot["modeltrace"])
        if engine == "dubias":
            self.dubias.scorer_for_snapshot(snapshot)
        else:
            self.store.bank_for_snapshot(snapshot)
        return copy.deepcopy(self._challenge_list(snapshot))

    def initial_challenges(self, snapshot: dict) -> list[dict]:
        """Return the first three prompts for each engine in this round."""
        engine = self._engine(snapshot)
        if engine == "both":
            return (self.initial_challenges(snapshot["dubias"])
                    + self.initial_challenges(snapshot["modeltrace"]))
        return copy.deepcopy(self._challenge_list(snapshot)[:3])

    def additional_challenges(self, snapshot: dict) -> list[dict]:
        """最多再取三条独立挑战，用于补足无效或缺失的样本。"""
        engine = self._engine(snapshot)
        if engine == "both":
            raise ValueError("请先选择双引擎中的具体指纹引擎")
        if engine == "dubias":
            self.dubias.scorer_for_snapshot(snapshot)
        else:
            self.store.bank_for_snapshot(snapshot)
        return copy.deepcopy(self._challenge_list(snapshot)[3:6])

    def challenge_groups(self, snapshot: dict) -> list[tuple[str, dict]]:
        """返回本次测试各独立指纹引擎及其冻结数据快照。"""
        engine = self._engine(snapshot)
        if engine == "both":
            return [("dubias", snapshot["dubias"]), ("modeltrace", snapshot["modeltrace"])]
        return [(engine, snapshot)]

    # ----- scoring
    def classify(self, outputs: list[str], snapshot: dict) -> dict:
        require(type(outputs) is list and all(type(s) is str for s in outputs), "outputs 必须是按挑战顺序的字符串")
        engine = self._engine(snapshot)
        if engine == "both":
            # 双引擎聚合评分按每个引擎自己的冻结挑战池长度切分（3–6 条不等）。
            # 旧快照是 3+3，新快照是 6+6；不对称池也按池长切分，绝不按总数硬切。
            first_pool = len(self._challenge_list(snapshot["dubias"]))
            second_pool = len(self._challenge_list(snapshot["modeltrace"]))
            require(len(outputs) <= first_pool + second_pool, "双引擎最多接收 6+6 条回答")
            # 按 challenges(snapshot) 的顺序：Dubias 的整池在前，ModelTrace 的整池在后。
            # 按各池自己的长度切分；绝不能再按总长度 <=6 硬切 3+3（不对称池会错配）。
            first = self._classify_dubias(outputs[:first_pool], snapshot["dubias"])
            second = self._classify_modeltrace(outputs[first_pool:first_pool + second_pool], snapshot["modeltrace"])
            answer = {"engine": "both", "version": snapshot["id"], "dubias": first, "modeltrace": second,
                      "verdict": first["verdict"], "used_outputs": first["used_outputs"] + second["used_outputs"],
                      "reason": f"Dubias：{first['reason']}\nModelTrace：{second['reason']}"}
        elif engine == "dubias":
            answer = self._classify_dubias(outputs, snapshot)
        else:
            answer = self._classify_modeltrace(outputs, snapshot)
        json.dumps(answer, allow_nan=False)
        return answer

    def _classify_dubias(self, outputs: list[str], snapshot: dict) -> dict:
        scorer = self.dubias.scorer_for_snapshot(snapshot)
        challenges = self._challenge_list(snapshot)
        require(len(outputs) <= len(challenges), "outputs 必须与已尝试的挑战顺序对应")
        items, diagnostics = [], []
        for index, (challenge, output) in enumerate(zip(challenges, outputs)):
            expected = challenge["expected_count"]
            minimum = max(80, math.ceil(expected * 0.55))
            safe = _bounded(output)
            numbers = dubias.parse_numbers(output) if safe else []
            accepted = safe and len(numbers) >= minimum
            diagnostics.append({"index": index, "name": challenge["name"], "parsed_numbers": len(numbers),
                                "minimum_numbers": minimum, "expected_count": expected, "accepted": accepted,
                                "reason": "响应超过安全大小上限" if not safe else
                                ("有效整数不足或拒答/截断" if not accepted else "符合有效长度要求")})
            if accepted and len(items) < 3:
                items.append({"text": output, "expected_count": expected})
        if not items:
            items.append({"text": "", "expected_count": challenges[0]["expected_count"]})
        analysis = scorer.analyze(items, False)
        used = analysis["used_outputs"]
        models = len(scorer.models)
        candidates = [{"id": item["model"], "name": item["display_name"], "family": item["family_name"],
                       "score": item["score"], "probability": item["probability"]} for item in analysis["results"][:10]]
        decision = analysis["decision"]
        verdict = {"scored": "ranked", "partial": "partial", "not_model": "not_model"}.get(decision, "insufficient")
        name, probability = analysis["prediction_name"] or None, analysis["probability"]
        if verdict not in {"ranked", "partial"}:
            name = None  # 上游占位串（"Not a model reply"/"Not scored"）不是型号
        family = analysis["family_prediction_name"] or None
        if verdict == "ranked":
            reason = (f"参考库内最像 {name}（{family or '家族未记录'}），库内置信度 {probability:.1%}；"
                      f"置信度只在参考库 {models} 个模型之间分配，不是身份证明。" if probability is not None else
                      f"参考库内最像 {name}；校准数据与检测器不匹配，只给排名、不给置信度。")
        elif verdict == "partial":
            reason = f"只有 {used}/3 条有效回答，给出部分排名（最像 {name}），不给置信度。"
        elif verdict == "not_model":
            reason = "相邻数字的变化方式不像语言模型的回答（程序生成、排序或打乱的数字常见这种情况），不给出排名。"
        else:
            reason = f"有效回答 {used}/3 条，不足以排名。"
        return {"engine": "dubias", "version": snapshot["id"], "built_at": snapshot.get("built_at"),
                "verdict": verdict, "decision": decision, "name": name, "id": analysis["prediction"] or None,
                "family": family, "probability": probability, "ranking_score": analysis["ranking_score"],
                "candidates": candidates, "reference_models": models, "used_outputs": used,
                "diagnostics": diagnostics, "sequence": analysis["sequence"], "method": analysis["method"],
                "reason": reason, "score_note": DUBIAS_NOTE}

    def _classify_modeltrace(self, outputs: list[str], snapshot: dict) -> dict:
        bank = self.store.bank_for_snapshot(snapshot)
        challenges = self._challenge_list(snapshot)
        require(len(outputs) <= len(challenges), "outputs 必须与已尝试的挑战顺序对应")
        items, diagnostics = [], []
        for index, (challenge, output) in enumerate(zip(challenges, outputs)):
            expected = challenge["expected_count"]
            minimum = max(80, math.ceil(expected * 0.55))
            # Bounds are a resource safety boundary, not an alternative parser.
            # Every accepted response is parsed and scored by the upstream code.
            oversized = not _bounded(output)
            numbers = [] if oversized else upstream.parse_numbers(output)
            accepted = not oversized and len(numbers) >= minimum
            diagnostics.append({"index": index, "name": challenge["name"], "parsed_numbers": len(numbers),
                                "minimum_numbers": minimum, "expected_count": expected, "accepted": accepted,
                                "reason": "响应超过安全大小上限" if oversized else
                                ("有效整数不足或拒答/截断" if not accepted else "符合原引擎有效长度要求")})
            if accepted and len(items) < 3:
                items.append({"text": output, "expected_count": expected})
        used = len(items)
        base = {"engine": "modeltrace", "version": snapshot["version"], "data_commit": snapshot["data_commit"],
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
        return {**base, "verdict": "matched" if matched else "unknown", "candidates": candidates,
                "name": result["accepted_model_name"] if matched else None,
                "score": candidates[0]["score"] if matched else None,
                "reason": "通过原引擎默认绝对权重及双优势阈值；仅表示参考库统计匹配。" if matched
                else f"原引擎拒绝归因：{result['reject_reason_zh']}",
                "reject_reason": result["reject_reason"], "unknown_weight": result["unknown_probability"],
                "rival_dominance_ratio": result["rival_dominance_ratio"],
                "unknown_dominance_ratio": result["unknown_dominance_ratio"],
                "thresholds": result["thresholds"],
                "candidate_order": "原始 v6 engine_weight 降序；score 为辅助分布相似度，不用于替换拒判规则"}

    # ----- tokenizer probe
    async def probe_tokenizer(self, ask, model: str) -> dict:
        """``ask(prompt, label) -> input tokens``. Never raises for upstream failures; records them."""
        bank = tokenizer_bank()
        run = await tokenizer_probe.probe(bank, ask, model=model)
        classes = {item["id"]: item for item in bank["classes"]}

        def describe(score: dict) -> dict:
            item = classes[score["id"]]
            return {"id": score["id"], "series": item.get("series_zh") or item["series"], "lab": item["lab_name"],
                    "exact": score["exact"], "related": score["related"], "matched": score["matched"],
                    "compared": score["compared"], "note": item.get("note")}

        current, decided = run["posterior"], run["verdict"]
        report = {"bank": {"generated_at": bank["generated_at"], "classes": len(bank["classes"]), "probes": len(bank["probes"])},
                  "requests": len(run["steps"]), "answered": current["answered"] if current else 0,
                  "baseline_drift": run["baseline_drift"], "error": run["error"],
                  "steps": [{"probe": step["probe"], "state": step["state"], "tokens": step.get("tokens")} for step in run["steps"]],
                  "verdict": None, "top": None, "confidence": None, "claim": None, "unknown": None, "classes": []}
        if current:
            report.update(unknown=current["unknown"], classes=[describe(score) for score in current["classes"][:5]])
        if decided:
            claim = decided["claim"]
            if claim:
                claim = {**claim, "expected_series": [classes[c].get("series_zh") or classes[c]["series"] for c in claim["expected"]]}
            report.update(verdict=decided["kind"], top=describe(decided["top"]), confidence=decided["confidence"], claim=claim)
        json.dumps(report, allow_nan=False)
        return report


def fingerprint_summary(results: list) -> list[dict]:
    """Merge repeated rounds of the same model and fingerprint item: votes, consistency, mean confidence."""
    from collections import Counter
    groups: dict[tuple, list] = {}
    for result in results:
        fp = result.get("fingerprint") if type(result) is dict else None
        if result.get("module") != "fingerprint" or type(fp) is not dict or result.get("status") != "observed":
            continue
        parts = [("dubias", fp.get("dubias")), ("modeltrace", fp.get("modeltrace"))] if fp.get("engine") == "both" \
            else [(fp.get("engine", "modeltrace"), fp)]
        for engine, part in parts:
            if type(part) is dict:
                groups.setdefault((result.get("model"), result.get("case_id"), engine), []).append(part)
    summary = []
    for (model, case_id, engine), parts in groups.items():
        if len(parts) < 2:
            continue
        accepted = ("ranked", "partial") if engine == "dubias" else ("matched",)
        decided = [part for part in parts if part.get("verdict") in accepted and type(part.get("name")) is str]
        votes = Counter(part["name"] for part in decided)
        top, agree = votes.most_common(1)[0] if votes else (None, 0)
        families = Counter(part["family"] for part in decided if type(part.get("family")) is str)
        family, family_agree = families.most_common(1)[0] if families else (None, 0)
        probabilities = [part["probability"] for part in decided if part["name"] == top
                         and type(part.get("probability")) in (int, float) and math.isfinite(part["probability"])]
        summary.append({"model": model, "case_id": case_id, "engine": engine, "rounds": len(parts),
                        "decided": len(decided), "top": top, "agree": agree, "consistency": agree / len(parts),
                        "family": family, "family_agree": family_agree,
                        "mean_probability": sum(probabilities) / len(probabilities) if probabilities else None,
                        "votes": [{"name": name, "count": count} for name, count in votes.most_common(5)]})
    return summary

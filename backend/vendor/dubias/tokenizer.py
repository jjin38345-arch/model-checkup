"""Tokenizer probe: Bayesian open-set identification from input-token counts.

Python port of Ikaleio/dubias shared/tokenizer-bank.ts, shared/tokenizer-posterior.ts and the
orchestration in shared/tokenizer-probe.ts (commit dbd87fdc57e20a7f4409e54f24009154968ee680, MIT).
Constants, formulas, tie-breaking and stopping rules follow the TypeScript source; only the I/O
(the request callback) is local. The result is reference information only and never changes the
fingerprint ranking.
"""
from __future__ import annotations

import asyncio
import math
import re
from typing import Awaitable, Callable

import numpy as np

SCHEMA = "tokenizer-bank-v1"
PRIOR = {"known": 0.8, "relative": 0.1, "alien": 0.1}
KNOWN_RATES = ((0.02, 0.4), (0.06, 0.4), (0.15, 0.2))
RELATIVE_RATES = ((0.2, 0.3), (0.4, 0.4), (0.7, 0.3))
NARROW, WIDE, FLOOR = 0.02, 0.85, 1e-6
OFFSET_WINDOW = 3
ALIEN_SPREAD = 0.15
MINIMUM_PROBES, MAXIMUM_PROBES = 4, 20
STOP_AT = 0.99
MINIMUM_GAIN = 1e-4
PLANNED = 24
BASELINE_RATE = KNOWN_RATES[0][0]
PLAN_RATE = {"known": 0.06, "relative": 0.4}
PLAN_WINDOW = 24
#: Messages requires an output limit; the other protocols omit it like upstream does.
PROBE_OUTPUT_TOKENS = 16


class TokenizerBankError(ValueError):
    pass


def validate_bank(bank) -> dict:
    """Port of assertTokenizerBank, plus Python regex compilation of every pattern."""
    if type(bank) is not dict or bank.get("schema") != SCHEMA:
        raise TokenizerBankError("分词器库格式不是 tokenizer-bank-v1")
    probes, classes = bank.get("probes"), bank.get("classes")
    if type(probes) is not list or not probes or type(classes) is not list or len(classes) < 2:
        raise TokenizerBankError("分词器库缺少测试文本或分词器类别")
    wrapper = bank.get("wrapper")
    if type(wrapper) is not dict or type(wrapper.get("prefix")) is not str or type(wrapper.get("suffix")) is not str:
        raise TokenizerBankError("分词器库缺少请求包装文本")
    seen_probes = set()
    for probe in probes:
        if type(probe) is not dict or type(probe.get("id")) is not str or type(probe.get("text")) is not str or probe["id"] in seen_probes:
            raise TokenizerBankError("分词器库测试文本无效")
        seen_probes.add(probe["id"])
    ids = set()
    for item in classes:
        if type(item) is not dict or type(item.get("id")) is not str or item["id"] in ids:
            raise TokenizerBankError("分词器类别重复或无效")
        ids.add(item["id"])
        counts = item.get("counts")
        if type(counts) is not list or len(counts) != len(probes) or not all(type(v) is int for v in counts):
            raise TokenizerBankError("分词器类别的计数数量与测试文本不一致")
        for key, values in (item.get("alternatives") or {}).items():
            if not key.isdigit() or int(key) >= len(probes) or type(values) is not list or not values or not all(type(v) is int for v in values):
                raise TokenizerBankError("分词器类别的备选计数无效")
        if type(item.get("aliases")) is not list:
            raise TokenizerBankError("分词器类别缺少别名列表")
    models = bank.get("api_models")
    if type(models) is not list:
        raise TokenizerBankError("分词器库缺少厂商型号映射")
    for model in models:
        if type(model) is not dict or (model.get("class") is not None and model.get("class") not in ids):
            raise TokenizerBankError("厂商型号映射指向不存在的类别")
    for pattern in [m.get("pattern") for m in models] + [a for item in classes for a in item["aliases"]]:
        if type(pattern) is not str or len(pattern) > 512:
            raise TokenizerBankError("分词器库包含无效的匹配规则")
        try:
            re.compile(pattern, re.IGNORECASE)
        except re.error:
            raise TokenizerBankError("分词器库包含无效的匹配规则") from None
    return bank


def wrap(bank: dict, text: str) -> str:
    return bank["wrapper"]["prefix"] + text + bank["wrapper"]["suffix"]


def _lse(values) -> float:
    top = max(values)
    if top == -math.inf:
        return top
    return top + math.log(sum(math.exp(v - top) for v in values))


def _log_geometric(distance: float, p: float) -> float:
    return math.log((1 - p) / (1 + p)) + abs(distance) * math.log(p)


def _log_residual(distance: float, rate: float) -> float:
    return _lse([math.log(1 - rate) + _log_geometric(distance, NARROW),
                 math.log(rate) + _log_geometric(distance, WIDE), math.log(FLOOR)])


def _nearest(delta: int, allowed) -> float:
    best = math.inf
    for value in allowed:
        if abs(delta - value) < abs(best):
            best = delta - value
    return best


class _Prepared:
    def __init__(self, bank: dict):
        self.index = {probe["id"]: j for j, probe in enumerate(bank["probes"])}
        self.values = [[(item.get("alternatives") or {}).get(str(j)) or [value] for j, value in enumerate(item["counts"])]
                       for item in bank["classes"]]
        self.alien_scale = []
        for j in range(len(bank["probes"])):
            ordered = sorted(item["counts"][j] for item in bank["classes"])
            self.alien_scale.append(math.exp(-1 / max(1.5, ALIEN_SPREAD * ordered[len(ordered) // 2])))
        self.roots: dict = {}
        self.plans: list = []
        for j in range(len(bank["probes"])):
            primary = [values[j][0] for values in self.values]
            low = min(primary) - PLAN_WINDOW
            self.plans.append((low, max(primary) + PLAN_WINDOW - low + 1))
        self.initial: dict = {}


_PREPARED: dict[int, tuple[dict, _Prepared]] = {}


def _prepare(bank: dict) -> _Prepared:
    hit = _PREPARED.get(id(bank))
    if hit is None or hit[0] is not bank:
        if len(_PREPARED) >= 4:
            _PREPARED.clear()
        hit = (bank, _Prepared(bank))
        _PREPARED[id(bank)] = hit
    return hit[1]


def _rows(state: _Prepared, observations) -> list[tuple[int, int]]:
    rows = []
    for observation in observations:
        if observation["probe"] is None:
            rows.append((-1, observation["tokens"]))
        elif observation["probe"] in state.index:
            rows.append((state.index[observation["probe"]], observation["tokens"]))
        else:
            raise TokenizerBankError("测试文本不在分词器库中")
    return rows


def _offsets(baseline: int):
    return range(baseline - OFFSET_WINDOW, baseline + OFFSET_WINDOW + 1)


def _class_evidence(state, rows, c, grid, baseline):
    terms, best_log, best_offset = [], -math.inf, baseline
    prior = -math.log(2 * OFFSET_WINDOW + 1)
    for offset in _offsets(baseline):
        residuals = [_nearest(tokens - offset, [0] if j == -1 else state.values[c][j]) for j, tokens in rows]
        for rate, weight in grid:
            log = sum(_log_residual(value, BASELINE_RATE if rows[i][0] == -1 else rate) for i, value in enumerate(residuals))
            terms.append(prior + math.log(weight) + log)
            if log > best_log:
                best_log, best_offset = log, offset
    return _lse(terms), best_offset


def _alien_evidence(state, rows, size, baseline):
    prior = -math.log(2 * OFFSET_WINDOW + 1)
    terms = []
    for offset in _offsets(baseline):
        total = prior
        for j, tokens in rows:
            if j == -1:
                total += _log_residual(tokens - offset, BASELINE_RATE)
                continue
            density = sum(math.exp(_log_geometric(_nearest(tokens - offset, values[j]), state.alien_scale[j]))
                          for values in state.values) / size
            total += math.log(density + FLOOR)
        terms.append(total)
    return _lse(terms)


def posterior(bank: dict, observations) -> dict | None:
    """None until the first baseline is answered, since it anchors the hidden overhead."""
    state = _prepare(bank)
    rows = _rows(state, observations)
    first = next((tokens for j, tokens in rows if j == -1), None)
    if first is None:
        return None
    size = len(bank["classes"])
    known = [_class_evidence(state, rows, c, KNOWN_RATES, first) for c in range(size)]
    relative = [_class_evidence(state, rows, c, RELATIVE_RATES, first) for c in range(size)]
    log_known = [math.log(PRIOR["known"] / size) + item[0] for item in known]
    log_relative = [math.log(PRIOR["relative"] / size) + item[0] for item in relative]
    log_alien = math.log(PRIOR["alien"]) + _alien_evidence(state, rows, size, first)
    evidence = _lse(log_known + log_relative + [log_alien])
    probes = [(j, tokens) for j, tokens in rows if j != -1]
    classes = []
    for c, item in enumerate(bank["classes"]):
        offset = known[c][1]
        classes.append({"id": item["id"], "exact": math.exp(log_known[c] - evidence),
                        "related": math.exp(log_relative[c] - evidence),
                        "matched": sum(1 for j, tokens in probes if _nearest(tokens - offset, state.values[c][j]) == 0),
                        "compared": len(probes), "overhead": offset})
    labs: dict[str, dict] = {}
    for c, item in enumerate(bank["classes"]):
        lab = labs.setdefault(item["lab"], {"lab": item["lab"], "lab_name": item["lab_name"], "total": 0.0})
        lab["total"] += classes[c]["exact"] + classes[c]["related"]
    classes.sort(key=lambda score: -(score["exact"] + score["related"]))
    alien = math.exp(log_alien - evidence)
    return {"classes": classes, "alien": alien, "answered": len(probes),
            "unknown": alien + sum(score["related"] for score in classes),
            "labs": sorted(labs.values(), key=lambda lab: -lab["total"])}


_DENSITY: dict[float, np.ndarray] = {}


def _density(distances: np.ndarray, rate: float) -> np.ndarray:
    table = _DENSITY.get(rate)
    if table is None:
        table = np.array([math.exp(_log_residual(d, rate)) for d in range(2048)])
        _DENSITY[rate] = table
    return table[np.minimum(np.abs(distances), 2047)]


def _roots(state: _Prepared, kind: str, c: int, j: int) -> np.ndarray:
    key = (kind, c, j)
    roots = state.roots.get(key)
    if roots is None:
        low, size = state.plans[j]
        y = np.arange(low, low + size)
        if kind != "alien":
            raw = _density(y - state.values[c][j][0], PLAN_RATE[kind])
        else:
            raw = np.zeros(size)
            for values in state.values:
                distance = np.abs(y - values[j][0])
                raw += np.exp(math.log((1 - state.alien_scale[j]) / (1 + state.alien_scale[j])) + distance * math.log(state.alien_scale[j]))
        roots = np.sqrt(raw / raw.sum())
        state.roots[key] = roots
    return roots


def next_probes(bank: dict, current: dict | None, asked: set, count: int) -> list[str]:
    """Greedy batch on the pairwise Bhattacharyya bound (see upstream nextProbes)."""
    state = _prepare(bank)
    if count <= 0:
        return []
    initial = current is None and not asked
    if initial and count in state.initial:
        return list(state.initial[count])
    position = {item["id"]: c for c, item in enumerate(bank["classes"])}
    scores = current["classes"][:PLANNED] if current else [{"id": item["id"], "exact": 1.0, "related": 0.0} for item in bank["classes"]]
    atoms = []
    for score in scores:
        c = position[score["id"]]
        atoms.append((score["id"], score["exact"], "known", c))
        if score["related"] > 0:
            atoms.append(("unknown", score["related"], "relative", c))
    if current and current["alien"] > 0:
        atoms.append(("unknown", current["alien"], "alien", -1))
    total = sum(atom[1] for atom in atoms) or 1
    pairs = [(a, b) for a in range(len(atoms)) for b in range(a + 1, len(atoms)) if atoms[a][0] != atoms[b][0]]
    weights = np.array([math.sqrt(atoms[a][1] * atoms[b][1]) / total for a, b in pairs])
    left = np.array([a for a, _ in pairs], dtype=int)
    right = np.array([b for _, b in pairs], dtype=int)
    candidates = [(probe["id"], j) for j, probe in enumerate(bank["probes"]) if probe["id"] not in asked]
    coefficients = {}
    for probe_id, j in candidates:
        roots = np.stack([_roots(state, kind, c, j) for _, _, kind, c in atoms]) if atoms else np.zeros((0, 1))
        coefficients[probe_id] = np.einsum("ij,ij->i", roots[left], roots[right]) if pairs else np.zeros(0)
    remaining = np.ones(len(pairs))
    chosen: list[str] = []
    while len(chosen) < count:
        best_id, best_gain = None, None
        for probe_id, _ in candidates:
            if probe_id in chosen:
                continue
            gain = float(np.sum(weights * remaining * (1 - coefficients[probe_id])))
            if best_gain is None or gain > best_gain:
                best_id, best_gain = probe_id, gain
        if best_id is None or best_gain < MINIMUM_GAIN:
            break
        chosen.append(best_id)
        remaining = remaining * coefficients[best_id]
    if initial:
        state.initial[count] = list(chosen)
    return chosen


def done(current: dict, maximum: int = MAXIMUM_PROBES) -> bool:
    if current["answered"] >= maximum:
        return True
    if current["answered"] < MINIMUM_PROBES:
        return False
    return max(current["classes"][0]["exact"], current["unknown"]) >= STOP_AT


def _normalize_model(model: str) -> str:
    return re.sub(r":.*$", "", re.sub(r"^.*/", "", model.strip().lower()))


def expected_classes(bank: dict, model: str) -> dict | None:
    name = _normalize_model(model)
    if not name:
        return None
    for entry in bank["api_models"]:
        if re.search(entry["pattern"], name, re.IGNORECASE):
            return {"expected": [entry["class"]] if entry["class"] else [], "vendor": entry["vendor"], "first_party": True}
    classes = [item for item in bank["classes"] if any(re.search(alias, name, re.IGNORECASE) for alias in item["aliases"])]
    if classes:
        return {"expected": [item["id"] for item in classes], "vendor": classes[0]["lab_name"], "first_party": False}
    return None


def verdict(bank: dict, current: dict, model: str = "") -> dict:
    by_exact = current["classes"][0]
    for score in current["classes"]:
        if score["exact"] > by_exact["exact"]:
            by_exact = score
    by_related = current["classes"][0]
    for score in current["classes"]:
        if score["related"] > by_related["related"]:
            by_related = score
    if by_exact["exact"] >= current["unknown"]:
        kind, top, confidence = "exact", by_exact, by_exact["exact"]
    elif by_related["related"] >= current["alien"]:
        kind, top, confidence = "related", by_related, by_related["related"]
    else:
        kind, top, confidence = "unknown", current["classes"][0], current["unknown"]
    expected = expected_classes(bank, model) if model else None
    claim = None
    if expected:
        if expected["expected"]:
            probability = sum(score["exact"] + (score["related"] if not expected["first_party"] else 0)
                              for score in current["classes"] if score["id"] in expected["expected"])
        else:
            probability = current["unknown"]
        status = "consistent" if probability >= 0.9 else "inconsistent" if probability <= 0.1 else "uncertain"
        claim = {**expected, "probability": probability, "status": status}
    return {"kind": kind, "top": dict(top), "confidence": confidence, "claim": claim}


Ask = Callable[[str, str], Awaitable[int]]


async def probe(bank: dict, ask: Ask, model: str = "", concurrency: int = 4, maximum: int = MAXIMUM_PROBES) -> dict:
    """Baseline + adaptive probes until the posterior settles, then the baseline again.

    ``ask(prompt, label)`` returns the upstream input-token count or raises. Stops at the first failure
    and keeps the partial run, like upstream ``probeTokenizer``.
    """
    texts = {item["id"]: item["text"] for item in bank["probes"]}
    run = {"steps": [], "observations": [], "posterior": None, "verdict": None, "baseline_drift": False, "error": None}
    asked: set[str] = set()

    async def one(probe_id):
        step = {"probe": probe_id, "state": "requesting"}
        run["steps"].append(step)
        if probe_id is not None:
            asked.add(probe_id)
        try:
            tokens = await ask(wrap(bank, "" if probe_id is None else texts[probe_id]), "tokenizer-" + (probe_id or "baseline"))
            step.update(state="done", tokens=tokens)
            run["observations"].append({"probe": probe_id, "tokens": tokens})
            run["posterior"] = posterior(bank, run["observations"])
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - recorded as a failed step; messages are local text
            step.update(state="failed", error=str(error)[:200])
            if run["error"] is None:
                run["error"] = str(error)[:200]

    async def batch(ids) -> bool:
        await asyncio.gather(*(one(item) for item in ids))
        return run["error"] is None

    concurrency = max(1, concurrency)
    if await batch([None, *next_probes(bank, None, asked, min(concurrency - 1, maximum))]):
        while run["posterior"] and not done(run["posterior"], maximum):
            following = next_probes(bank, run["posterior"], asked, min(concurrency, maximum - run["posterior"]["answered"]))
            if not following or not await batch(following):
                break
        if run["error"] is None and await batch([None]):
            baselines = {o["tokens"] for o in run["observations"] if o["probe"] is None}
            run["baseline_drift"] = len(baselines) > 1
    if run["posterior"] and run["posterior"]["answered"] > 0:
        run["verdict"] = verdict(bank, run["posterior"], model)
    return run

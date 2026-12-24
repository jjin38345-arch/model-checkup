"""Accept only the pinned engine's schemas and feature layout, never downloaded code."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import random
import re
import threading
from collections import OrderedDict
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import fingerprint as upstream
from . import v6_portable as vp

CODE_COMMIT = "09a0ae5009d943aa6cb5dd3c914b83b7e70826ac"
BUNDLED_COMMIT = "3e0d96665e4597767b8d33d73f83c78642923473"
REPOSITORY = "xqy2006/ModelTrace"
ALGORITHM = "absolute_dominance_v6.portable.1"
BANK_SCHEMA = "absolute-dominance-v6-bank"
BUNDLED_SHA256 = "8d5484b9e67df606d9bf00e59525be43c03386760176a13c42d92d37f723334a"
BUNDLED_BANK = Path(__file__).with_name("data") / "unified_bank.json"
MAX_BANK_BYTES = 16 * 1024 * 1024
MAX_BUNDLE_BYTES = 23 * 1024 * 1024
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
COMMIT_RE = re.compile(r"[0-9a-f]{40}\Z")
VERSION_RE = re.compile(r"mt-[0-9a-f]{40}-[0-9a-f]{64}\Z")
SCORE_NOTE = "统计相似度及引擎归一化权重，不是真实性概率、身份认证或 IQ；仅覆盖参考库标签。"
_CACHE: OrderedDict[str, dict] = OrderedDict()
CACHE_LOCK = threading.RLock()


class BankValidationError(ValueError):
    """Invalid, oversized or unsupported bank; no activation has occurred."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise BankValidationError(message)


def obj(value, required: str, optional: str = "") -> dict:
    require(type(value) is dict, "JSON schema: expected object")
    keys, opts = set(required.split()), set(optional.split())
    require(keys <= value.keys() and value.keys() <= keys | opts,
            "JSON schema: missing/unknown fields; unknown schema or algorithm requires program upgrade")
    return value


def array(value, length: int | None = None, maximum: int = 4096) -> list:
    require(type(value) is list and len(value) <= maximum, "JSON schema: invalid array size")
    if length is not None:
        require(len(value) == length, "Tensor/array shape mismatch; upgrade program for new feature layouts")
    return value


def integer(value, low: int = 0, high: int = 1_000_000_000) -> int:
    require(type(value) is int and low <= value <= high, "JSON schema: integer out of bounds")
    return value


def number(value, low: float = -1e6, high: float = 1e6) -> float:
    require(type(value) in (int, float) and math.isfinite(value) and low <= value <= high,
            "Non-finite or unreasonable numeric value")
    return float(value)


def text(value, maximum: int = 200) -> str:
    require(type(value) is str and 0 < len(value) <= maximum and all(ord(c) >= 32 for c in value),
            "JSON schema: invalid text")
    return value


def timestamp(value) -> str:
    text(value, 64)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        require(parsed.tzinfo is not None, "Timestamp must include timezone")
    except (ValueError, OverflowError) as exc:
        raise BankValidationError("Invalid timestamp") from exc
    return value


def strict_json(raw: bytes, limit: int = MAX_BANK_BYTES):
    require(type(raw) is bytes and 0 < len(raw) <= limit, "JSON size limit exceeded")

    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "Duplicate JSON key")
            result[key] = value
        return result

    def constant(value):
        raise BankValidationError("NaN/Infinity is forbidden")

    try:
        result = json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)
        # Bound nesting, node count and strings before any tensor is decoded.
        pending = [(result, 0)]
        count = 0
        while pending:
            value, depth = pending.pop()
            count += 1
            require(depth <= 20 and count <= 250_000, "JSON structure limit exceeded")
            if type(value) is dict:
                require(len(value) <= 4096, "Too many object fields")
                pending.extend((v, depth + 1) for v in value.values())
            elif type(value) is list:
                require(len(value) <= 4096, "Array size limit exceeded")
                pending.extend((v, depth + 1) for v in value)
            elif type(value) is float:
                require(math.isfinite(value), "NaN/Infinity is forbidden")
            elif type(value) is str:
                require(len(value) <= 8 * 1024 * 1024, "String size limit exceeded")
        return result
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise BankValidationError(str(exc)) from exc


def decode_base64(value, max_bytes: int) -> bytes:
    require(type(value) is str and len(value) <= 4 * ((max_bytes + 2) // 3), "Encoded size limit exceeded")
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, UnicodeError) as exc:
        raise BankValidationError("Invalid base64") from exc
    require(len(raw) <= max_bytes, "Decoded size limit exceeded")
    return raw


class Tensors:
    def __init__(self):
        self.elements = 0

    def vector(self, value, n: int | None = None, *, dtype="<f8", positive=False,
               nonnegative=False, maximum=8192) -> np.ndarray:
        if type(value) is dict:
            obj(value, "f32")
            require(dtype == "<f8", "Unexpected tensor encoding")
            value, dtype = value["f32"], "<f4"
        size = np.dtype(dtype).itemsize
        raw = decode_base64(value, (n if n is not None else maximum) * size)
        require(len(raw) % size == 0, "Misaligned tensor bytes")
        result = np.frombuffer(raw, dtype=dtype)
        require(result.size <= maximum if n is None else result.size == n, "Tensor shape mismatch")
        self.elements += result.size
        require(self.elements <= 8_000_000, "Total tensor allocation limit exceeded")
        require(bool(np.isfinite(result).all()) and bool((np.abs(result.astype(float)) <= 1e6).all()),
                "Non-finite or unreasonable tensor")
        if positive:
            require(bool((result >= 1e-9).all()), "Scale/variance must be positive")
        if nonnegative:
            require(bool((result >= 0).all()), "Tensor must be nonnegative")
        return result

    def matrix(self, value, rows: int | None, cols: int) -> int:
        obj(value, "shape scales data", "bits")
        shape = array(value["shape"], 2)
        r = integer(shape[0], 1, 4096)
        c = integer(shape[1], 1, 4096)
        require((rows is None or r == rows) and c == cols and r * c <= 2_000_000,
                "Matrix shape mismatch/size limit")
        bits = integer(value.get("bits", 16), 8, 16)
        require(bits in (8, 16), "Unknown matrix codec; upgrade program")
        scales = self.vector(value["scales"], r, dtype="<f4", nonnegative=True)
        q = self.vector(value["data"], r * c, dtype="i1" if bits == 8 else "<i2")
        require(float(np.max(scales)) * max(1, float(np.max(np.abs(q.astype(float))))) <= 1e6,
                "Unreasonable decoded matrix")
        return r


@lru_cache(maxsize=1)
def _locked_method() -> str:
    with BUNDLED_BANK.open("rb") as handle:
        raw = handle.read(MAX_BANK_BYTES + 1)
    require(hashlib.sha256(raw).hexdigest() == BUNDLED_SHA256, "Bundled algorithm metadata checksum mismatch")
    return json.dumps(strict_json(raw)["method"], sort_keys=True, allow_nan=False)


def _validate_bank(bank: dict) -> None:
    obj(bank, "schema built_at method recommended_queries minimum_valid_numbers source_scope providers calibration models v6_portable")
    require(bank["schema"] == BANK_SCHEMA, "Unknown bank schema; upgrade program")
    timestamp(bank["built_at"])
    # The method specification is code-locked, while learned data are independently versioned.
    require(json.dumps(bank["method"], sort_keys=True, allow_nan=False) == _locked_method(),
            "Algorithm change requires program upgrade")
    integer(bank["recommended_queries"], 3, 3)
    integer(bank["minimum_valid_numbers"], 80, 80)
    text(bank["source_scope"], 2000)
    for provider in array(bank["providers"], maximum=64):
        text(provider)
    obj(bank["calibration"], "1 2 3")
    for cal in bank["calibration"].values():
        obj(cal, "beta cv_accuracy cv_correct cv_samples cv_nll fallback")
        number(cal["beta"], 1e-9, 100)
        if cal["cv_accuracy"] is not None:
            number(cal["cv_accuracy"], 0, 1)
        integer(cal["cv_correct"])
        integer(cal["cv_samples"], cal["cv_correct"])
        number(cal["cv_nll"], 0)
        require(type(cal["fallback"]) is bool, "Invalid calibration flag")
    models = array(bank["models"], maximum=64)
    require(len(models) >= 2, "At least two reference labels required")
    ids = []
    for model in models:
        obj(model, "id display_name family family_name response_count valid_number_count conditions counts")
        for key in ("id", "display_name", "family", "family_name"):
            text(model[key])
        ids.append(model["id"])
        integer(model["response_count"], 1, 1_000_000)
        integer(model["valid_number_count"], 1)
        require(type(model["conditions"]) is dict and len(model["conditions"]) <= 256, "Invalid conditions")
        for key, count in model["conditions"].items():
            text(key)
            integer(count)
        counts = array(model["counts"], 355)
        for count in counts:
            integer(count)
        require(sum(counts) == model["valid_number_count"], "Counts total mismatch")
    require(len(set(ids)) == len(ids), "Duplicate model labels")
    p = obj(bank["v6_portable"], "schema M present_sources hazard ar_b0 ar_a0 rv_coefs rv_shared psi_splines pvs vmfs kr_mm ref_et sref_b4 theta_1 theta_3 tau_1 tau_2 tau_3")
    require(p["schema"] == ALGORITHM, "Unknown portable schema; upgrade program")
    m = integer(p["M"], 2, 64)
    require(m == len(ids) and p["present_sources"] == ids, "Model/source dimension mismatch")
    t = Tensors()
    for key, n in (("hazard", 355), ("ar_b0", 355), ("ar_a0", 20),
                   ("rv_coefs", m * 355), ("rv_shared", 355), ("theta_1", 13), ("theta_3", 13)):
        t.vector(p[key], n, positive=key == "hazard")
    for key in ("tau_1", "tau_2", "tau_3"):
        number(p[key], 1e-9, 100)
    splines = p["psi_splines"]
    require(type(splines) is dict and 1 <= len(splines) <= 6, "Invalid spline map")
    for key, sp in splines.items():
        require(re.fullmatch(r"[1-9][0-9]{0,2}", key) is not None, "Invalid spline dimension")
        obj(sp, "x_max y dy")
        number(sp["x_max"], 1e-6, 1e6)
        y = t.vector(sp["y"])
        require(16 <= len(y) <= 8192, "Invalid spline length")
        t.vector(sp["dy"], len(y))
    pair_count = m * (m - 1) // 2
    for pv, dim in zip(array(p["pvs"], 5), (195, 1536, 1148, 2562, 1583)):
        obj(pv, "mu0 sc u_cot damp_c W1 b1 r1 W3 b3 r3", "Q Q1 Q3")
        require(("Q" in pv and "Q1" not in pv and "Q3" not in pv)
                or ("Q" not in pv and "Q1" in pv and "Q3" in pv), "Invalid projection layout")
        for key in ("mu0", "sc", "u_cot"):
            t.vector(pv[key], dim, positive=key == "sc")
        number(pv["damp_c"], 0, 1)
        for suffix in ("1", "3"):
            q = pv["Q"] if "Q" in pv else pv["Q" + suffix]
            rank = t.matrix(q, None, dim)
            require(rank <= 256, "Projection rank limit exceeded")
            t.matrix(pv["W" + suffix], pair_count, rank)
            t.vector(pv["b" + suffix], pair_count)
            number(pv["r" + suffix], 1e-9)
    ranks = set()
    for vm, dim in zip(array(p["vmfs"], 6), (1148, 162, 975, 830, 1065, 2207)):
        obj(vm, "r mu0 sc P_proj offset_sub M_unit_base kappa_c rho_c rho_sib eff_n open_est")
        r = integer(vm["r"], 1, 256)
        ranks.add(str(r))
        require(str(r) in splines, "Missing spline")
        t.vector(vm["mu0"], dim)
        t.vector(vm["sc"], dim, positive=True)
        t.matrix(vm["P_proj"], r, dim)
        t.vector(vm["offset_sub"], r)
        t.vector(vm["M_unit_base"], m * r)
        for key in ("kappa_c", "rho_c", "rho_sib", "eff_n"):
            t.vector(vm[key], m, positive=True)
        obj(vm["open_est"], "kap1 ln1 kap3 ln3 kh1 lnh1 kh3 lnh3")
        for value in vm["open_est"].values():
            t.vector(value, m, nonnegative=True)
    require(ranks == set(splines), "Unexpected spline dimensions")
    kr = obj(p["kr_mm"], "n_lm bw mu sd P_krr Z_lm alpha_rbf alpha_lap H_rbf H_lap")
    lm = integer(kr["n_lm"], 1, 512)
    number(kr["bw"], 1e-9)
    t.vector(kr["mu"], 3246)
    t.vector(kr["sd"], 3246, positive=True)
    rank = t.matrix(kr["P_krr"], None, 3246)
    require(rank <= 256, "KRR rank limit exceeded")
    t.matrix(kr["Z_lm"], lm, rank)
    for suffix in ("rbf", "lap"):
        t.vector(kr["alpha_" + suffix], lm * m)
        t.matrix(kr["H_" + suffix], lm, lm)

    def pair_common(pm, seen):
        a, b = integer(pm["a"], 0, m - 1), integer(pm["b"], 0, m - 1)
        require(a < b and (a, b) not in seen, "Invalid/duplicate pair indices")
        seen.add((a, b))
        wi = t.vector(pm["wi"], dtype="<i4", maximum=4096)
        require(bool(((wi >= 0) & (wi < vp.ET_EXT_DIM)).all()) and len(set(wi.tolist())) == len(wi),
                "Invalid sparse feature indices")
        t.vector(pm["wv"], len(wi))
        number(pm["rel"], 0, 1)

    ref = obj(p["ref_et"], "mu_c sc_c mu_g sc_g pairs")
    for key, n in (("mu_c", 225), ("sc_c", 225), ("mu_g", 436), ("sc_g", 436)):
        t.vector(ref[key], n, positive=key.startswith("sc"))
    seen = set()
    for pm in array(ref["pairs"], maximum=pair_count):
        obj(pm, "a b w1 m1 wi wv emid w2 m2 mu_a mu_b var2 rel")
        pair_common(pm, seen)
        number(pm["emid"])
        for key, n in (("w1", 124), ("m1", 124), ("w2", 537), ("m2", 537),
                       ("mu_a", 2), ("mu_b", 2), ("var2", 2)):
            t.vector(pm[key], n, positive=key == "var2")
    sb = obj(p["sref_b4"], "scalers pairs")
    dims = (96, 162, 1142, 1869, 323, 1401)
    for sc, dim in zip(array(sb["scalers"], 6), dims):
        obj(sc, "mu sc uc dmp rc")
        rc = integer(sc["rc"], 0, 64)
        t.vector(sc["mu"], dim)
        t.vector(sc["sc"], dim, positive=True)
        t.vector(sc["uc"], rc * dim)
        dmps = t.vector(sc["dmp"], rc, nonnegative=True)
        require(bool((dmps <= 1).all()), "Invalid dampening weights")
    seen = set()
    for pm in array(sb["pairs"], maximum=pair_count):
        obj(pm, "a b ws mids wi wv emid_s bias rel", "vmf_mid")
        pair_common(pm, seen)
        for key in ("emid_s", "bias", "vmf_mid"):
            number(pm.get(key, 0))
        for key in ("ws", "mids"):
            for val, dim in zip(array(pm[key], 6), dims):
                t.vector(val, dim)


def offline_selftest(bank: dict) -> None:
    """Execute original inference for K=1,2,3, without any network/model client.

    These are reproducible synthetic compatibility probes, NOT model identity
    evidence or a new calibration/training set.
    """
    rng = random.Random(9001)
    outputs = [{"text": ",".join(str(rng.randint(1, 355)) for _ in range(n)), "expected_count": n}
               for n in (308, 325, 342)]
    for k in (1, 2, 3):
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            result = upstream.analyze_outputs(outputs[:k], bank)
        require(result["decision"] in ("accept", "reject"), "Offline inference selftest failed")
        require(result["used_outputs"] == k and len(result["results"]) == len(bank["models"]),
                "Offline inference dimension mismatch")
        probs = [item["probability"] for item in result["results"]] + [result["unknown_probability"]]
        require(all(math.isfinite(p) and 0 <= p <= 1 for p in probs)
                and abs(sum(probs) - 1) < 1e-8, "Offline inference invalid distribution")
        # Force all result fields to be JSON-safe, not just the winning score.
        json.dumps(result, allow_nan=False)


def validated_bank(raw: bytes, digest: str | None = None) -> dict:
    actual = hashlib.sha256(raw).hexdigest()
    require(digest is None or actual == digest, "Bank SHA256 mismatch (checksum, not signature)")
    with CACHE_LOCK:
        if actual in _CACHE:
            _CACHE.move_to_end(actual)
            return _CACHE[actual]
        try:
            bank = strict_json(raw)
            _validate_bank(bank)
            offline_selftest(bank)
        except (KeyError, TypeError, ValueError, ArithmeticError, IndexError) as exc:
            raise BankValidationError(f"Bank validation/selftest failed: {exc}") from exc
        _CACHE[actual] = bank
        while len(_CACHE) > 4:
            _CACHE.popitem(last=False)
        return bank

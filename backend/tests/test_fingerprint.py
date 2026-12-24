from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import math
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.fingerprint import FingerprintEngine, MAX_OUTPUT_CHARS
from app.fingerprint_updates import FingerprintStore, FingerprintUpdateError, make_bundle
from app import fingerprint_updates as updates
from vendor.modeltrace import fingerprint as upstream
from vendor.modeltrace import validation
from vendor.modeltrace.validation import (
    ALGORITHM, BUNDLED_BANK, BUNDLED_COMMIT, BUNDLED_SHA256, CODE_COMMIT, MAX_BANK_BYTES,
    BankValidationError, strict_json, validated_bank,
)

# Exact published reference responses, not paid calls or synthetic target search.
# Source: xqy2006/ModelTrace@09a0ae5009d943aa6cb5dd3c914b83b7e70826ac,
# data/gpt_reference.jsonl, gpt-5.4__query-10/11/12 (MIT, vendor LICENSE).
# These training-reference fixtures verify parity, NOT out-of-sample accuracy.
REFERENCE_OUTPUTS = [
    """184, 27, 311, 96, 205, 143, 352, 18, 267, 121, 74, 233, 158, 39, 290, 112, 346, 61, 176, 254, 9
327, 148, 83, 219, 301, 57, 164, 245, 132, 14, 338, 191, 70, 275, 107, 224, 44, 315, 156, 286, 97
12, 259, 173, 334, 68, 201, 126, 349, 52, 237, 89, 308, 141, 22, 264, 185, 116, 343, 76, 212, 154
295, 31, 248, 167, 355, 109, 58, 282, 137, 203, 17, 321, 92, 230, 149, 40, 272, 118, 336, 65, 194
251, 129, 6, 314, 178, 84, 223, 145, 347, 54, 266, 111, 299, 35, 160, 241, 73, 325, 187, 120, 278
47, 209, 133, 344, 25, 256, 171, 99, 288, 15, 232, 151, 63, 303, 196, 108, 339, 81, 214, 140, 269
124, 351, 50, 243, 162, 28, 317, 94, 206, 135, 7, 284, 175, 228, 119, 330, 56, 189, 262, 101, 146
298, 33, 218, 170, 342, 87, 239, 152, 20, 307, 182, 69, 253, 127, 354, 43, 200, 114, 291, 157, 80
271, 10, 323, 186, 53, 244, 138, 316, 91, 211, 166, 36, 279, 123, 340, 72, 234, 147, 5, 257, 193
105, 350, 59, 220, 169, 30, 293, 115, 247, 88, 332, 155, 24, 204, 131, 348, 66, 276, 181, 102, 287
41, 236, 159, 13, 319, 198, 77, 252, 144, 329, 60, 172, 283, 117, 21, 300, 195, 85, 261, 134, 345
95, 225, 163, 49, 310, 179, 71, 242, 125, 337, 16, 208, 150, 292, 104, 46, 268, 188, 113, 326, 64
199, 139, 353, 32, 240, 174, 90, 305, 142, 8, 281, 161, 231, 122, 341, 55, 216, 153, 26, 289, 197
106, 246, 82, 318, 177, 51, 227, 136, 302, 93, 19, 273, 165, 335, 75, 210, 128, 42, 296, 180, 110""",
    """248, 17, 301, 94, 156, 233, 41, 355, 128, 72, 219, 186, 9, 274, 147, 63, 312, 198, 25, 336, 111, 257, 84, 173, 52, 289, 134, 7, 241, 160, 98, 327, 46, 210, 152, 68, 295, 119, 14, 265, 182, 37, 344, 125, 228, 79, 193, 58, 271, 140, 3, 316, 167, 88, 249, 132, 21, 284, 176, 64, 339, 107, 222, 49, 154, 297, 91, 12, 263, 185, 33, 351, 143, 236, 76, 201, 55, 278, 121, 18, 309, 169, 96, 244, 130, 43, 286, 174, 69, 333, 114, 227, 60, 158, 292, 83, 5, 254, 190, 39, 320, 146, 235, 74, 208, 57, 272, 137, 27, 345, 123, 216, 89, 164, 298, 102, 11, 259, 181, 47, 314, 149, 231, 70, 197, 62, 281, 136, 24, 337, 116, 225, 81, 171, 293, 93, 6, 246, 188, 35, 323, 144, 239, 77, 203, 54, 269, 127, 16, 352, 162, 99, 251, 133, 29, 287, 178, 66, 331, 110, 220, 50, 157, 300, 86, 2, 261, 184, 42, 318, 151, 230, 73, 195, 59, 275, 138, 20, 342, 124, 214, 92, 166, 290, 104, 13, 256, 179, 45, 307, 148, 238, 78, 205, 56, 282, 129, 31, 334, 117, 224, 82, 172, 296, 97, 8, 243, 191, 38, 321, 145, 232, 71, 199, 61, 267, 139, 22, 348, 122, 217, 87, 163, 285, 106, 15, 258, 183, 48, 311, 150, 240, 75, 194, 53, 279, 126, 26, 340, 118, 221, 80, 168, 294, 95, 4, 247, 187, 36, 324, 142, 229, 67, 206, 65, 273, 135, 19, 346, 120, 212, 90, 165, 288, 101, 10, 264, 177, 44, 313, 153, 234, 85, 200, 51, 280, 131, 28, 332, 115, 223, 40, 170, 299, 108, 1, 253, 189, 34, 319, 141, 226, 32, 196, 30, 266, 109, 23, 347, 155, 215, 100, 161, 291, 103, 213, 252, 192, 302, 112, 283, 159, 325, 105, 245, 175, 315, 113, 270, 202, 343, 242, 207, 326, 211, 250, 335, 204, 303, 328, 260, 349, 268, 317, 329, 262, 350, 304, 330, 276, 341, 277, 305, 306, 308, 310, 322, 338, 353, 354, 27""",
    """184, 27, 311, 96, 142, 355, 68, 203, 17, 249, 121, 287, 54, 198, 333, 75, 9, 260, 146, 302, 88, 171, 34, 215, 129, 274, 6, 190, 347, 113, 57, 221, 164, 295, 81, 238, 14, 326, 107, 252, 43, 179, 319, 92, 266, 125, 208, 31, 341, 153, 70, 284, 19, 196, 330, 102, 247, 58, 173, 314, 85, 230, 11, 289, 134, 205, 49, 352, 77, 241, 158, 300, 24, 187, 320, 99, 263, 140, 212, 3, 348, 116, 61, 224, 169, 293, 83, 236, 16, 307, 127, 254, 46, 181, 339, 72, 201, 149, 277, 28, 192, 5, 322, 110, 245, 65, 176, 298, 90, 233, 22, 286, 137, 210, 52, 343, 119, 267, 38, 155, 304, 79, 227, 12, 318, 144, 257, 41, 185, 332, 97, 271, 131, 206, 63, 350, 108, 239, 18, 291, 160, 217, 56, 178, 325, 94, 251, 124, 200, 30, 344, 74, 282, 13, 195, 315, 104, 243, 67, 172, 299, 87, 225, 7, 310, 136, 259, 44, 188, 336, 114, 53, 219, 162, 294, 82, 237, 20, 323, 148, 255, 35, 177, 328, 93, 269, 123, 214, 60, 351, 106, 246, 15, 283, 156, 229, 47, 191, 337, 78, 204, 26, 312, 133, 262, 50, 183, 346, 112, 64, 223, 170, 297, 86, 234, 10, 321, 145, 250, 39, 199, 335, 100, 276, 128, 211, 55, 180, 327, 91, 265, 120, 240, 29, 349, 151, 281, 8, 193, 317, 109, 244, 66, 174, 303, 84, 231, 21, 288, 139, 258, 42, 186, 331, 98, 272, 126, 209, 59, 175, 324, 95, 253, 118, 220, 4, 340, 154, 280, 23, 194, 308, 111, 242, 69, 168, 301, 89, 232, 2, 313, 141, 256, 37, 182, 334, 101, 273, 130, 207, 62, 166, 345, 115, 248, 33, 290, 157, 228, 48, 197, 316, 105, 235, 71, 163, 296, 80, 226, 1, 306, 143, 261, 45, 189, 342, 117, 270, 132, 216, 51, 167, 329, 103, 264, 122, 213, 36, 202""",
]


@pytest.fixture
def raw_bank():
    return BUNDLED_BANK.read_bytes()


@pytest.fixture
def store(tmp_path):
    return FingerprintStore(tmp_path)


@pytest.fixture
def engine(tmp_path):
    return FingerprintEngine(tmp_path, mode_provider=lambda: {"engine": "modeltrace"})


def encoded_bank(bank):
    return json.dumps(bank, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def revised_bank(raw, marker="revision"):
    bank = json.loads(raw)
    bank["source_scope"] = marker
    return encoded_bank(bank)


def test_bundled_initialization_and_contract(store, raw_bank):
    assert hashlib.sha256(raw_bank).hexdigest() == BUNDLED_SHA256
    state = store.status()
    assert set(state) == {"active", "versions", "coverage", "source", "note"}
    assert len(state["coverage"]) == state["versions"][0]["models"] == 23
    assert state["active"] == f"mt-{BUNDLED_COMMIT}-{BUNDLED_SHA256}"
    assert "不是签名" in state["note"]
    assert "IQ" in state["note"]
    assert len(list(store.data_dir.iterdir())) == 1  # No SQLite/config touched.
    assert FingerprintStore(store.data_dir).status() == state


def test_challenges_use_original_generator_once(engine, monkeypatch):
    source = upstream.generate_challenges(3)
    generate = Mock(return_value=source)
    monkeypatch.setattr(upstream, "generate_challenges", generate)
    snapshot = engine.snapshot()
    challenges = engine.challenges(snapshot)
    assert [c["prompt"] for c in challenges] == [c["prompt"] for c in source]
    assert [c["expected_count"] for c in challenges] == [c["expected_count"] for c in source]
    assert len(challenges) == 3
    assert all(308 <= c["expected_count"] <= 342 and c["max_tokens"] == 2048 for c in challenges)
    assert all("355" in c["prompt"] and "禁止调用" in c["prompt"] for c in challenges)
    challenges[0]["prompt"] = "mutated"
    assert engine.challenges(snapshot)[0]["prompt"] == source[0]["prompt"]
    generate.assert_called_once_with(6)
    json.dumps(snapshot, allow_nan=False)


@pytest.mark.parametrize("k", [1, 2, 3])
def test_reference_packet_exact_upstream_parity(engine, k):
    snapshot = engine.snapshot()
    outputs = REFERENCE_OUTPUTS[:k]
    items = [{"text": output, "expected_count": snapshot["challenges"][i]["expected_count"]}
             for i, output in enumerate(outputs)]
    raw = upstream.analyze_outputs(items, engine.store.bank_for_snapshot(snapshot))
    result = engine.classify(outputs, snapshot)
    assert result["verdict"] == ("matched" if raw["decision"] == "accept" else "unknown")
    assert result["thresholds"] == {"tau_abs": 0.46, "dom_rival": 1.65, "dom_u": 1.40}
    assert result["unknown_weight"] == pytest.approx(raw["unknown_probability"], abs=1e-14)
    assert result["used_outputs"] == k
    for candidate, original in zip(result["candidates"], raw["results"]):
        assert candidate["id"] == original["model"]
        assert candidate["engine_weight"] == pytest.approx(original["probability"], abs=1e-14)
        assert candidate["score"] == pytest.approx(original["profile_similarity"], abs=1e-14)
        assert candidate["raw_score"] == pytest.approx(original["score"], abs=1e-14)
    if k == 3:
        assert result["verdict"] == "matched"
        assert result["name"] == "gpt-5.4"
    assert "不是真实性概率" in result["score_note"]
    json.dumps(result, allow_nan=False)


def test_uniform_unknown_is_not_forced_to_top_candidate(engine):
    rng = random.Random(9001)
    outputs = [",".join(str(rng.randint(1, 355)) for _ in range(n)) for n in (308, 325, 342)]
    result = engine.classify(outputs, engine.snapshot())
    assert result["verdict"] == "unknown"
    assert result["name"] is None and result["score"] is None
    assert result["reject_reason"] == "outside_library_or_incompatible"
    assert len(result["candidates"]) == 23


@pytest.mark.parametrize("outputs", [[], ["不能完成"], ["0, 356, 999"] * 3,
    ["1,2,3"] * 3, ["x" * (MAX_OUTPUT_CHARS + 1)] * 3,
    ["9" * 5000] * 3, ["1," * 3000] * 3])
def test_insufficient_never_infers_or_retries(engine, outputs, monkeypatch):
    infer = Mock(side_effect=AssertionError("must not infer"))
    monkeypatch.setattr(upstream, "analyze_outputs", infer)
    result = engine.classify(outputs, engine.snapshot())
    assert result["verdict"] == "insufficient"
    assert result["candidates"] == []
    infer.assert_not_called()


def test_original_55_percent_threshold(engine):
    snapshot = engine.snapshot()
    minimum = math.ceil(snapshot["challenges"][0]["expected_count"] * 0.55)
    assert engine.classify(["1," * (minimum - 1)], snapshot)["verdict"] == "insufficient"
    result = engine.classify(["1," * minimum], snapshot)
    assert result["used_outputs"] == 1
    assert result["diagnostics"][0]["minimum_numbers"] == minimum


@pytest.mark.parametrize("outputs", [[1], ["a"] * 7, "not-a-list"])
def test_bad_output_contract(engine, outputs):
    with pytest.raises(ValueError):
        engine.classify(outputs, engine.snapshot())


def test_import_rollback_and_running_snapshot(engine, raw_bank):
    snapshot = engine.snapshot()
    original_path = Path(snapshot["path"])
    original_bytes = original_path.read_bytes()
    before = engine.classify(REFERENCE_OUTPUTS, snapshot)
    revised = revised_bank(raw_bank)
    imported = engine.store.import_bundle(make_bundle(revised, "a" * 40))
    assert imported["active"] != snapshot["id"]
    assert len(imported["versions"]) == 2
    new_snapshot = engine.snapshot()
    assert new_snapshot["origin"] == "offline-declared"
    assert new_snapshot["path"] != snapshot["path"]
    assert original_path.read_bytes() == original_bytes
    assert engine.classify(REFERENCE_OUTPUTS, snapshot) == before
    assert engine.challenges(snapshot) == snapshot["challenges"]
    assert engine.store.rollback(snapshot["id"])["active"] == snapshot["id"]
    assert engine.classify(REFERENCE_OUTPUTS, new_snapshot)["version"] == new_snapshot["id"]
    assert len(engine.store.status()["versions"]) == 2
    assert engine.store.import_bundle(make_bundle(revised, "a" * 40))["active"] == imported["active"]
    assert len(engine.store.status()["versions"]) == 2


@pytest.mark.parametrize("version", ["../x", "..\\x", "C:/x", "mt-../../x", "x" * 1000, None])
def test_version_traversal_rejected(store, version):
    old = store.status()["active"]
    with pytest.raises(ValueError):
        store.rollback(version)
    assert store.status()["active"] == old


def test_snapshot_cannot_substitute_path_or_version(engine):
    snapshot = engine.snapshot()
    for key, value in (("path", "C:/Windows/win.ini"), ("sha256", "0" * 64),
                       ("id", "../x"), ("version", "changed"), ("code_commit", "f" * 40)):
        altered = {**snapshot, key: value}
        with pytest.raises(ValueError):
            engine.classify(REFERENCE_OUTPUTS, altered)


@pytest.mark.parametrize("damage", ["schema", "algorithm", "nan", "infinity", "shape", "models", "counts",
                                      "duplicate_label", "zero_scale", "base64", "sparse_index", "unknown_field"])
def test_invalid_bank_does_not_activate(store, raw_bank, damage):
    old = store.status()["active"]
    bank = json.loads(raw_bank)
    p = bank["v6_portable"]
    if damage == "schema":
        bank["schema"] = "v99"
    elif damage == "algorithm":
        p["schema"] = "v99"
    elif damage in ("nan", "infinity"):
        values = np.ones(355, dtype="<f8")
        values[1] = np.nan if damage == "nan" else np.inf
        p["hazard"] = base64.b64encode(values.tobytes()).decode()
    elif damage == "shape":
        p["pvs"][0]["Q"]["shape"] = [10**9, 195]
    elif damage == "models":
        p["M"] = 20000
    elif damage == "counts":
        bank["models"][0]["counts"].pop()
    elif damage == "duplicate_label":
        bank["models"][1]["id"] = bank["models"][0]["id"]
    elif damage == "zero_scale":
        p["pvs"][0]["sc"] = base64.b64encode(np.zeros(195, dtype="<f8").tobytes()).decode()
    elif damage == "base64":
        p["hazard"] = "__import__('os')"
    elif damage == "sparse_index":
        p["ref_et"]["pairs"][0]["a"] = 99
    elif damage == "unknown_field":
        p["execute"] = "python malware.py"
    with pytest.raises(ValueError):
        store.import_bundle(make_bundle(encoded_bank(bank)))
    assert store.status()["active"] == old
    assert len(store.status()["versions"]) == 1


@pytest.mark.parametrize("raw", [b'{"a":NaN}', b'{"a":Infinity}', b'{"a":1e999}',
                                    b'{"a":1,"a":2}', b'{"a":-Infinity}', b'[' * 2000])
def test_strict_json_rejects_nonfinite_duplicate_and_depth(raw):
    with pytest.raises(ValueError):
        strict_json(raw)


@pytest.mark.parametrize("damage", ["repo", "file", "checksum", "code", "algorithm", "commit", "base64"])
def test_invalid_bundle_envelope(store, raw_bank, damage):
    old = store.status()["active"]
    bundle = make_bundle(raw_bank)
    if damage == "repo":
        bundle["repository"] = "evil/ModelTrace"
    elif damage == "file":
        bundle["files"]["../unified_bank.json"] = bundle["files"].pop("unified_bank.json")
    elif damage == "checksum":
        bundle["files"]["unified_bank.json"]["sha256"] = "0" * 64
    elif damage == "code":
        bundle["files"]["fingerprint.py"] = {"content": "import os"}
    elif damage == "algorithm":
        bundle["algorithm"] = "v99"
    elif damage == "commit":
        bundle["commit"] = "main"
    else:
        bundle["files"]["unified_bank.json"]["content"] = "!notbase64!"
    with pytest.raises(ValueError):
        store.import_bundle(bundle)
    assert store.status()["active"] == old


def test_size_limits_before_decode(store, raw_bank):
    bundle = make_bundle(raw_bank)
    bundle["files"]["unified_bank.json"]["content"] = "A" * (4 * ((MAX_BANK_BYTES + 2) // 3) + 4)
    with pytest.raises(ValueError, match="size"):
        store.import_bundle(bundle)
    with pytest.raises(ValueError, match="size"):
        strict_json(b" " * (MAX_BANK_BYTES + 1))


def test_selftest_must_execute_and_failure_prevents_activation(store, raw_bank, monkeypatch):
    original = store.status()["active"]
    probe = Mock(side_effect=ValueError("offline inference failed"))
    monkeypatch.setattr(validation, "offline_selftest", probe)
    with pytest.raises(ValueError, match="selftest"):
        store.import_bundle(make_bundle(revised_bank(raw_bank, "selftest-failure")))
    probe.assert_called_once()
    assert store.status()["active"] == original


def test_selftest_calls_original_for_all_packet_sizes(raw_bank, monkeypatch):
    real = upstream.analyze_outputs
    infer = Mock(wraps=real)
    monkeypatch.setattr(upstream, "analyze_outputs", infer)
    validation.offline_selftest(json.loads(raw_bank))
    assert [len(call.args[0]) for call in infer.call_args_list] == [1, 2, 3]


def test_online_failure_keeps_old_bank(store, monkeypatch):
    before = store.status()
    fetch = Mock(side_effect=OSError("network down"))
    monkeypatch.setattr(updates, "_fetch", fetch)
    checked = asyncio.run(store.check())
    assert checked["status"] == "error" and checked["error_code"] == "connection_error"
    assert checked["commit"] is None
    assert checked["available"] is False and checked["current"] == before["active"]
    with pytest.raises(FingerprintUpdateError):
        asyncio.run(store.update("a" * 40))
    assert store.status() == before


def test_online_commit_resolution_and_data_only_download(store, raw_bank, monkeypatch):
    commit = "b" * 40
    revised = revised_bank(raw_bank, "online")
    metadata = {"type": "file", "path": updates.DATA_PATH, "encoding": "none", "content": "",
                "sha": updates._git_blob_sha(revised), "size": len(revised)}
    fetch = Mock(side_effect=[json.dumps([{"sha": commit}]).encode(), json.dumps(metadata).encode(), revised])
    monkeypatch.setattr(updates, "_fetch", fetch)
    checked = asyncio.run(store.check())
    assert checked == {"status": "available", "commit": commit, "available": True,
                       "current": store.status()["active"],
                       "message": "发现新的指纹数据；只有通过 schema、张量校验及离线推理后才可激活。"}
    assert fetch.call_args_list[0].args[0] == updates.COMMITS_URL
    assert "?path=data/unified_bank.json&per_page=1" in updates.COMMITS_URL
    assert fetch.call_args_list[1].args[0] == f"{updates.CONTENTS_URL}?ref={commit}"
    updated = asyncio.run(store.update(commit))
    assert updated["active"].startswith(f"mt-{commit}-")
    url = fetch.call_args.args[0]
    assert url == f"https://api.github.com/repos/xqy2006/ModelTrace/contents/data/unified_bank.json?ref={commit}"
    assert ".py" not in url
    assert store.snapshot()["code_commit"] == CODE_COMMIT
    assert store.snapshot()["origin"] == "github"


@pytest.mark.parametrize("commit", ["main", "HEAD", "../x", "https://evil/x", "0" * 39, "A" * 40])
def test_online_update_rejects_mutable_refs(store, commit, monkeypatch):
    fetch = Mock()
    monkeypatch.setattr(updates, "_fetch", fetch)
    with pytest.raises(ValueError):
        asyncio.run(store.update(commit))
    fetch.assert_not_called()


def test_online_bad_data_preserves_pointer(store, monkeypatch):
    before = store.pointer.read_bytes()
    monkeypatch.setattr(updates, "_fetch", Mock(return_value=b'{"schema":"unknown"}'))
    with pytest.raises(FingerprintUpdateError, match="未激活"):
        asyncio.run(store.update("c" * 40))
    assert store.pointer.read_bytes() == before


def test_atomic_pointer_failure_keeps_old_version(store, raw_bank, monkeypatch):
    before = store.status()["active"]
    replace = updates.os.replace

    def fail_pointer(src, dst):
        if Path(dst) == store.pointer:
            raise OSError("simulated interruption before atomic pointer replace")
        return replace(src, dst)

    monkeypatch.setattr(updates.os, "replace", fail_pointer)
    with pytest.raises(OSError):
        store.import_bundle(make_bundle(revised_bank(raw_bank, "atomic"), "d" * 40))
    assert store.status()["active"] == before
    assert not list(store.root.glob(".active-*.tmp"))
    assert not list(store.versions_dir.glob(".staging-*"))
    monkeypatch.setattr(updates.os, "replace", replace)
    assert FingerprintStore(store.data_dir).status()["active"] == before
    assert store.import_bundle(make_bundle(revised_bank(raw_bank, "atomic"), "d" * 40))["active"] != before


def test_parallel_store_instances_serialize_imports(store, raw_bank):
    other = FingerprintStore(store.data_dir)
    bundles = [make_bundle(revised_bank(raw_bank, f"parallel-{i}"), str(i + 1) * 40) for i in range(2)]
    old = store.snapshot()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(s.import_bundle, bundle) for s, bundle in zip((store, other), bundles)]
        results = [f.result(timeout=30) for f in futures]
    state = store.status()
    assert len(state["versions"]) == 3
    assert state["active"] in {r["active"] for r in results}
    assert Path(old["path"]).exists()
    assert not list(store.versions_dir.glob(".staging-*"))


def test_tampered_persisted_data_detected_even_with_cache(engine):
    snapshot = engine.snapshot()
    path = Path(snapshot["path"])
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="SHA256"):
        engine.classify(REFERENCE_OUTPUTS, snapshot)


def test_constructor_does_not_replace_corrupted_pointer(store):
    store.pointer.write_text('{"active":"../elsewhere","previous":null}', encoding="utf-8")
    with pytest.raises(ValueError):
        FingerprintStore(store.data_dir)
    assert "../elsewhere" in store.pointer.read_text(encoding="utf-8")


def test_no_network_is_used_by_engine_or_import(tmp_path, raw_bank, monkeypatch):
    forbidden = Mock(side_effect=AssertionError("no network permitted"))
    monkeypatch.setattr(updates, "_fetch", forbidden)
    engine = FingerprintEngine(tmp_path, mode_provider=lambda: {"engine": "modeltrace"})
    engine.classify(REFERENCE_OUTPUTS, engine.snapshot())
    engine.store.import_bundle(make_bundle(raw_bank))
    forbidden.assert_not_called()


def test_vendored_algorithm_is_original_fixed_commit():
    directory = BUNDLED_BANK.parent.parent
    provenance = json.loads((directory / "provenance.json").read_text(encoding="utf-8"))
    assert provenance["code_commit"] == CODE_COMMIT
    for name, record in provenance["files"].items():
        raw = (directory / name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == record.get("vendored_sha256", record.get("sha256"))
        if name == "fingerprint.py":
            raw = raw.replace(
                b"# Local packaging adjustment only; algorithm pinned to upstream 09a0ae5009d943aa6cb5dd3c914b83b7e70826ac.\nfrom . import v6_portable as vp",
                b"import v6_portable as vp",
            )
        blob = b"blob " + str(len(raw)).encode() + b"\0" + raw
        assert hashlib.sha1(blob).hexdigest() == record["upstream_git_blob_sha1"]


@pytest.mark.parametrize("kind", ["header", "stream", "encoding"])
def test_network_size_and_compression_boundaries(monkeypatch, kind):
    from io import BytesIO

    class Response(BytesIO):
        headers = {}

    response = Response(b"a" * 20)
    if kind == "header":
        response.headers = {"Content-Length": "999999"}
    elif kind == "encoding":
        response.headers = {"Content-Encoding": "gzip"}
    opener = Mock()
    opener.open.return_value = response
    monkeypatch.setattr(updates, "build_opener", Mock(return_value=opener))
    with pytest.raises(FingerprintUpdateError) as error:
        updates._fetch(f"{updates.CONTENTS_URL}?ref={CODE_COMMIT}", 10)
    assert error.value.code == ("response_format" if kind == "encoding" else "response_size")
    opener.open.assert_called_once()


def test_identical_remote_data_is_current_even_with_a_different_commit(store, raw_bank, monkeypatch):
    commit = "b" * 40
    metadata = {"type": "file", "path": updates.DATA_PATH, "encoding": "none", "content": "", "sha": updates._git_blob_sha(raw_bank), "size": len(raw_bank)}
    monkeypatch.setattr(updates, "_fetch", Mock(side_effect=[json.dumps([{"sha": commit}]).encode(), json.dumps(metadata).encode()]))
    result = asyncio.run(store.check())
    assert result["status"] == "current" and not result["available"] and result["commit"] == commit
    assert store.snapshot()["data_commit"] == BUNDLED_COMMIT


def test_delete_preserves_active_and_protected_versions(store, raw_bank):
    original = store.status()["active"]
    alternate = store.import_bundle(make_bundle(revised_bank(raw_bank), "b" * 40))["active"]
    with pytest.raises(FingerprintUpdateError) as error:
        store.delete(alternate)
    assert error.value.code == "active_version"
    with pytest.raises(FingerprintUpdateError) as error:
        store.delete(original, protected_versions={original})
    assert error.value.code == "protected_version"
    assert store.export_bundle(original) == make_bundle(raw_bank)
    state = store.delete(original)
    assert state["active"] == alternate
    assert [row["id"] for row in state["versions"]] == [alternate]
    assert json.loads(store.pointer.read_text())["previous"] is None


def test_update_error_reports_tls_and_rate_limit_without_raw_messages(store, monkeypatch):
    import ssl
    from urllib.error import HTTPError, URLError

    errors = [
        (URLError(ssl.SSLEOFError("internal diagnostic")), "tls_error"),
        (HTTPError(updates.COMMITS_URL, 403, "internal diagnostic", {"X-RateLimit-Remaining": "0"}, None), "github_rate_limit"),
    ]
    for error, code in errors:
        monkeypatch.setattr(updates, "_fetch", Mock(side_effect=error))
        check = asyncio.run(store.check())
        assert check["status"] == "error" and check["error_code"] == code
        assert "internal diagnostic" not in check["message"]


def test_network_cannot_redirect_to_untrusted_service():
    with pytest.raises(FingerprintUpdateError):
        updates._NoRedirect().redirect_request(None, None, 302, "redirect", {}, "http://127.0.0.1/admin")
    with pytest.raises(ValueError):
        updates._fetch("https://evil.example/data.json", 100)


def test_original_rejection_threshold_boundaries():
    from vendor.modeltrace.v6_portable import evaluate_selective_decision
    # Absolute floor, rival dominance, and unknown dominance each remain active.
    assert evaluate_selective_decision([0.60, 0.10], 0.30, ["a", "b"])["decision"] == "accept"
    assert evaluate_selective_decision([0.45, 0.25], 0.30, ["a", "b"])["reject_reason"] == "below_absolute_probability_floor"
    assert evaluate_selective_decision([0.48, 0.32], 0.20, ["a", "b"])["reject_reason"] == "insufficient_margin_over_rival"
    assert evaluate_selective_decision([0.46, 0.10], 0.44, ["a", "b"])["reject_reason"] == "outside_library_or_incompatible"

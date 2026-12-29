"""Dubias engine, data updates, tokenizer probe and multi-round merge. Mock transport only."""
import asyncio
import hashlib
import json
import math
import struct
from pathlib import Path

import pytest
from run_client import start_run

import app.dubias_store as ds
import app.fingerprint as fp
import vendor.dubias as dubias
from vendor.dubias import tokenizer as tok
from app.dubias_store import BUNDLED_DIR, DubiasStore, build_scorer, validate_bundle
from app.fingerprint import FingerprintEngine, fingerprint_summary, tokenizer_bank
from app.fingerprint_updates import FingerprintUpdateError

HERE = Path(__file__).resolve().parent
VENDOR = Path(dubias.__file__).resolve().parent
CONFORMANCE = json.loads((HERE / "dubias_conformance.json").read_text("utf-8"))
BUNDLE_RAW = (BUNDLED_DIR / "bundle.json").read_bytes()
DETECTOR_RAW = (BUNDLED_DIR / "shared_detector.bin").read_bytes()


def scorer():
    return build_scorer(json.loads(BUNDLE_RAW), DETECTOR_RAW)


def engine(tmp_path, mode="dubias", probe=False):
    return FingerprintEngine(tmp_path, mode_provider=lambda: {"engine": mode, "tokenizer_probe": probe})


# ----- vendored code and data

def test_vendored_files_match_provenance():
    provenance = json.loads((VENDOR / "provenance.json").read_text("utf-8"))
    assert provenance["code_commit"] == "103600fbfaab6fc03487810d52a11ab918a3ee0b"
    for name, entry in provenance["files"].items():
        assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == entry["vendored_sha256"], name
    assert (VENDOR / "LICENSE").read_text("utf-8").startswith("MIT License")


@pytest.mark.parametrize("case", CONFORMANCE["cases"], ids=lambda case: case["name"])
def test_upstream_conformance(case):
    """The upstream SDK conformance cases for this data build, reproduced exactly."""
    assert CONFORMANCE["data"]["built_at"] == json.loads(BUNDLE_RAW)["built_at"]
    got, expected = scorer().analyze(case["outputs"], case["strict"]), case["expected"]
    assert got["decision"] == expected["decision"] and got["prediction"] == expected["prediction"]
    assert [r["model"] for r in got["results"]] == [r["model"] for r in expected["results"]]
    for a, b in zip(got["results"], expected["results"]):
        assert math.isclose(a["score"], b["score"], rel_tol=1e-9, abs_tol=1e-9)
        assert (a["probability"] is None) == (b["probability"] is None)
        if a["probability"] is not None:
            assert math.isclose(a["probability"], b["probability"], rel_tol=1e-9, abs_tol=1e-12)


def test_challenges_follow_upstream_ranges():
    challenges = dubias.generate_challenges(3)
    assert len({c["expected_count"] for c in challenges}) == 3
    assert all(292 <= c["expected_count"] <= 332 and "355" in c["prompt"] for c in challenges)


# ----- store

def test_bundled_status_and_snapshot(tmp_path):
    store = DubiasStore(tmp_path)
    status = store.status()
    assert status["engine"] == "dubias" and len(status["coverage"]) == 90
    assert {f["name"] for f in status["families"]} >= {"GPT", "Claude", "Gemini", "DeepSeek", "Qwen"}
    snapshot = store.snapshot()
    assert snapshot["id"] == "db-" + hashlib.sha256(DETECTOR_RAW).hexdigest() == status["active"]
    assert status["versions"][0]["origin"] == "bundled"
    with pytest.raises(ValueError):
        store.scorer_for_snapshot({**snapshot, "sha256": "0" * 64})
    with pytest.raises(FingerprintUpdateError):
        store.delete(snapshot["id"])


def revised():
    """A second valid build: the same detector under a different build stamp (offsets unchanged)."""
    (length,) = struct.unpack_from("<I", DETECTOR_RAW, 0)
    header = DETECTOR_RAW[4:4 + length].decode("utf-8")
    old = json.loads(BUNDLE_RAW)["built_at"]
    new = old[:-2] + ("7" if old[-2] != "7" else "8") + "Z"
    assert header.count(old) >= 1 and len(new) == len(old)
    detector = DETECTOR_RAW[:4] + header.replace(old, new).encode("utf-8") + DETECTOR_RAW[4 + length:]
    bundle = json.loads(BUNDLE_RAW)
    bundle["built_at"] = new
    sha = hashlib.sha256(detector).hexdigest()
    bundle["files"]["shared_detector.bin"].update(sha256=sha, parts=[f"shared_detector.bin.{sha[:16]}.0.zst", f"shared_detector.bin.{sha[:16]}.1.zst"])
    return json.dumps(bundle).encode(), detector


def serve(monkeypatch, bundle_raw, detector, fail_first=False, tamper=False):
    import zstandard
    bundle = json.loads(bundle_raw)
    half = len(detector) // 2
    frames = [zstandard.ZstdCompressor().compress(detector[:half]), zstandard.ZstdCompressor().compress(detector[half:])]
    if tamper:
        frames[1] = zstandard.ZstdCompressor().compress(detector[half:-1] + b"\0")
    requested = []

    def fake_open(url, limit, *, headers, network=None, seconds=0):
        requested.append(url)
        if fail_first and url.startswith(ds.SOURCES[0]):
            raise ConnectionRefusedError
        name = url.rsplit("/", 1)[-1]
        if name == "bundle.json":
            return bundle_raw
        return frames[bundle["files"]["shared_detector.bin"]["parts"].index(name)]
    monkeypatch.setattr(ds, "_open", fake_open)
    return requested


def test_update_activate_rollback_and_delete(tmp_path, monkeypatch):
    store = DubiasStore(tmp_path)
    bundled = store.snapshot()["id"]
    raw, detector = revised()
    requested = serve(monkeypatch, raw, detector, fail_first=True)
    check = store.check()
    assert check["status"] == "available" and check["remote"]["models"] == 90
    status = store.update()
    new = "db-" + hashlib.sha256(detector).hexdigest()
    assert status["active"] == new and len(status["versions"]) == 2
    assert all(not url.startswith(ds.SOURCES[0]) for url in requested[1:] if "chunks/" in url)  # chunks from the working source
    snapshot = store.snapshot()
    assert store.scorer_for_snapshot(snapshot).analyze(CONFORMANCE["cases"][0]["outputs"], False)["prediction"] == "claude-haiku-4.5"
    assert store.check()["status"] == "current"
    with pytest.raises(FingerprintUpdateError):
        store.delete(new)  # active
    assert store.activate(bundled)["active"] == bundled
    with pytest.raises(FingerprintUpdateError):
        store.delete(new, protected_versions={new})
    assert [v["id"] for v in store.delete(new)["versions"]] == [bundled]


def test_bad_downloads_never_activate(tmp_path, monkeypatch):
    store = DubiasStore(tmp_path)
    before = store.snapshot()["id"]
    raw, detector = revised()
    serve(monkeypatch, raw, detector, tamper=True)
    with pytest.raises(FingerprintUpdateError) as error:
        store.update()
    assert error.value.code == "checksum"
    garbage = b"\x10\0\0\0" + b"{}" + b"\0" * 64
    bundle = json.loads(raw)
    sha = hashlib.sha256(garbage).hexdigest()
    bundle["files"]["shared_detector.bin"].update(sha256=sha, parts=[f"shared_detector.bin.{sha[:16]}.0.zst", f"shared_detector.bin.{sha[:16]}.1.zst"])
    serve(monkeypatch, json.dumps(bundle).encode(), garbage)
    with pytest.raises(FingerprintUpdateError) as error:
        store.update()
    assert error.value.code in {"self_test", "schema_incompatible"}
    assert store.snapshot()["id"] == before and len(store.status()["versions"]) == 1


@pytest.mark.parametrize("damage", [
    lambda b: b.update(schema="lmfpd-data-v2"),
    lambda b: b.update(detector_schema="shared-detector-v3"),
    lambda b: b["files"]["shared_detector.bin"].update(parts=["../../evil.zst"]),
    lambda b: b["files"]["shared_detector.bin"].update(sha256="xyz"),
    lambda b: b["models"].append(dict(b["models"][0])),
])
def test_bundle_validation(damage):
    bundle = json.loads(BUNDLE_RAW)
    damage(bundle)
    with pytest.raises(ValueError):
        validate_bundle(json.dumps(bundle).encode())


def test_network_errors_are_local_text(tmp_path, monkeypatch):
    def fail(url, limit, **kwargs):
        raise ConnectionRefusedError("secret upstream text")
    monkeypatch.setattr(ds, "_open", fail)
    result = DubiasStore(tmp_path).check()
    assert result["status"] == "error" and "secret" not in result["message"]


# ----- engine

def fixed_challenges(counts):
    def generate(count=3):
        return [{"id": f"probe-{i}", "expected_count": n, "prompt": f"请写 {n} 个 1–355 的整数"} for i, n in enumerate(counts)]
    return generate


def test_dubias_classify_matches_vendor(tmp_path, monkeypatch):
    case = next(c for c in CONFORMANCE["cases"] if c["name"] == "scored-claude-opus-4.8")
    monkeypatch.setattr(fp.dubias, "generate_challenges", fixed_challenges([300, 310, 320]))
    eng = engine(tmp_path)
    snapshot = eng.snapshot()
    assert snapshot["engine"] == "dubias" and [c["max_tokens"] for c in eng.challenges(snapshot)] == [8192] * 3
    texts = [o["text"] for o in case["outputs"]]
    result = eng.classify(texts, snapshot)
    vendor = scorer().analyze([{"text": t, "expected_count": n} for t, n in zip(texts, (300, 310, 320))], False)
    assert result["verdict"] == "ranked" and result["name"] == vendor["prediction_name"] == "claude-opus-4.8"
    assert result["family"] == "Claude" and math.isclose(result["probability"], vendor["probability"], rel_tol=1e-12)
    assert [c["id"] for c in result["candidates"]] == [r["model"] for r in vendor["results"][:10]]
    assert len(result["candidates"]) == 10 and result["reference_models"] == 90 and "不是身份证明" in result["reason"]
    partial = eng.classify([case["outputs"][0]["text"], "拒绝", ""], snapshot)
    assert partial["verdict"] == "partial" and partial["probability"] is None
    insufficient = eng.classify(["", "", ""], snapshot)
    assert insufficient["verdict"] == "insufficient" and insufficient["name"] is None
    ordered = ", ".join(str(n) for n in range(1, 301))
    not_model = eng.classify([ordered] * 3, snapshot)
    assert not_model["verdict"] == "not_model" and not_model["name"] is None
    assert eng.classify(["9" * 40000, "", ""], snapshot)["diagnostics"][0]["reason"] == "响应超过安全大小上限"


def test_both_engines_and_request_counts(tmp_path, monkeypatch):
    case = next(c for c in CONFORMANCE["cases"] if c["name"] == "scored-claude-sonnet-5")
    monkeypatch.setattr(fp.dubias, "generate_challenges", fixed_challenges([300, 310, 320]))
    eng = engine(tmp_path, "both", probe=True)
    snapshot = eng.snapshot()
    challenges = eng.challenges(snapshot)
    assert len(challenges) == 9 and len(eng.initial_challenges(snapshot)) == 6
    assert snapshot["id"].count("+") == 1 and snapshot["tokenizer_probe"] is True
    assert eng.requests_per_case() == 12 + 2 * fp.TOKENIZER_MAX_REQUESTS
    texts = [o["text"] for o in case["outputs"]]
    result = eng.classify(texts + texts, snapshot)
    assert result["engine"] == "both" and result["dubias"]["name"] == "claude-sonnet-5"
    assert result["modeltrace"]["engine"] == "modeltrace" and result["reason"].startswith("Dubias：")
    assert engine(tmp_path, "modeltrace").requests_per_case() == 6
    assert engine(tmp_path, "modeltrace").snapshot()["engine"] == "modeltrace"


def test_fingerprint_summary_merges_rounds():
    def row(name, probability, repeat, family="Claude"):
        return {"module": "fingerprint", "status": "observed", "model": "m", "case_id": "fingerprint.modeltrace", "repeat": repeat,
                "fingerprint": {"engine": "dubias", "verdict": "ranked", "name": name, "family": family, "probability": probability}}
    rows = [row("claude-opus-5", 0.9, 1), row("claude-opus-5", 0.7, 2), row("claude-opus-4.8", 0.6, 3),
            {"module": "fingerprint", "status": "observed", "model": "m", "case_id": "fingerprint.modeltrace",
             "fingerprint": {"engine": "dubias", "verdict": "not_model", "name": None}}]
    (summary,) = fingerprint_summary(rows)
    assert summary["rounds"] == 4 and summary["decided"] == 3 and summary["top"] == "claude-opus-5"
    assert summary["agree"] == 2 and summary["consistency"] == 0.5 and summary["family_agree"] == 3
    assert math.isclose(summary["mean_probability"], 0.8)
    assert fingerprint_summary(rows[:1]) == []


# ----- tokenizer probe

def simulated(class_id, hidden=17, drift=0):
    bank = tokenizer_bank()
    index = {p["id"]: j for j, p in enumerate(bank["probes"])}
    item = next(c for c in bank["classes"] if c["id"] == class_id)
    calls = []

    async def ask(prompt, label):
        calls.append(label)
        name = label.removeprefix("tokenizer-")
        if name == "baseline":
            return hidden + (drift if calls.count(label) > 1 else 0)
        assert prompt == tok.wrap(bank, bank["probes"][index[name]]["text"])
        return hidden + item["counts"][index[name]]
    return ask, calls


@pytest.mark.parametrize("class_id", ["o200k", "cl100k", "r50k"])
def test_tokenizer_probe_identifies_known_classes(class_id):
    ask, calls = simulated(class_id)
    run = asyncio.run(tok.probe(tokenizer_bank(), ask))
    assert run["verdict"]["kind"] == "exact" and run["verdict"]["top"]["id"] == class_id
    assert run["verdict"]["confidence"] >= 0.9 and run["error"] is None and not run["baseline_drift"]
    assert calls.count("tokenizer-baseline") == 2 and len(calls) <= tok.MAXIMUM_PROBES + 2


def test_tokenizer_claim_and_report(tmp_path):
    ask, _ = simulated("o200k", drift=2)
    report = asyncio.run(engine(tmp_path).probe_tokenizer(ask, "openai/gpt-5.5"))
    assert report["verdict"] == "exact" and report["top"]["id"] == "o200k" and report["baseline_drift"] is True
    assert report["claim"]["status"] == "consistent" and report["claim"]["first_party"] is True
    ask, _ = simulated("o200k")
    report = asyncio.run(engine(tmp_path).probe_tokenizer(ask, "claude-opus-5"))
    assert report["claim"]["status"] == "inconsistent" and report["claim"]["expected"] == []


def test_tokenizer_failure_keeps_partial_run():
    async def ask(prompt, label):
        if label != "tokenizer-baseline":
            raise ValueError("接口没有在用量（usage）里返回输入 token 数")
        return 10
    run = asyncio.run(tok.probe(tokenizer_bank(), ask))
    assert run["error"].startswith("接口没有") and run["verdict"] is None
    assert any(step["state"] == "failed" for step in run["steps"])


def test_tokenizer_bank_validation():
    bank = json.loads((BUNDLED_DIR / "tokenizer_bank.json").read_text("utf-8"))
    bank["classes"][0]["counts"] = bank["classes"][0]["counts"][:-1]
    with pytest.raises(tok.TokenizerBankError):
        tok.validate_bank(bank)
    bank = json.loads((BUNDLED_DIR / "tokenizer_bank.json").read_text("utf-8"))
    bank["api_models"][0]["pattern"] = "(unclosed"
    with pytest.raises(tok.TokenizerBankError):
        tok.validate_bank(bank)


# ----- gateway and end-to-end (mock transport only)

def _sse(name, data):
    return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()


def test_gateway_probe_payload_and_cache_usage():
    import httpx
    from app import gateway as api
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if body.get("messages") and request.url.path.endswith("/messages"):
            chunks = [_sse("message_start", {"type": "message_start", "message": {"usage": {"input_tokens": 3, "cache_creation_input_tokens": 5, "cache_read_input_tokens": 7}}}),
                      _sse("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "OK"}}),
                      _sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}, "usage": {"output_tokens": 1, "input_tokens": None}}),
                      _sse("message_stop", {"type": "message_stop"})]
        else:
            chunks = [b'data: {"choices":[{"index":0,"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\n',
                      b'data: {"choices":[],"usage":{"prompt_tokens":21,"completion_tokens":1}}\n\n', b"data: [DONE]\n\n"]
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b"".join(chunks))

    gateway = api.Gateway("http://127.0.0.1:8080")
    gateway._client = lambda: httpx.AsyncClient(base_url=gateway.base_url, transport=httpx.MockTransport(handler), follow_redirects=False, trust_env=False)
    messages = [{"role": "user", "content": "Reply with OK.\n<<<\n\n>>>"}]
    chat = asyncio.run(gateway.generate("sk-test-not-real", "m", "chat", messages, max_tokens=None))
    assert "max_tokens" not in bodies[-1] and bodies[-1]["stream_options"] == {"include_usage": True}
    assert chat["metrics"]["input_tokens"] == 21
    claude = asyncio.run(gateway.generate("sk-test-not-real", "m", "messages", messages, max_tokens=16))
    assert bodies[-1]["max_tokens"] == 16
    assert claude["metrics"]["input_tokens"] == 3
    assert claude["metrics"]["cache_creation_input_tokens"] == 5 and claude["metrics"]["cache_read_input_tokens"] == 7
    with pytest.raises(api.GatewayError):
        asyncio.run(gateway.generate("sk-test-not-real", "m", "messages", messages, max_tokens=None))


class ProbeGateway:
    """Input tokens follow the o200k class, so the tokenizer probe has a known answer."""

    def __init__(self):
        bank = tokenizer_bank()
        item = next(c for c in bank["classes"] if c["id"] == "o200k")
        self.counts = {tok.wrap(bank, p["text"]): item["counts"][j] for j, p in enumerate(bank["probes"])}
        self.baseline = tok.wrap(bank, "")
        self.calls = []

    async def models(self, key):
        return [{"id": "gpt-5.5"}]

    async def generate(self, **kwargs):
        prompt = kwargs["messages"][0]["content"]
        self.calls.append(kwargs.get("max_tokens"))
        if prompt == self.baseline or prompt in self.counts:
            tokens = 30 + (0 if prompt == self.baseline else self.counts[prompt])
            return {"text": "OK", "tool_calls": [], "finish_reason": "stop", "metrics": {"total_ms": 5, "input_tokens": tokens, "output_tokens": 1}}
        numbers = ", ".join(str((k * 151 + 17) % 355 + 1) for k in range(320))
        return {"text": numbers, "tool_calls": [], "finish_reason": "stop", "metrics": {"total_ms": 9, "input_tokens": 200, "output_tokens": 900}}


def test_run_with_tokenizer_probe_and_engine_settings(tmp_path):
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app
    gateway = ProbeGateway()
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings, gateway)) as client:
        headers = {"X-CSRF-Token": client.post("/api/vault/setup", json={"password": "local-test-password"}).json()["csrf"]}
        assert client.get("/api/settings").json()["fingerprint_engine"] == "dubias"
        assert client.patch("/api/settings", headers=headers, json={"fingerprint_engine": "everything"}).status_code == 422
        profile = client.post("/api/profiles", headers=headers, json={"name": "x", "base_url": "https://api.example.com/v1", "key": "sk-not-real"}).json()
        body = {"profile_id": profile["id"], "models": ["gpt-5.5"], "case_ids": ["fingerprint.modeltrace"]}
        preview = client.post("/api/runs/preview", headers=headers, json=body).json()
        assert preview["requests"] == 3 and preview["worst_requests"] == 6
        client.patch("/api/settings", headers=headers, json={"fingerprint_engine": "both", "tokenizer_probe": True})
        preview = client.post("/api/runs/preview", headers=headers, json=body).json()
        assert preview["requests"] == 6 + fp.TOKENIZER_MAX_REQUESTS and preview["worst_requests"] == 12 + 2 * fp.TOKENIZER_MAX_REQUESTS and any("分词器" in w for w in preview["warnings"])
        client.patch("/api/settings", headers=headers, json={"fingerprint_engine": "dubias"})
        rid = start_run(client, headers, body).json()["id"]
        client.get(f"/api/runs/{rid}/events")
        report = client.get(f"/api/runs/{rid}").json()
        assert report["fingerprint_engine"] == "dubias" and report["fingerprint_version"].startswith("db-")
        (result,) = report["results"]
        assert result["status"] == "observed" and result["fingerprint"]["engine"] == "dubias"
        tokenizer = result["fingerprint"]["tokenizer"]
        assert tokenizer["verdict"] == "exact" and tokenizer["top"]["id"] == "o200k"
        assert tokenizer["claim"]["status"] == "consistent" and tokenizer["requests"] == len(gateway.calls) - 3
        assert None in gateway.calls  # chat probes omit the output limit
        assert report["fingerprint_summary"] == []
        status = client.get("/api/fingerprints/dubias").json()
        assert status["active"] == report["fingerprint_version"] and status["versions"][0]["report_count"] == 1
        assert status["versions"][0]["can_delete"] is False

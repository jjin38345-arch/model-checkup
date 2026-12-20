import asyncio
import json
import random
import tempfile
from pathlib import Path

from app.catalog import get_case, load_catalog
from app.config import Settings
from app.main import create_app
from app.storage import utcnow
from app.gateway import GatewayError

TEMP = tempfile.TemporaryDirectory(prefix="model-bench-mock-")


def flatten(messages):
    pieces = []
    for message in messages:
        content = message.get("content", "")
        if isinstance(content, str):
            pieces.append(content)
        else:
            pieces.extend(p.get("text", "") for p in content if p.get("type") == "text")
    return "\n".join(pieces)


class MockGateway:
    def __init__(self):
        self.prompts = {}
        for case in load_catalog()["cases"]:
            for size in (4096, 8192):
                detail = get_case(case["id"], size)
                self.prompts[flatten(detail["messages"])] = detail

    async def models(self, key):
        if key == "sk-mock-rejected":
            raise GatewayError("auth")
        return [{"id": name} for name in ("mock-precise", "mock-variable", "mock-slow")]

    async def generate(self, key, model, protocol, messages, max_tokens=1024, tools=None, json_mode=False, timeout=None, reasoning_effort=None):
        await asyncio.sleep(8 if model == "mock-slow" else 0.08)
        if protocol == "messages" and json_mode:
            raise GatewayError("unsupported")
        prompt = flatten(messages)
        calls = []
        case = self.prompts.get(prompt)
        if case is None and "在画面右下角以可见文字显示校验码：" in prompt:
            original, _, _ = prompt.rpartition("\n\n在画面右下角以可见文字显示校验码：")
            case = self.prompts.get(original)
        if prompt.startswith("请评审所附绘图"):
            text = json.dumps({"score": 75, "reason": "模拟裁判：约束 35/50、可辨识性 25/30、布局 15/20，仅验证流程"}, ensure_ascii=False)
        elif messages[-1]["role"] == "tool":
            text = messages[-1]["content"]
        elif tools:
            arguments = {"prices": [2.5, 4], "quantities": [2, 3], "discount_percent": 0} if case and case["id"] == "compatibility.tools" else {"prices": [12.5, 3.75], "quantities": [3, 2], "discount_percent": 5}
            calls = [{"id": "mock-call-1", "name": "calculate_total", "arguments": arguments}]
            text = ""
        elif case and case["scorer"] == "html_anim":
            import re as _re
            _wm = _re.search(r"校验码：([A-Za-z0-9]{3,16})", prompt)
            _html = '```html\n<!DOCTYPE html><html><body><svg xmlns="http://www.w3.org/2000/svg" width="400" height="200"><circle cx="100" cy="150" r="30" fill="none" stroke="#11685f"><animateTransform attributeName="transform" type="rotate" from="0 100 150" to="360 100 150" dur="1s" repeatCount="indefinite"/></circle><text x="10" y="30">SIMULATION</text></svg></body></html>\n```'
            if _wm:
                _html = _html.replace("</body>", f'<p style="position:fixed;right:8px;bottom:8px">校验码 {_wm.group(1)}</p></body>')
            text = _html
        elif case and case["scorer"] == "svg_art":
            text = '模拟回答\n```svg\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 500"><defs><linearGradient id="sky"><stop offset="0" stop-color="#bde"/><stop offset="1" stop-color="#fff"/></linearGradient></defs><rect width="800" height="500" fill="url(#sky)"/><text x="40" y="60" font-size="28">21！SIMULATION</text></svg>\n```\n答案是 21：先取 9 颗圆形、12 颗五角星。'
        elif case and case["scorer"] == "svg":
            text = '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500" viewBox="0 0 800 500"><rect width="800" height="500" fill="#e7f6f3"/><circle cx="260" cy="350" r="65" fill="none" stroke="#11685f" stroke-width="8"/><circle cx="530" cy="350" r="65" fill="none" stroke="#11685f" stroke-width="8"/><path d="M260 350 L380 350 L335 245 Z M380 350 L485 245 L530 350" fill="none" stroke="#11685f" stroke-width="8"/><ellipse cx="410" cy="195" rx="70" ry="40" fill="white" stroke="#243633" stroke-width="3"/><circle cx="480" cy="130" r="30" fill="white"/><path d="M500 130 L575 145 L500 151" fill="#e6a855"/><circle cx="488" cy="124" r="4" fill="#243633"/><text x="35" y="50" font-size="24" fill="#11685f">SIMULATION / NOT A REAL MODEL SCORE</text></svg>'
        elif case and case["scorer"] in {"json", "json_set"}:
            text = json.dumps(case["expected"], ensure_ascii=False)
        elif case and case["expected"] is not None:
            text = str(case["expected"])
        elif "355" in prompt:
            rng = random.Random(187)
            text = ", ".join(str(rng.randint(1, 355)) for _ in range(325))
        else:
            text = "42"
        if model == "mock-variable" and case and case["module"] == "ability":
            text = "0"
        return {"text": text, "tool_calls": calls, "finish_reason": "tool_calls" if calls else "stop", "metrics": {"first_event_ms": 25, "first_text_ms": 45, "total_ms": 125, "input_tokens": 100, "output_tokens": 50, "tokens_per_second": 400}}


def seed_report_previews(storage):
    def item(case_id, module, status, score=None, **extra):
        return {"id": case_id, "model": "mock-reference", "case_id": case_id, "title": "模拟 · " + module, "module": module, "status": status, "score": score, "max_score": 100, "answer": "SIMULATION ONLY", "reason": "仅用于界面验收，不是真实模型测试", "metrics": {"first_text_ms": 300, "total_ms": 1200, "input_tokens": 100, "output_tokens": 20, "tokens_per_second": 16.7}, "attempts": [], "reviews": [], **extra}

    def save(run_id, results):
        storage.save_run({"id": run_id, "models": ["mock-reference"], "status": "completed", "created_at": utcnow(), "completed": len(results), "total": len(results), "fingerprint_version": "simulation-only", "pack_version": "simulation-only", "scoring_version": "rules-v1", "protocol": "chat", "config": {"profile_id": "simulation", "models": ["mock-reference"], "case_ids": [r["case_id"] for r in results], "repeats": 1, "max_output_tokens": 1024, "concurrency": 1, "context_size": 4096}, "results": results})

    for verdict in ("matched", "unknown", "insufficient"):
        data = {"verdict": verdict, "name": "mock-reference" if verdict == "matched" else None, "score": 0.85 if verdict == "matched" else None, "used_outputs": 0 if verdict == "insufficient" else 3, "reason": "模拟：参考库匹配" if verdict == "matched" else "模拟：未达到匹配阈值" if verdict == "unknown" else "模拟：有效整数不足", "diagnostics": [{"index": i, "name": f"sample-{i+1}", "accepted": verdict != "insufficient", "parsed_numbers": 320 if verdict != "insufficient" else 3, "minimum_numbers": 176, "expected_count": 320} for i in range(3)], "candidates": [] if verdict == "insufficient" else [{"name": "mock-reference", "score": 0.85, "engine_weight": 0.97 if verdict == "matched" else 0.4}, {"name": "mock-alternative", "score": 0.81, "engine_weight": 0.0001 if verdict == "matched" else 0.3}]}
        save("preview-" + verdict, [item("fingerprint.modeltrace", "fingerprint", "observed", fingerprint=data)])
    matched = storage.run("preview-matched")["results"][0]
    save("preview-overview", [item("objective-pass", "ability", "passed", 100), item("objective-fail", "ability", "failed", 0), matched, item("compatibility", "compatibility", "unsupported"), item("speed", "speed", "observed"), item("svg", "svg", "review", judge={"model": "mock-judge", "score": 75, "reason": "模拟裁判意见"}), item("vision", "vision", "passed", 100), item("coding", "coding", "error"), item("context", "context", "cancelled")])


def create_mock_app():
    settings = Settings(data_dir=Path(TEMP.name), allowed_hosts=["127.0.0.1", "localhost", "testserver", "modelbench-test.localhost"], allowed_origins=["http://modelbench-test.localhost:5173", "http://127.0.0.1:8789", "http://localhost:8789", "http://127.0.0.1:5173", "http://localhost:5173"])
    app = create_app(settings, MockGateway())
    seed_report_previews(app.state.storage)
    return app

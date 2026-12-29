"""离线重判与导出审计；禁止任何网关调用。"""
import csv
import io
import json

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


class ForbiddenGateway:
    def __init__(self):
        self.calls = 0

    async def generate(self, **kwargs):
        self.calls += 1
        raise AssertionError("离线重判不应调用网关")


def _item(identifier, scorer, status, answer, expected=None, reason="", module="ability"):
    snapshot = {"scorer": scorer, "expected": expected, "pack_version": "synthetic"}
    return {
        "id": identifier, "model": "mock-model", "case_id": identifier, "title": identifier,
        "module": module, "status": status, "score": 100 if status == "passed" else (0 if status == "failed" else None),
        "max_score": 100, "reason": reason, "answer": answer, "case_snapshot": snapshot,
        "metrics": {}, "attempts": [], "reviews": [],
    }


def _document():
    results = [
        _item("candy", "final_number", "failed", "答案是 29，后来核对后发现错误，更正为 21。", 21, "提取到的最终答案：29（标准答案 21）"),
        _item("json", "json", "passed", '{"x":1}', {"x": 1}, "完整答案与标准答案等价"),
        _item("number", "number", "failed", "2", 3, "完整答案与标准答案不匹配"),
        _item("request-error", "json", "error", "", {"x": 1}, "上游请求失败"),
        _item("cancelled", "json", "cancelled", "", {"x": 1}, "已取消"),
        _item("unsupported", "json", "unsupported", "", {"x": 1}, "不支持"),
        _item("svg", "svg", "review", "<svg/>", None, "人工评审", "svg"),
        _item("speed", "speed", "observed", "", None, "仅观测", "speed"),
        _item("fingerprint", "fingerprint", "observed", "样本", None, "仅观测", "fingerprint"),
        _item("truncated", "final_number", "failed", "答案：21", 21, "回答达到输出上限，不能按完整答案判分"),
    ]
    return {
        "id": "rescore-synthetic", "status": "completed", "created_at": "2026-01-01T00:00:00Z",
        "models": ["mock-model"], "total": len(results), "completed": len(results),
        "config": {"profile_id": "synthetic", "models": ["mock-model"], "case_ids": [], "repeats": 1, "max_output_tokens": 100, "concurrency": 1, "context_size": 4096},
        "results": results, "fingerprint_version": "synthetic", "pack_version": "synthetic", "scoring_version": "rules-v1", "protocol": "chat",
    }


def test_offline_rescore_preview_apply_repeat_export_and_zero_gateway(tmp_path):
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings)) as client:
        headers = {"X-CSRF-Token": client.post("/api/vault/setup", json={"password": "local-test-password"}).json()["csrf"]}
        storage = client.app.state.storage
        storage.save_run(_document())
        gateway = ForbiddenGateway()
        client.app.state.runner.gateway = gateway

        revision = storage.revision("rescore-synthetic")
        preview_response = client.get("/api/runs/rescore-synthetic/rescore-preview")
        assert preview_response.status_code == 200
        preview = preview_response.json()
        assert preview["revision"] == revision
        assert (preview["eligible"], preview["skipped"], preview["changed"], preview["scoring_version"]) == (3, 7, 1, "rules-v3")
        assert not preview.get("answer") and all("answer" not in item for item in preview["items"])
        assert storage.revision("rescore-synthetic") == revision
        assert "rescore_history" not in storage.run("rescore-synthetic")

        assert client.post("/api/runs/rescore-synthetic/rescore", headers=headers, json={"revision": revision + 1}).status_code == 409
        applied = client.post("/api/runs/rescore-synthetic/rescore", headers=headers, json={"revision": revision})
        assert applied.status_code == 200
        body = applied.json()
        assert (body["summary"]["eligible"], body["summary"]["skipped"], body["summary"]["changed"]) == (3, 7, 1)
        results = {item["id"]: item for item in body["run"]["results"]}
        assert results["candy"]["status"] == "passed" and results["candy"]["score"] == 100
        assert results["candy"]["last_rescore"]["previous"]["status"] == "failed"
        assert results["candy"]["rescore_history"][0]["source"] == "user"
        assert results["candy"]["scoring_version"] == "rules-v3"
        assert results["request-error"]["status"] == "error" and "last_rescore" not in results["request-error"]
        assert results["truncated"]["status"] == "failed" and "last_rescore" not in results["truncated"]
        assert results["svg"]["status"] == "review" and "last_rescore" not in results["svg"]
        assert gateway.calls == 0

        exported_json = client.get("/api/runs/rescore-synthetic/export/json")
        exported = exported_json.json()
        assert exported["rescored_at"] == body["summary"]["at"]
        assert exported["rescore_history"][0]["changed_ids"] == ["candy"]
        assert json.dumps(exported, ensure_ascii=False).find("offline_rescore") >= 0
        exported_csv = client.get("/api/runs/rescore-synthetic/export/csv").content.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(exported_csv)))
        assert rows[0][10:13] == ["评分规则", "重判时间", "重判来源"]
        candy_row = next(row for row in rows if row and row[1] == "candy")
        assert candy_row[10] == "rules-v3" and candy_row[12] == "user"
        # 跳过项保留原规则版本，不能被 CSV 误标成 rules-v3。
        svg_row = next(row for row in rows if row and row[1] == "svg")
        assert svg_row[10] == "rules-v1" and svg_row[11] == "" and svg_row[12] == ""
        error_row = next(row for row in rows if row and row[1] == "request-error")
        assert error_row[10] == "rules-v1"

        second_preview = client.get("/api/runs/rescore-synthetic/rescore-preview").json()
        assert second_preview["changed"] == 0
        second = client.post("/api/runs/rescore-synthetic/rescore?view=receipt", headers=headers, json={"revision": second_preview["revision"]})
        assert "run" not in second.json() and "answer" not in second.text
        assert second.status_code == 200 and second.json()["summary"]["changed"] == 0
        repeated = client.get("/api/runs/rescore-synthetic").json()
        candy = next(item for item in repeated["results"] if item["id"] == "candy")
        assert len(candy["rescore_history"]) == 2 and len(repeated["rescore_history"]) == 2
        assert gateway.calls == 0

        running = storage.run("rescore-synthetic")
        running["status"] = "running"
        storage.save_run(running)
        assert client.get("/api/runs/rescore-synthetic/rescore-preview").status_code == 409
        assert gateway.calls == 0


def test_rescore_rejects_report_without_objective_items(tmp_path):
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings)) as client:
        headers = {"X-CSRF-Token": client.post("/api/vault/setup", json={"password": "local-test-password"}).json()["csrf"]}
        document = _document()
        document["results"] = [_item("svg", "svg", "review", "<svg/>", None, "人工评审", "svg")]
        document["total"] = document["completed"] = 1
        client.app.state.storage.save_run(document)
        preview = client.get("/api/runs/rescore-synthetic/rescore-preview").json()
        assert preview["eligible"] == 0 and preview["skipped"] == 1
        assert client.post("/api/runs/rescore-synthetic/rescore", headers=headers, json={"revision": preview["revision"]}).status_code == 400

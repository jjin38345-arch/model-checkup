"""服务端历史分页、搜索和跨页 ID 选择；全部使用合成报告。"""
import time

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _document(index, large=False):
    statuses = ["completed", "completed", "running", "cancelled", "interrupted"]
    status = statuses[index % len(statuses)]
    run_id = f"{index + 1:024x}"
    document = {
        "id": run_id,
        "status": status,
        "created_at": f"2026-01-01T00:{index // 60:02d}:{index % 60:02d}+00:00",
        "models": [f"model-{index % 7}"] + (["needle-model"] if index == 136 else []),
        "total": 2,
        "completed": 0 if status in {"queued", "running"} else 2,
        "profile_name": "旧密钥" if index % 2 else "合成连接",
        "protocol": "chat",
        "fingerprint_version": "fp-even" if index % 2 == 0 else "fp-odd",
        "config": {"profile_id": "missing-profile"},
        "results": [],
    }
    if large:
        # 长回答、长题目快照与多次尝试只应出现在详情，不应进入列表响应。
        document["results"] = [{
            "id": f"large-{index}", "model": document["models"][0], "status": "passed",
            "answer": "回答" * 50000,
            "case_snapshot": {"messages": [{"role": "user", "content": "题面" * 20000}]},
            "attempts": [{"answer": "尝试" * 2000} for _ in range(12)],
        }]
    return document


def test_history_pagination_filter_ids_size_and_interrupt(tmp_path):
    settings = Settings(data_dir=tmp_path, allowed_hosts=["testserver"], allowed_origins=["http://testserver"], dist_dir=tmp_path / "dist")
    with TestClient(create_app(settings)) as client:
        client.post("/api/vault/setup", json={"password": "local-test-password"})
        storage = client.app.state.storage
        for index in range(205):
            storage.save_run(_document(index, large=index in {3, 137, 204}))

        started = time.perf_counter()
        response = client.get("/api/runs?limit=25&offset=0")
        elapsed = time.perf_counter() - started
        assert response.status_code == 200 and elapsed < 5
        assert len(response.content) < 30000
        page = response.json()
        assert page["total"] == page["overall_total"] == 205
        assert page["live_total"] == 41
        assert page["limit"] == 25 and page["offset"] == 0 and len(page["items"]) == 25
        assert page["items"][0]["id"] == f"{205:024x}"
        assert all(set(row) == {"id", "status", "created_at", "models", "total", "completed", "profile_name", "profile_exists", "protocol", "result_counts"} for row in page["items"])
        assert page["items"][0]["result_counts"] == {"passed": 1}
        assert b"\xe5\x9b\x9e\xe7\xad\x94" not in response.content and b"case_snapshot" not in response.content

        last = client.get("/api/runs?limit=25&offset=200").json()
        assert len(last["items"]) == 5 and last["total"] == 205
        completed = client.get("/api/runs?limit=100&status=completed").json()
        assert completed["total"] == 82 and completed["overall_total"] == 205
        assert all(row["status"] == "completed" for row in completed["items"])

        needle = client.get("/api/runs?limit=25&q=needle-model").json()
        assert needle["total"] == 1 and needle["items"][0]["id"] == f"{137:024x}"
        assert client.get("/api/runs?limit=25&q=%E6%97%A7%E5%AF%86%E9%92%A5").json()["total"] == 102
        assert client.get("/api/runs?limit=25&q=%25").json()["total"] == 0
        assert client.get("/api/runs?limit=0").status_code == 422
        assert client.get("/api/runs?limit=101").status_code == 422
        assert client.get("/api/runs?limit=25&offset=-1").status_code == 422

        ids = client.get("/api/runs/ids").json()
        assert ids["total"] == 205 and len(ids["ids"]) == 205 and ids["ids"][-1] == f"{1:024x}"
        filtered = client.get("/api/runs/ids?status=completed").json()
        assert filtered["total"] == 82 and len(filtered["ids"]) == 82
        selectable = client.get("/api/runs/ids?exclude_live=true").json()
        assert selectable["total"] == 164 and all(storage.run(run_id)["status"] not in {"queued", "running"} for run_id in selectable["ids"])
        assert storage.fingerprint_references() == {"fp-even": 103, "fp-odd": 102}

        # 删除筛选结果中的老报告不受当前页或旧 200 条上限影响。
        old_id = f"{137:024x}"
        headers = {"X-CSRF-Token": client.get("/api/session").json()["csrf"]}
        deleted = client.post("/api/runs/delete", headers=headers, json={"ids": [old_id]}).json()
        assert deleted["deleted"] == [old_id]
        assert client.get("/api/runs?limit=25&q=needle-model").json()["total"] == 0
        assert client.get("/api/runs?limit=1").json()["overall_total"] == 204

        # 启动恢复处理所有在途记录，包括第 200 条之前的运行记录。
        storage.interrupt_runs()
        assert client.get("/api/runs?limit=1").json()["live_total"] == 0
        assert storage.run(f"{3:024x}")["status"] == "interrupted"

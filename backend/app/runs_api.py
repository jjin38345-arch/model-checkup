"""运行、摘要、证据和制品路由；业务编排与持久化分别由 Runner、Storage 负责。"""
import asyncio
import csv
import io
import json
import re
from typing import Literal

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from .fingerprint import fingerprint_summary
from .launch_guard import LaunchGuard
from .outcomes import annotate
from .rescore import apply_rescore, rescore_preview
from .runner import RunConfig
from .storage import utcnow


class ReviewBody(BaseModel):
    score: float = Field(ge=0, le=100, allow_inf_nan=False)
    note: str = Field(default="", max_length=2000)


class RescoreBody(BaseModel):
    revision: int = Field(strict=True, ge=1)


class RerunBody(BaseModel):
    revision: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")


class DeleteRunsBody(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)

    @field_validator("ids")
    @classmethod
    def check_ids(cls, value):
        if any(not re.fullmatch(r"[0-9a-f]{24}", item) for item in value):
            raise ValueError("记录 ID 不合法")
        return value


RunState = Literal["queued", "running", "completed", "cancelled", "interrupted", "failed"]
Outcome = Literal["passed", "failed", "review", "reviewed", "unsupported", "cancelled", "observed", "error", "truncated"]


def present_result(run_id, item, *, summary=False):
    html = bool(item.get("artifact_html") or item.get("has_html"))
    svg = bool(item.get("artifact_svg") or item.get("has_svg"))
    result = {k: v for k, v in item.items() if k not in {"artifact_svg", "artifact_html", "has_html", "has_svg"}}
    if not summary or not result.get("display_status"):
        result = annotate(result)
    if html and item.get("watermark_code") and "watermark_text_found" not in item:
        # 旧版只匹配源码；仅修正展示提示，不重判或改写历史记录。
        code = item["watermark_code"]
        reason = item.get("reason") or ""
        for legacy in (f"校验码 {code} 已出现在作品中 ✓", f"未找到校验码 {code} ✗"):
            reason = reason.replace(legacy, f"校验码 {code}：旧版仅检查源码，请在画面右下角人工核对")
        result["reason"] = reason
    result["detail_loaded"] = not summary
    if svg or html:
        ext = 'svg' if svg else 'html'
        result["artifact_url"] = f"/api/runs/{run_id}/results/{item['id']}/artifact.{ext}"
    return result


def present_run(run, *, summary=False):
    document = dict(run)
    document["results"] = [present_result(run["id"], r, summary=summary) for r in run.get("results", [])]
    if not run.get("delta"):
        document["fingerprint_summary"] = fingerprint_summary(run["results"])
    return document


def register_runs(app, storage, runner, session, check_session, maintenance, vault, cookie_name):
    launches = LaunchGuard(runner.pin_snapshot)

    def get_run(run_id):
        run = storage.run(run_id)
        if not run:
            raise HTTPException(404, "测试记录不存在")
        return run

    def require_rescore_idle(run_id, run):
        if run_id in runner.tasks or run.get("status") in {"queued", "running"}:
            raise HTTPException(409, "运行中或排队中的报告不能重判或评分，请先完成或取消测试")

    def get_result(run_id, result_id):
        item = next((r for r in get_run(run_id)["results"] if r["id"] == result_id), None)
        if not item:
            raise HTTPException(404, "题目记录不存在或已经补测，请刷新报告。")
        return item

    @app.post("/api/runs/preview")
    async def preview(body: RunConfig, current=Depends(session)):
        return runner.preview(body)

    @app.post("/api/runs")
    async def start_run(body: RunConfig, request: Request, current=Depends(session)):
        async with maintenance:
            check_session(current)
            return launches.submit(
                request, current, revision=request.headers.get("x-preview-revision"),
                payload=body.model_dump(mode="json"), estimate=lambda: runner.preview(body),
                start=lambda: {"id": runner.create(body, current)},
            )

    @app.get("/api/runs")
    async def list_runs(
        limit: int | None = Query(default=None, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        status: RunState | None = None,
        q: str | None = Query(default=None, max_length=200),
        case_id: str | None = Query(default=None, min_length=1, max_length=200),
        outcome: Outcome | None = None,
        current=Depends(session),
    ):
        # 指定分页/筛选参数时只提取摘要；无参数响应保留给旧版内部调用与兼容测试。
        if any(x is not None for x in (limit, status, q, case_id, outcome)) or offset:
            query = q.strip() if q and q.strip() else None
            return storage.run_page(limit or 25, offset, status, query, case_id=case_id, outcome=outcome)
        return storage.recent_runs()

    @app.get("/api/runs/ids")
    async def list_run_ids(
        status: RunState | None = None,
        q: str | None = Query(default=None, max_length=200),
        case_id: str | None = Query(default=None, min_length=1, max_length=200),
        outcome: Outcome | None = None,
        exclude_live: bool = False,
        current=Depends(session),
    ):
        query = q.strip() if q and q.strip() else None
        ids = storage.run_ids(status, query, exclude_live, case_id=case_id, outcome=outcome)
        return {"ids": ids, "total": len(ids)}

    @app.post("/api/runs/delete")
    async def delete_runs(body: DeleteRunsBody, current=Depends(session)):
        """批量删除记录；排队或运行中的记录跳过，不会中断任务。"""
        async with maintenance:
            check_session(current)
            deleted, skipped = [], []
            for run_id in dict.fromkeys(body.ids):
                run = storage.run_state(run_id)
                if not run:
                    continue
                if run_id in runner.tasks or run["status"] in {"queued", "running"}:
                    skipped.append(run_id)
                    continue
                storage.delete_run(run_id)
                deleted.append(run_id)
        return {"deleted": deleted, "skipped": skipped}

    @app.get("/api/runs/{run_id}")
    async def run_detail(run_id: str, view: Literal["full", "summary"] = "full",
                         since: int | None = Query(default=None, ge=0, le=2**63-1), current=Depends(session)):
        if view == "full":
            return present_run(get_run(run_id))
        data = storage.run_summary(run_id, since)
        if data is None:
            raise HTTPException(404, "测试记录不存在")
        result = present_run(data, summary=True)
        if data.get("delta") and any(r["module"] == "fingerprint" for r in data["results"]):
            result["fingerprint_summary"] = fingerprint_summary(storage.run_summary(run_id)["results"])
        phase = runner.phases.get(run_id)
        if phase:
            result["phase"] = phase
        return result

    @app.get("/api/runs/{run_id}/results/{result_id}")
    async def result_detail(run_id: str, result_id: str, current=Depends(session)):
        return present_result(run_id, get_result(run_id, result_id))

    @app.delete("/api/runs/{run_id}", status_code=204)
    async def delete_run(run_id: str, current=Depends(session)):
        async with maintenance:
            check_session(current)
            run = get_run(run_id)
            if run_id in runner.tasks or run["status"] in {"queued", "running"}:
                raise HTTPException(409, "请先完成或取消该测试，再删除记录")
            storage.delete_run(run_id)
        return Response(status_code=204)

    @app.post("/api/runs/{run_id}/retry-preview")
    async def preview_retry(run_id: str, current=Depends(session)):
        get_run(run_id)
        return runner.retry_preview(run_id, current)

    @app.post("/api/runs/{run_id}/retry", status_code=202)
    async def retry_run(run_id: str, request: Request, current=Depends(session)):
        async with maintenance:
            check_session(current)
            get_run(run_id)
            return launches.submit(
                request, current, revision=request.headers.get("x-preview-revision"), payload={},
                estimate=lambda: runner.retry_preview(run_id, current),
                start=lambda: runner.retry(run_id, current),
            )

    @app.post("/api/runs/{run_id}/rerun", status_code=202)
    async def rerun_run(run_id: str, body: RerunBody, request: Request, current=Depends(session)):
        """按原配置重跑全部模型与题目，作为一条独立的新记录。"""
        async with maintenance:
            check_session(current)
            get_run(run_id)
            return launches.submit(
                request, current, revision=body.revision, payload={},
                estimate=lambda: runner.rerun_preview(run_id, current),
                start=lambda: {"id": runner.rerun(run_id, current, body.revision)},
            )

    @app.get("/api/runs/{run_id}/rerun-preview")
    async def rerun_preview(run_id: str, current=Depends(session)):
        get_run(run_id)
        check_session(current)
        return runner.rerun_preview(run_id, current)

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel(run_id: str, view: Literal["full", "receipt"] = "full", current=Depends(session)):
        if not storage.run_state(run_id):
            raise HTTPException(404, "测试记录不存在")
        run = await runner.cancel(run_id)
        return Response(status_code=204) if view == "receipt" else present_run(run)

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str, request: Request, current=Depends(session)):
        if not storage.run_state(run_id):
            raise HTTPException(404, "测试记录不存在")

        async def generate():
            revision, phase = -1, ""
            while not await request.is_disconnected():
                if not vault.is_active(current) or vault.get_session(request.cookies.get(cookie_name)) is not current:
                    yield 'data: {"type":"done"}\n\n'
                    return
                state = storage.run_state(run_id)
                if not state:
                    yield 'data: {"type":"done"}\n\n'
                    return
                latest = state["revision"]
                stage = runner.phases.get(run_id, "")
                if latest != revision or stage != phase:
                    finished = state["status"] not in {"running", "queued"}
                    kind = "done" if finished else "update" if latest != revision else "phase"
                    revision, phase = latest, stage
                    data = {"type": kind, "revision": revision, "phase": phase}
                    yield f"id: {revision}\ndata: {json.dumps(data)}\n\n"
                    if finished:
                        return
                await asyncio.sleep(0.5)
        return StreamingResponse(generate(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.get("/api/runs/{run_id}/rescore-preview")
    async def rescore_run_preview(run_id: str, current=Depends(session)):
        async with maintenance:
            check_session(current)
            run = get_run(run_id)
            require_rescore_idle(run_id, run)
            result = rescore_preview(run)
            result["revision"] = storage.revision(run_id)
            return result

    @app.post("/api/runs/{run_id}/rescore")
    async def rescore_run(run_id: str, body: RescoreBody, view: Literal["full", "receipt"] = "full", current=Depends(session)):
        async with maintenance:
            check_session(current)
            run = get_run(run_id)
            require_rescore_idle(run_id, run)
            if body.revision != storage.revision(run_id):
                raise HTTPException(409, "报告在预览后已变化，请重新预览再重判")
            updated, summary = apply_rescore(run)
            if not summary["eligible"]:
                raise HTTPException(400, "这份报告没有支持离线重判的客观题")
            storage.save_run(updated)
            if view == "receipt":
                return {"summary": summary}
            return {"run": present_run(updated), "summary": summary}

    @app.post("/api/runs/{run_id}/results/{result_id}/review")
    async def review(run_id: str, result_id: str, body: ReviewBody, view: Literal["full", "receipt"] = "full", current=Depends(session)):
        async with maintenance:
            check_session(current)
            run = get_run(run_id)
            require_rescore_idle(run_id, run)
            result = next((r for r in run["results"] if r["id"] == result_id), None)
            if result is None:
                raise HTTPException(404, "题目记录不存在")
            if result["module"] != "svg" or not (result.get("artifact_svg") or result.get("artifact_html")):
                raise HTTPException(400, "此结果不支持主观作品评分")
            result.setdefault("reviews", []).append({"score": body.score, "note": body.note, "created_at": utcnow(), "source": "human"})
            result["score"] = body.score
            result["score_source"] = "human"
            result["status"] = "review"
            storage.save_run(run)
            return Response(status_code=204) if view == "receipt" else present_run(run)

    @app.get("/api/runs/{run_id}/results/{result_id}/artifact.svg")
    async def artifact(run_id: str, result_id: str, current=Depends(session)):
        result = get_result(run_id, result_id)
        if not result or not result.get("artifact_svg"):
            raise HTTPException(404, "作品不存在")
        return Response(result["artifact_svg"], media_type="image/svg+xml", headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox", "Content-Disposition": 'inline; filename="artwork.svg"'})

    @app.get("/api/runs/{run_id}/results/{result_id}/artifact.html")
    async def artifact_html(run_id: str, result_id: str, current=Depends(session)):
        result = get_result(run_id, result_id)
        if not result or not result.get("artifact_html"):
            raise HTTPException(404, "作品不存在")
        # 模型写的网页：只在 sandbox 里运行脚本（不同源、读不到 Cookie），并禁止一切联网和表单。
        policy = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
                  "font-src data:; media-src data: blob:; connect-src 'none'; form-action 'none'; base-uri 'none'; sandbox allow-scripts")
        # 注入一小段脚本，把页面实际高度告诉报告页，让预览框自动撑开到能完整展示。
        # 只在内容超出可视区域时才请求加高：很多页面用 100vh 撑满窗口，按 scrollHeight 直接放大会越撑越高。
        reporter = ("<script>(function(){function s(){var d=document.documentElement,b=document.body;"
                    "parent.postMessage({modelcheckupHeight:Math.max(d.scrollHeight,b?b.scrollHeight:0),"
                    "modelcheckupViewport:innerHeight},'*')}"
                    "addEventListener('load',s);setTimeout(s,300);setTimeout(s,1500);"
                    "if(window.ResizeObserver)new ResizeObserver(s).observe(document.documentElement)})();</script>")
        html = result["artifact_html"]
        index = html.lower().rfind("</body>")
        html = html[:index] + reporter + html[index:] if index >= 0 else html + reporter
        return Response(html, media_type="text/html; charset=utf-8",
                        headers={"Content-Security-Policy": policy, "Content-Disposition": 'inline; filename="animation.html"'})

    @app.get("/api/runs/{run_id}/export/{format}")
    async def export(run_id: str, format: Literal["json", "csv"], current=Depends(session)):
        run = present_run(get_run(run_id))
        if format == "json":
            content, media = json.dumps(run, ensure_ascii=False, indent=2), "application/json"
        else:
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(["模型", "题目", "模块", "状态", "评分", "理由", "回答", "总耗时毫秒", "输入tokens", "输出tokens",
                             "评分规则", "重判时间", "重判来源", "展示状态", "请求输出上限", "结束标志", "结束详情", "推理tokens"])
            for result in run["results"]:
                last = result.get("last_rescore") or {}
                metrics = result.get("metrics") or {}
                values = [
                    result.get(k) for k in ("model", "title", "module", "status", "score", "reason", "answer")
                ] + [
                    metrics.get("total_ms"), metrics.get("input_tokens"), metrics.get("output_tokens"),
                    result.get("scoring_version") or run.get("scoring_version"), last.get("at"), last.get("source"),
                    result["display_status"], result.get("output_limit"), result.get("finish_reason"),
                    result.get("finish_detail"), metrics.get("reasoning_tokens"),
                ]
                writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else v for v in values])
            content, media = "\ufeff" + output.getvalue(), "text/csv; charset=utf-8"
        return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="model-bench-{run_id}.{format}"'})

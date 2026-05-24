import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from loguru import logger

from app.agents.graph import analysis_graph, design_graph
from app.agents.state import AgentState
from app.db import crud
from app.db.session import get_db
from app.schemas.task_schema import TaskCreate, TaskResponse, TaskStatus
from app.tools import registry

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

_tasks: dict[str, dict] = {}
_background_tasks: dict[str, asyncio.Task] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _initial_state(task_id: str, task_data: dict, extra: dict | None = None) -> AgentState:
    state: AgentState = {
        "task_id": task_id,
        "analysis_mode": task_data["analysis_mode"],
        "target_product": task_data["target_product"],
        "competitors": task_data["competitors"],
        "industry": task_data.get("industry", ""),
        "analysis_goal": task_data.get("analysis_goal", ""),
        "need_survey": task_data.get("need_survey", False),
        "need_interview": task_data.get("need_interview", False),
        "input_mode": task_data.get("input_mode", "name_with_urls"),
        "source_urls": task_data.get("source_urls", []),
        "manual_urls": task_data.get("manual_urls", []),
        "collection_plan": {},
        "survey_questions": [],
        "interview_guide": [],
        "survey_qa_result": {},
        "interview_qa_result": {},
        "uploaded_documents": [],
        "evidences": [],
        "knowledge_base": {},
        "claims": [],
        "report": "",
        "qa_result": {},
        "current_agent": "",
        "iterations": 0,
        "max_iterations": 3,
        "survey_iterations": 0,
        "interview_iterations": 0,
        "events": [],
        "status": "running",
        "error": "",
    }
    if extra:
        state.update(extra)
    return state


HANDOFF_TARGETS = {
    "planner": "survey",
    "survey": "survey_qa",
    "survey_qa": "interview",
    "interview": "interview_qa",
    "interview_qa": "user_upload",
    "information_collection": "evidence_builder",
    "evidence_builder": "structurer",
    "structurer": "analyst",
    "analyst": "writer",
    "writer": "qa",
    "qa": "final_report",
    "orchestrator": "planner",
}


async def _run_graph_with_live_events(graph, initial_state: AgentState, task_id: str) -> dict:
    """Run a LangGraph graph and expose node events while it is still running."""
    latest_state: dict = dict(initial_state)
    sent_count = 0
    _tasks.setdefault(task_id, {"events": [], "done": False})
    _tasks[task_id].setdefault("events", [])

    async for snapshot in graph.astream(initial_state, stream_mode="values"):
        latest_state = dict(snapshot)
        events = latest_state.get("events", [])
        if len(events) > sent_count:
            new_events = events[sent_count:]
            _tasks[task_id]["events"].extend(new_events)
            sent_count = len(events)

    return latest_state


def _persist_final_state(
    db: Session,
    task_id: str,
    task_data: dict,
    final_state: dict,
    status: str,
    persist_evidences: bool = True,
) -> None:
    project_id = task_data.get("project_id", "default_project")
    crud.update_task_status(db, task_id, status)

    report_content = final_state.get("report", "")
    if report_content:
        crud.create_report(db, {
            "task_id": task_id,
            "analysis_mode": task_data["analysis_mode"],
            "version": crud.next_report_version(db, task_id),
            "markdown_content": report_content,
            "qa_score": final_state.get("qa_result", {}).get("score", 0.0),
            "status": status,
        })

    for event in final_state.get("events", []):
        agent_name = event.get("agent", "unknown")
        if agent_name and agent_name != "system":
            tool_trace = event.get("tool_trace", {}) if isinstance(event.get("tool_trace", {}), dict) else {}
            crud.create_agent_run(db, {
                "task_id": task_id,
                "agent_name": agent_name,
                "analysis_mode": task_data["analysis_mode"],
                "input_json": json.dumps({
                    "task_id": task_id,
                    "system_prompt": tool_trace.get("system_prompt", ""),
                    "user_prompt": tool_trace.get("user_prompt", ""),
                }, ensure_ascii=False),
                "output_json": json.dumps(event, ensure_ascii=False),
                "prompt": tool_trace.get("system_prompt", ""),
                "status": "success" if event.get("type") != "error" else "failed",
                "token_input": tool_trace.get("token_input", 0),
                "token_output": tool_trace.get("token_output", 0),
                "latency_ms": tool_trace.get("latency_ms", 0),
                "error_message": tool_trace.get("error", ""),
            })
            crud.create_agent_message(db, {
                "project_id": project_id,
                "task_id": task_id,
                "from_agent": agent_name,
                "to_agent": HANDOFF_TARGETS.get(agent_name, ""),
                "message_type": event.get("type", "event"),
                "payload": {
                    "content": event.get("content", ""),
                    "event": event,
                },
            })

    if persist_evidences:
        for ev in final_state.get("evidences", []):
            ev["task_id"] = task_id
            crud.create_evidence(db, ev)

    for claim in final_state.get("claims", []):
        claim["task_id"] = task_id
        crud.create_claim(db, claim)

    plan = final_state.get("collection_plan", {})
    if isinstance(plan, dict) and plan.get("research_plan"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "research_plan",
            "content": plan.get("research_plan", {}),
            "evidence_ids": [],
        })

    if final_state.get("survey_questions"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "survey_questions",
            "content": {
                "questions": final_state.get("survey_questions", []),
                "qa": final_state.get("survey_qa_result", {}),
            },
            "evidence_ids": ["survey_design_001"],
        })

    if final_state.get("interview_guide"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "interview_guide",
            "content": {
                "guide": final_state.get("interview_guide", []),
                "qa": final_state.get("interview_qa_result", {}),
            },
            "evidence_ids": ["interview_design_001"],
        })

    knowledge_base = final_state.get("knowledge_base", {})
    for knowledge_type, items in knowledge_base.items():
        if isinstance(items, list):
            for item in items:
                crud.create_knowledge_item(db, {
                    "task_id": task_id,
                    "competitor": item.get("competitor", ""),
                    "knowledge_type": knowledge_type,
                    "content": item,
                    "evidence_ids": item.get("evidence_ids", []),
                })
        elif isinstance(items, dict):
            crud.create_knowledge_item(db, {
                "task_id": task_id,
                "competitor": task_data["target_product"],
                "knowledge_type": knowledge_type,
                "content": items,
                "evidence_ids": items.get("evidence_ids", []),
            })

    qa_result = final_state.get("qa_result", {})
    if qa_result:
        latest_report = crud.get_latest_report(db, task_id)
        crud.create_qa_result(db, {
            "task_id": task_id,
            "report_id": latest_report.id if latest_report else "",
            "passed": qa_result.get("passed", False),
            "score": qa_result.get("score", 0.0),
            "issues": qa_result.get("issues", []),
            "next_node": qa_result.get("next_node", ""),
        })


def _run_design_sync(task_id: str, task_data: dict) -> None:
    from app.db.session import SessionLocal

    _tasks[task_id]["status"] = "running"
    logger.info(f"Task {task_id}: design graph started")

    try:
        import asyncio as _asyncio
        final_state = _asyncio.run(_run_graph_with_live_events(design_graph, _initial_state(task_id, task_data), task_id))
        status = "waiting_upload"

        db = SessionLocal()
        try:
            _persist_final_state(db, task_id, task_data, final_state, status)
            db.commit()
            logger.info(f"Task {task_id}: design persisted successfully")
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        _tasks[task_id].update({
            "status": status,
            "final_output": final_state.get("report", ""),
            "events": _tasks[task_id].get("events", final_state.get("events", [])),
            "qa_result": final_state.get("qa_result", {}),
            "done": True,
        })

    except Exception as exc:
        logger.exception(f"Task {task_id} failed: {exc}")
        _tasks[task_id].update({
            "status": "failed",
            "error": str(exc),
            "events": _tasks[task_id].get("events", []) + [
                {
                    "agent": "system",
                    "type": "error",
                    "content": f"Task failed: {exc}",
                    "timestamp": _now(),
                }
            ],
            "done": True,
        })


@router.post("", response_model=TaskResponse)
async def create_task(request: TaskCreate, db: Session = Depends(get_db)):
    task_id = uuid.uuid4().hex[:12]
    created_at = _now()

    task_data = request.model_dump(mode="json")
    if not crud.get_project(db, task_data.get("project_id", "default_project")):
        crud.get_or_create_default_project(db)
        task_data["project_id"] = "default_project"
    crud.create_task(db, {
        **task_data,
        "id": task_id,
        "status": "pending",
    })
    db.commit()
    logger.info(f"Task {task_id}: saved to DB")

    _tasks[task_id] = {
        "id": task_id,
        "task": task_data,
        "status": "pending",
        "created_at": created_at,
        "events": [],
        "final_output": "",
        "qa_result": {},
        "done": False,
    }

    background_task = asyncio.create_task(
        asyncio.to_thread(_run_design_sync, task_id, task_data)
    )
    _background_tasks[task_id] = background_task

    logger.info(f"Task {task_id} created: {request.target_product} ({request.analysis_mode})")

    return TaskResponse(
        id=task_id,
        project_id=task_data.get("project_id", "default_project"),
        target_product=request.target_product,
        competitors=request.competitors,
        industry=request.industry,
        analysis_mode=request.analysis_mode,
        status=TaskStatus.pending,
        created_at=created_at,
    )


async def _event_stream(task_id: str) -> AsyncGenerator[str, None]:
    sent_count = 0
    while True:
        task = _tasks.get(task_id)
        if task is None:
            yield f"data: {json.dumps({'type': 'error', 'content': 'Task not found'})}\n\n"
            return

        events = task.get("events", [])
        while sent_count < len(events):
            event = events[sent_count]
            yield f"data: {json.dumps(event)}\n\n"
            sent_count += 1

        if task.get("done"):
            final = {
                "type": "complete",
                "status": task["status"],
                "final_output": task.get("final_output", ""),
                "qa_result": task.get("qa_result", {}),
            }
            if task["status"] == "failed":
                final["error"] = task.get("error", "Unknown error")
            yield f"data: {json.dumps(final)}\n\n"
            return

        yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"
        await asyncio.sleep(2)


@router.get("/{task_id}/stream")
async def stream_task(task_id: str):
    if task_id not in _tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    return StreamingResponse(
        _event_stream(task_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _model_to_evidence_dict(e) -> dict:
    return {
        "source_id": e.source_id,
        "task_id": e.task_id,
        "competitor": e.competitor,
        "dimension": e.dimension,
        "source_type": e.source_type,
        "url": e.url,
        "file_name": e.file_name,
        "title": e.title,
        "publisher": e.publisher,
        "access_time": e.access_time,
        "content_snippet": e.content_snippet,
        "raw_text": e.raw_text,
        "raw_text_hash": e.raw_text_hash,
        "credibility": e.credibility,
        "collection_method": e.collection_method,
        "robots_allowed": e.robots_allowed,
        "requires_login": e.requires_login,
    }


def _event_to_trace(event: dict) -> dict:
    trace = event.get("tool_trace", {}) if isinstance(event.get("tool_trace"), dict) else {}
    return {
        "agent_name": event.get("agent", "system"),
        "status": "failed" if event.get("type") == "error" else "running",
        "token_input": trace.get("token_input", 0),
        "token_output": trace.get("token_output", 0),
        "latency_ms": trace.get("latency_ms", 0),
        "error_message": trace.get("error", ""),
        "created_at": event.get("timestamp", _now()),
        "input_json": {
            "system_prompt": trace.get("system_prompt", ""),
            "user_prompt": trace.get("user_prompt", ""),
        },
        "output_json": event,
    }


def _run_analysis_sync(task_id: str) -> None:
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        task = crud.get_task(db, task_id)
        if not task:
            return
        task_data = task.to_dict()
        evidences = [_model_to_evidence_dict(e) for e in crud.list_evidences(db, task_id)]
    finally:
        db.close()

    _tasks.setdefault(task_id, {"events": [], "done": False})
    _tasks[task_id]["status"] = "analyzing"

    try:
        import asyncio as _asyncio
        state = _initial_state(task_id, task_data, {"evidences": evidences})
        final_state = _asyncio.run(_run_graph_with_live_events(analysis_graph, state, task_id))
        status = "completed" if final_state.get("qa_result", {}).get("passed", False) else "warning"

        db = SessionLocal()
        try:
            _persist_final_state(db, task_id, task_data, final_state, status, persist_evidences=False)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        _tasks[task_id].update({
            "status": status,
            "final_output": final_state.get("report", ""),
            "events": _tasks[task_id].get("events", final_state.get("events", [])),
            "qa_result": final_state.get("qa_result", {}),
            "done": True,
        })
    except Exception as exc:
        logger.exception(f"Task {task_id} analysis failed: {exc}")
        _tasks[task_id].update({"status": "failed", "error": str(exc), "done": True})


@router.post("/{task_id}/analyze")
async def run_analysis(task_id: str, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    evidences = crud.list_evidences(db, task_id)
    if not evidences:
        raise HTTPException(status_code=400, detail="请先上传问卷结果、访谈记录或补充资料，形成 Evidence 后再分析。")
    crud.update_task_status(db, task_id, "analyzing")
    db.commit()
    background_task = asyncio.create_task(asyncio.to_thread(_run_analysis_sync, task_id))
    _background_tasks[f"{task_id}:analysis"] = background_task
    return {"task_id": task_id, "status": "analyzing"}


@router.get("/{task_id}")
async def get_task(task_id: str, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task.to_dict()


@router.delete("/{task_id}")
async def delete_task(task_id: str, db: Session = Depends(get_db)):
    background = _background_tasks.get(task_id)
    if background and not background.done():
        background.cancel()
    analysis_background = _background_tasks.get(f"{task_id}:analysis")
    if analysis_background and not analysis_background.done():
        analysis_background.cancel()

    deleted = crud.delete_task(db, task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Task not found")
    db.commit()
    _tasks.pop(task_id, None)
    _background_tasks.pop(task_id, None)
    _background_tasks.pop(f"{task_id}:analysis", None)
    return {"task_id": task_id, "deleted": True}


@router.get("")
async def list_tasks(db: Session = Depends(get_db)):
    tasks = crud.list_tasks(db)
    return [t.to_dict() for t in tasks]


@router.get("/{task_id}/tool-calls")
async def list_tool_calls(task_id: str, db: Session = Depends(get_db)):
    calls = crud.list_tool_calls(db, task_id)
    return [
        {
            "tool_name": call.tool_name,
            "agent_name": call.agent_name,
            "status": call.status,
            "latency_ms": call.latency_ms,
            "error_message": call.error_message,
            "created_at": call.created_at,
            "input_json": json.loads(call.input_json) if call.input_json else {},
            "output_json": json.loads(call.output_json) if call.output_json else {},
        }
        for call in calls
    ]


@router.get("/{task_id}/messages")
async def list_agent_messages(task_id: str, db: Session = Depends(get_db)):
    messages = crud.list_agent_messages(db, task_id)
    return [
        {
            "from_agent": message.from_agent,
            "to_agent": message.to_agent,
            "message_type": message.message_type,
            "payload": json.loads(message.payload_json) if message.payload_json else {},
            "created_at": message.created_at,
        }
        for message in messages
    ]


@router.get("/{task_id}/report")
async def get_report(task_id: str, db: Session = Depends(get_db)):
    report = crud.get_latest_report(db, task_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return {
        "task_id": report.task_id,
        "version": report.version,
        "markdown_content": report.markdown_content,
        "qa_score": report.qa_score,
        "status": report.status,
    }


@router.get("/{task_id}/evidences")
async def list_evidences(task_id: str, db: Session = Depends(get_db)):
    evidences = crud.list_evidences(db, task_id)
    return [
        {
            "source_id": e.source_id,
            "competitor": e.competitor,
            "dimension": e.dimension,
            "source_type": e.source_type,
            "url": e.url,
            "title": e.title,
            "content_snippet": e.content_snippet,
            "credibility": e.credibility,
        }
        for e in evidences
    ]


async def _upload_as_evidence(
    task_id: str,
    file: UploadFile,
    source_type: str,
    competitor: str,
    dimension: str,
    db: Session,
):
    task = crud.get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    tool_result = await registry.call(
        db,
        project_id=task.project_id or "default_project",
        task_id=task_id,
        agent_name="information_collection",
        tool_name="parse_uploaded_file",
        arguments={
            "file": file,
            "source_type": source_type,
            "competitor": competitor or task.target_product,
            "dimension": dimension,
            "task_id": task_id,
        },
    )
    evidence = tool_result["evidence"]
    crud.mark_sources_updated(db, task_id)
    model = crud.create_evidence(db, evidence)
    crud.create_agent_message(db, {
        "project_id": task.project_id or "default_project",
        "task_id": task_id,
        "from_agent": "information_collection",
        "to_agent": "evidence_builder",
        "message_type": "tool_result",
        "payload": {
            "tool": "parse_uploaded_file",
            "source_id": model.source_id,
            "source_type": model.source_type,
        },
    })
    crud.create_agent_run(db, {
        "task_id": task_id,
        "agent_name": "information_collection",
        "analysis_mode": task.analysis_mode,
        "input_json": json.dumps({
            "file_name": file.filename or "upload",
            "source_type": source_type,
            "dimension": dimension,
        }, ensure_ascii=False),
        "output_json": json.dumps({
            "agent": "information_collection",
            "type": "output",
            "content": f"已解析上传文件并生成 Evidence：{model.source_id}",
            "source_id": model.source_id,
            "source_type": model.source_type,
            "timestamp": _now(),
        }, ensure_ascii=False),
        "status": "success",
    })
    db.commit()
    return {
        "source_id": model.source_id,
        "source_type": model.source_type,
        "file_name": model.file_name,
        "content_snippet": model.content_snippet,
        "credibility": model.credibility,
        "status": "waiting_upload",
        "message": "资料已上传并暂存为 Evidence。历史报告会保留；系统会等待用户点击“开始分析”生成新版报告。",
    }


@router.post("/{task_id}/survey/upload")
async def upload_survey_result(
    task_id: str,
    file: UploadFile = File(...),
    competitor: str = Form(""),
    db: Session = Depends(get_db),
):
    return await _upload_as_evidence(task_id, file, "survey_result", competitor, "user_voices", db)


@router.post("/{task_id}/interview/upload")
async def upload_interview_record(
    task_id: str,
    file: UploadFile = File(...),
    competitor: str = Form(""),
    db: Session = Depends(get_db),
):
    return await _upload_as_evidence(task_id, file, "user_interview", competitor, "user_voices", db)


@router.post("/{task_id}/upload")
async def upload_document(
    task_id: str,
    file: UploadFile = File(...),
    competitor: str = Form(""),
    dimension: str = Form("uploaded_document"),
    db: Session = Depends(get_db),
):
    return await _upload_as_evidence(task_id, file, "uploaded_document", competitor, dimension, db)


@router.get("/{task_id}/claims")
async def list_claims(task_id: str, db: Session = Depends(get_db)):
    claims = crud.list_claims(db, task_id)
    return [
        {
            "claim_id": c.claim_id,
            "dimension": c.dimension,
            "claim": c.claim,
            "reasoning": c.reasoning,
            "competitors_involved": json.loads(c.competitors_involved) if c.competitors_involved else [],
            "evidence_ids": json.loads(c.evidence_ids) if c.evidence_ids else [],
            "confidence": c.confidence,
            "limitations": c.limitations,
        }
        for c in claims
    ]


@router.get("/{task_id}/knowledge")
async def list_knowledge(task_id: str, db: Session = Depends(get_db)):
    items = crud.list_knowledge_items(db, task_id)
    return [
        {
            "knowledge_type": item.knowledge_type,
            "competitor": item.competitor,
            "content": json.loads(item.content_json) if item.content_json else {},
            "evidence_ids": json.loads(item.evidence_ids) if item.evidence_ids else [],
        }
        for item in items
    ]


@router.get("/{task_id}/survey")
async def get_survey_questions(task_id: str, db: Session = Depends(get_db)):
    items = [item for item in crud.list_knowledge_items(db, task_id) if item.knowledge_type == "survey_questions"]
    if not items:
        return {"questions": []}
    return json.loads(items[-1].content_json) if items[-1].content_json else {"questions": []}


@router.get("/{task_id}/interview/guide")
async def get_interview_guide(task_id: str, db: Session = Depends(get_db)):
    items = [item for item in crud.list_knowledge_items(db, task_id) if item.knowledge_type == "interview_guide"]
    if not items:
        return {"guide": []}
    return json.loads(items[-1].content_json) if items[-1].content_json else {"guide": []}


@router.get("/{task_id}/traces")
async def list_traces(task_id: str, db: Session = Depends(get_db)):
    memory_events = _tasks.get(task_id, {}).get("events", [])
    if memory_events:
        task_done = _tasks.get(task_id, {}).get("done", False)
        live_traces = [_event_to_trace(event) for event in memory_events]
        if not task_done:
            return live_traces

    runs = crud.list_agent_runs(db, task_id)
    persisted_traces = [
        {
            "agent_name": r.agent_name,
            "status": r.status,
            "token_input": r.token_input,
            "token_output": r.token_output,
            "latency_ms": r.latency_ms,
            "error_message": r.error_message,
            "created_at": r.created_at,
            "input_json": json.loads(r.input_json) if r.input_json else {},
            "output_json": json.loads(r.output_json) if r.output_json else {},
        }
        for r in runs
    ]
    return persisted_traces or [_event_to_trace(event) for event in memory_events]


@router.get("/{task_id}/qa")
async def get_qa_result(task_id: str, db: Session = Depends(get_db)):
    qa = crud.get_latest_qa_result(db, task_id)
    if not qa:
        return {"passed": True, "score": 100, "issues": []}
    return {
        "passed": qa.passed,
        "score": qa.score,
        "issues": json.loads(qa.issues_json) if qa.issues_json else [],
        "next_node": qa.next_node,
    }


@router.get("/{task_id}/metrics")
async def get_metrics(task_id: str, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    evidences = crud.list_evidences(db, task_id)
    claims = crud.list_claims(db, task_id)
    traces = crud.list_agent_runs(db, task_id)
    qa = crud.get_latest_qa_result(db, task_id)

    cited_claims = 0
    for claim in claims:
        evidence_ids = json.loads(claim.evidence_ids) if claim.evidence_ids else []
        if evidence_ids:
            cited_claims += 1

    trace_events = []
    for run in traces:
        try:
            output = json.loads(run.output_json) if run.output_json else {}
        except json.JSONDecodeError:
            output = {}
        trace_events.append(output)

    rework_count = len([
        event for event in trace_events
        if event.get("type") == "handoff"
        and ("Routing back" in event.get("content", "") or "打回" in event.get("content", ""))
    ])
    total_latency_ms = sum(run.latency_ms or 0 for run in traces)

    return {
        "task_id": task_id,
        "task_status": task.status,
        "evidence_count": len(evidences),
        "claim_count": len(claims),
        "trace_count": len(traces),
        "qa_score": qa.score if qa else 0,
        "qa_passed": qa.passed if qa else False,
        "rework_count": rework_count,
        "traceability_rate": round((cited_claims / len(claims)) * 100, 1) if claims else 0,
        "source_count_by_type": {
            source_type: len([e for e in evidences if e.source_type == source_type])
            for source_type in sorted({e.source_type for e in evidences})
        },
        "total_latency_ms": total_latency_ms,
        "token_total": sum((run.token_input or 0) + (run.token_output or 0) for run in traces),
    }

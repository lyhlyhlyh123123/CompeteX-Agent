import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from loguru import logger

from app.agents import analysis_integration, writer
from app.agents.graph import analysis_graph, design_graph
from app.agents.protocol import AGENT_SCHEMAS, call_agent_action, call_tool_action, route_feedback_action
from app.agents.state import AgentState
from app.agents.task_schema import normalize_task_schema
from app.services.llm_service import LLMService
from app.db import crud
from app.db.session import get_db
from app.schemas.task_schema import TaskCreate, TaskResponse, TaskStatus
from app.tools import registry

router = APIRouter(prefix="/api/tasks", tags=["tasks"])
llm = LLMService()

_tasks: dict[str, dict] = {}
_background_tasks: dict[str, asyncio.Task] = {}


class SurveyResponseCreate(BaseModel):
    respondent_name: str = "匿名用户"
    respondent_contact: str = ""
    answers: dict[str, object]


class InterviewSessionCreate(BaseModel):
    interviewee_name: str = "匿名受访者"
    interviewee_contact: str = ""


class InterviewMessageCreate(BaseModel):
    content: str


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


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
        "uploaded_documents": [],
        "evidences": [],
        "evidence_chunks": [],
        "clue_snapshots": [],
        "dimension_summaries": {},
        "knowledge_base": {},
        "claims": [],
        "verification_results": [],
        "report": "",
        "qa_result": {},
        "qa_history": [],
        "stage_qa_result": {},
        "stage_qa_history": [],
        "qa_target": "",
        "current_stage": "",
        "workflow_plan": {},
        "workflow_runtime": {},
        "schema_issues": [],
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
    "planner": "information_collection",
    "information_collection": "qa",
    "analysis_integration": "qa",
    "writer": "qa",
    "qa": "orchestrator",
    "orchestrator": "planner",
}


def _compact_state_for_agent(agent_name: str, state: dict) -> dict:
    keys_by_agent = {
        "planner": ["analysis_mode", "target_product", "competitors", "industry", "analysis_goal", "need_survey", "need_interview", "workflow_runtime"],
        "information_collection": ["current_stage", "workflow_plan", "workflow_runtime", "collection_plan", "stage_qa_result", "stage_qa_history", "target_product", "competitors", "industry"],
        "analysis_integration": ["current_stage", "workflow_plan", "workflow_runtime", "collection_plan", "stage_qa_result", "evidences", "evidence_chunks", "clue_snapshots", "dimension_summaries", "knowledge_base", "claims", "verification_results"],
        "writer": ["current_stage", "workflow_plan", "workflow_runtime", "collection_plan", "claims", "knowledge_base", "evidences", "qa_result"],
        "qa": ["current_stage", "workflow_plan", "workflow_runtime", "collection_plan", "qa_target", "survey_questions", "interview_guide", "claims", "report", "knowledge_base", "evidences"],
    }
    compact = {key: state.get(key) for key in keys_by_agent.get(agent_name, ["task_id", "analysis_mode", "target_product"])}
    return _shrink_payload(compact)


def _agent_output_from_state(agent_name: str, state: dict) -> dict:
    keys_by_agent = {
        "planner": ["collection_plan", "workflow_plan", "workflow_runtime"],
        "information_collection": ["current_stage", "workflow_runtime", "survey_questions", "interview_guide", "schema_issues"],
        "analysis_integration": ["current_stage", "workflow_runtime", "evidences", "evidence_chunks", "clue_snapshots", "dimension_summaries", "knowledge_base", "claims", "verification_results", "schema_issues"],
        "writer": ["current_stage", "workflow_runtime", "report"],
        "qa": ["current_stage", "workflow_runtime", "stage_qa_result", "qa_result", "qa_history"],
    }
    output = {key: state.get(key) for key in keys_by_agent.get(agent_name, [])}
    return _shrink_payload(output)


def _shrink_payload(value, depth: int = 0):
    if depth >= 4:
        return "..."
    if isinstance(value, str):
        return value if len(value) <= 800 else value[:800] + "...[truncated]"
    if isinstance(value, list):
        return [_shrink_payload(item, depth + 1) for item in value[:5]]
    if isinstance(value, dict):
        return {key: _shrink_payload(item, depth + 1) for key, item in list(value.items())[:12]}
    return value


def _protocol_action_from_event(agent_name: str, event: dict, task_id: str) -> dict:
    if isinstance(event.get("action"), dict):
        return event["action"]
    target = event.get("route") or HANDOFF_TARGETS.get(agent_name, "")
    payload = {
        "task_id": task_id,
        "event_type": event.get("type", "event"),
        "schema": AGENT_SCHEMAS.get(target or agent_name, {}),
    }
    content = event.get("content", "")
    if event.get("type") == "handoff" and "打回" in content and target:
        return route_feedback_action(agent_name, target, {**payload, "issues": event.get("issues", [])}, content)
    if event.get("type") == "handoff" and target:
        return call_agent_action(agent_name, target, payload, content)
    if event.get("tool_trace"):
        tool_trace = event.get("tool_trace", {}) if isinstance(event.get("tool_trace"), dict) else {}
        tool_name = tool_trace.get("tool_name", "llm.json_chat")
        reason = "Agent 调用 LLM 工具生成结构化输出。" if tool_name == "llm.json_chat" else f"Agent 调用 {tool_name} 工具获取任务上下文。"
        return call_tool_action(agent_name, tool_name, payload, reason)
    return {}


def _parse_qa_payload(raw: str) -> tuple[list, dict]:
    if not raw:
        return [], {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return [], {}
    if isinstance(payload, list):
        return payload, {}
    if isinstance(payload, dict):
        issues = payload.get("issues", [])
        return issues if isinstance(issues, list) else [], payload.get("comparison", {})
    return [], {}


def _latest_stage_qa(final_state: dict, stage: str) -> dict:
    for item in reversed(final_state.get("stage_qa_history", [])):
        if item.get("stage") == stage:
            return item
    return {}


def _load_design_collection_plan(db: Session, task_id: str) -> dict:
    items = crud.list_knowledge_items(db, task_id)
    plan: dict = {}
    for item in items:
        content = json.loads(item.content_json) if item.content_json else {}
        if item.knowledge_type == "research_plan":
            plan["research_plan"] = content
        elif item.knowledge_type == "task_schema":
            plan["task_schema"] = content
            plan["extraction_schema"] = content
            plan["analysis_dimensions"] = [d.get("name") for d in content.get("dimensions", []) if d.get("name")]
            plan["report_template"] = content.get("report_framework", {}).get("structure", "dynamic_competitive_research_report")
            plan["required_outputs"] = content.get("report_framework", {}).get("sections", [])
    return plan


def _default_task_dimension(db: Session, task_id: str, fallback: str = "general") -> str:
    plan = _load_design_collection_plan(db, task_id)
    dims = plan.get("analysis_dimensions") or []
    return dims[0] if dims else fallback


def _task_schema_for_db_task(db: Session, task) -> dict:
    plan = _load_design_collection_plan(db, task.id)
    raw = plan.get("task_schema") or {}
    return normalize_task_schema(raw, task.to_dict())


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
        qa_score = final_state.get("qa_result", {}).get("score", 0.0)
        if status == "pending_review" and qa_score == 0.0:
            qa_score = 100.0
        crud.create_report(db, {
            "task_id": task_id,
            "analysis_mode": task_data["analysis_mode"],
            "version": crud.next_report_version(db, task_id),
            "markdown_content": report_content,
            "qa_score": qa_score,
            "status": status,
        })

    for event in final_state.get("events", []):
        agent_name = event.get("agent", "unknown")
        if agent_name and agent_name != "system":
            tool_trace = event.get("tool_trace", {}) if isinstance(event.get("tool_trace", {}), dict) else {}
            protocol_action = _protocol_action_from_event(agent_name, event, task_id)
            target_agent = protocol_action.get("target") or HANDOFF_TARGETS.get(agent_name, "")
            crud.create_agent_run(db, {
                "task_id": task_id,
                "agent_name": agent_name,
                "analysis_mode": task_data["analysis_mode"],
                "input_json": json.dumps({
                    "task_id": task_id,
                    "agent_input": _compact_state_for_agent(agent_name, final_state),
                    "input_schema": AGENT_SCHEMAS.get(agent_name, {}).get("input_schema", ""),
                    "system_prompt": tool_trace.get("system_prompt", ""),
                    "user_prompt": tool_trace.get("user_prompt", ""),
                }, ensure_ascii=False),
                "output_json": json.dumps(event, ensure_ascii=False),
                "prompt": tool_trace.get("system_prompt", ""),
                "status": "success" if event.get("type") != "error" else "failed",
                "token_input": tool_trace.get("token_input", 0),
                "token_output": tool_trace.get("token_output", 0),
                "latency_ms": tool_trace.get("latency_ms", 0),
                "retry_count": tool_trace.get("retry_count", 0),
                "error_message": tool_trace.get("error", ""),
            })
            if event.get("tool_trace"):
                tool_name = tool_trace.get("tool_name", "llm.json_chat")
                if tool_name == "llm.json_chat":
                    tool_input = {
                        "system_prompt": tool_trace.get("system_prompt", ""),
                        "user_prompt": tool_trace.get("user_prompt", ""),
                    }
                    tool_output = {
                        "used_llm": tool_trace.get("used_llm", False),
                        "raw_output": tool_trace.get("raw_output", ""),
                        "retry_count": tool_trace.get("retry_count", 0),
                        "attempts": tool_trace.get("attempts", []),
                    }
                    tool_status = "success" if tool_trace.get("used_llm") and not tool_trace.get("error") else "fallback"
                else:
                    tool_input = tool_trace.get("input_json", {})
                    tool_output = tool_trace.get("output_json", {})
                    tool_status = tool_trace.get("status", "success")
                crud.create_tool_call(db, {
                    "project_id": project_id,
                    "task_id": task_id,
                    "agent_name": agent_name,
                    "tool_name": tool_name,
                    "input_json": json.dumps(tool_input, ensure_ascii=False, default=str),
                    "output_json": json.dumps(tool_output, ensure_ascii=False, default=str),
                    "status": tool_status,
                    "latency_ms": tool_trace.get("latency_ms", 0),
                    "error_message": tool_trace.get("error", ""),
                })
            crud.create_agent_message(db, {
                "project_id": project_id,
                "task_id": task_id,
                "from_agent": agent_name,
                "to_agent": target_agent,
                "message_type": "action" if protocol_action else event.get("type", "event"),
                "payload": {
                    "content": event.get("content", ""),
                    "action": _shrink_payload(protocol_action),
                    "input": _compact_state_for_agent(agent_name, final_state),
                    "output": _agent_output_from_state(agent_name, final_state),
                    "schema": AGENT_SCHEMAS.get(agent_name, {}),
                    "target_schema": AGENT_SCHEMAS.get(target_agent, {}),
                    "event": _shrink_payload(event),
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
    if isinstance(plan, dict) and plan.get("task_schema"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "task_schema",
            "content": plan.get("task_schema", {}),
            "evidence_ids": [],
        })

    if isinstance(plan, dict) and plan.get("research_plan"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "research_plan",
            "content": plan.get("research_plan", {}),
            "evidence_ids": [],
        })

    if final_state.get("workflow_plan"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "workflow_plan",
            "content": final_state.get("workflow_plan", {}),
            "evidence_ids": [],
        })

    if final_state.get("workflow_runtime"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "workflow_runtime",
            "content": final_state.get("workflow_runtime", {}),
            "evidence_ids": [
                ev.get("source_id") for ev in final_state.get("evidences", []) if ev.get("source_id")
            ],
        })

    if final_state.get("survey_questions"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "survey_questions",
            "content": {
                "questions": final_state.get("survey_questions", []),
                "qa": _latest_stage_qa(final_state, "survey_generation"),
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
                "qa": _latest_stage_qa(final_state, "interview_generation"),
            },
            "evidence_ids": ["interview_design_001"],
        })

    knowledge_base = final_state.get("knowledge_base", {})
    if final_state.get("clue_snapshots"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "clue_snapshots",
            "content": {"snapshots": final_state.get("clue_snapshots", [])},
            "evidence_ids": [
                ev.get("source_id") for ev in final_state.get("evidences", []) if ev.get("source_id")
            ],
        })

    if final_state.get("dimension_summaries"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "dimension_summaries",
            "content": final_state.get("dimension_summaries", {}),
            "evidence_ids": sorted({
                eid
                for summary in final_state.get("dimension_summaries", {}).values()
                if isinstance(summary, dict)
                for eid in summary.get("evidence_ids", [])
            }),
        })

    if final_state.get("verification_results"):
        crud.create_knowledge_item(db, {
            "task_id": task_id,
            "competitor": task_data["target_product"],
            "knowledge_type": "verification_results",
            "content": {"verification_results": final_state.get("verification_results", [])},
            "evidence_ids": sorted({
                eid
                for claim in final_state.get("claims", [])
                for eid in claim.get("evidence_ids", [])
            }),
        })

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

    qa_history = final_state.get("stage_qa_history", []) or final_state.get("qa_history", [])
    if qa_history:
        latest_report = crud.get_latest_report(db, task_id)
        for qa_item in qa_history:
            stage = qa_item.get("stage", "report_generation")
            crud.create_qa_result(db, {
                "task_id": task_id,
                "report_id": latest_report.id if latest_report and stage == "report_generation" else "",
                "stage": stage,
                "target_stage": qa_item.get("target_stage", stage),
                "passed": qa_item.get("passed", False),
                "score": qa_item.get("score", 0.0),
                "issues": qa_item.get("issues", []),
                "comparison": qa_item.get("comparison", {}),
                "next_node": qa_item.get("next_node", ""),
            })
    qa_result = final_state.get("qa_result", {})
    if qa_result and not qa_history:
        latest_report = crud.get_latest_report(db, task_id)
        crud.create_qa_result(db, {
            "task_id": task_id,
            "report_id": latest_report.id if latest_report else "",
            "stage": qa_result.get("stage", "report_generation"),
            "target_stage": qa_result.get("target_stage", "report_generation"),
            "passed": qa_result.get("passed", False),
            "score": qa_result.get("score", 0.0),
            "issues": qa_result.get("issues", []),
            "comparison": qa_result.get("comparison", {}),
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
        collection_plan = _load_design_collection_plan(db, task_id)
    finally:
        db.close()

    _tasks.setdefault(task_id, {"events": [], "done": False})
    _tasks[task_id]["status"] = "analyzing"

    try:
        import asyncio as _asyncio
        state = _initial_state(task_id, task_data, {"evidences": evidences, "collection_plan": collection_plan})
        final_state = _asyncio.run(_run_graph_with_live_events(analysis_graph, state, task_id))
        current_stage = final_state.get("current_stage", "")
        if current_stage == "pending_review":
            status = "pending_review"
        else:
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

        update = {
            "status": status,
            "final_output": final_state.get("report", ""),
            "events": _tasks[task_id].get("events", final_state.get("events", [])),
            "qa_result": final_state.get("qa_result", {}),
            "final_state": final_state,
            "task_data": task_data,
            "done": True,
        }
        _tasks[task_id].update(update)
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
        raise HTTPException(status_code=400, detail="请先收集问卷结果、访谈记录或补充资料，形成 Evidence 后再分析。")
    crud.update_task_status(db, task_id, "analyzing")
    db.commit()
    background_task = asyncio.create_task(asyncio.to_thread(_run_analysis_sync, task_id))
    _background_tasks[f"{task_id}:analysis"] = background_task
    return {"task_id": task_id, "status": "analyzing"}


class ReviewRequest(BaseModel):
    action: str = Field(..., pattern="^(approve|reject)$")
    feedback: str = ""
    target_stage: str = ""


def _load_analysis_state_from_db(db: Session, task_id: str) -> dict | None:
    task = crud.get_task(db, task_id)
    if not task:
        return None
    task_data = task.to_dict()

    evidences = [_model_to_evidence_dict(e) for e in crud.list_evidences(db, task_id)]
    claims_raw = crud.list_claims(db, task_id)
    claims = []
    for c in claims_raw:
        claims.append({
            "claim_id": c.claim_id,
            "dimension": c.dimension,
            "claim": c.claim,
            "reasoning": c.reasoning,
            "competitors_involved": json.loads(c.competitors_involved) if c.competitors_involved else [],
            "evidence_ids": json.loads(c.evidence_ids) if c.evidence_ids else [],
            "confidence": c.confidence,
            "limitations": c.limitations,
        })

    items = crud.list_knowledge_items(db, task_id)
    knowledge_base = {}
    dimension_summaries = {}
    verification_results = []
    collection_plan = {}
    workflow_plan = {}
    workflow_runtime = {}
    _top_level_types = {"workflow_plan", "workflow_runtime", "survey_questions", "interview_guide", "clue_snapshots", "dimension_summaries", "verification_results", "research_plan", "task_schema"}
    for item in items:
        content = json.loads(item.content_json) if item.content_json else {}
        kt = item.knowledge_type
        if kt == "workflow_plan":
            workflow_plan = content
        elif kt == "workflow_runtime":
            workflow_runtime = content
        elif kt == "dimension_summaries":
            dimension_summaries = content
        elif kt == "verification_results":
            verification_results = content.get("verification_results", content if isinstance(content, list) else [])
        elif kt == "research_plan":
            if isinstance(collection_plan, dict):
                collection_plan["research_plan"] = content
        elif kt == "task_schema":
            if isinstance(collection_plan, dict):
                collection_plan["task_schema"] = content
                collection_plan["extraction_schema"] = content
                dims = content.get("dimensions", [])
                collection_plan["analysis_dimensions"] = [d.get("name") for d in dims if d.get("name")]
                collection_plan["report_template"] = content.get("report_framework", {}).get("structure", "")
                collection_plan["required_outputs"] = content.get("report_framework", {}).get("sections", [])
        elif kt in _top_level_types:
            continue
        else:
            if kt not in knowledge_base:
                knowledge_base[kt] = []
            knowledge_base[kt].append(content)

    qa_results = crud.list_qa_results(db, task_id)
    stage_qa_history = []
    for qr in qa_results:
        issues_payload = json.loads(qr.issues_json) if qr.issues_json else {}
        issues = issues_payload.get("issues", []) if isinstance(issues_payload, dict) else []
        comparison = issues_payload.get("comparison", {}) if isinstance(issues_payload, dict) else {}
        stage_qa_history.append({
            "stage": comparison.get("stage", qr.report_id and "report_generation" or ""),
            "passed": qr.passed,
            "score": qr.score,
            "issues": issues,
            "next_node": qr.next_node,
        })

    return {
        "task_id": task_id,
        "target_product": task_data["target_product"],
        "competitors": task_data.get("competitors", []),
        "industry": task_data.get("industry", ""),
        "analysis_mode": task_data.get("analysis_mode", ""),
        "analysis_goal": task_data.get("analysis_goal", ""),
        "evidences": evidences,
        "claims": claims,
        "dimension_summaries": dimension_summaries,
        "knowledge_base": knowledge_base,
        "verification_results": verification_results,
        "collection_plan": collection_plan,
        "workflow_plan": workflow_plan,
        "workflow_runtime": workflow_runtime,
        "stage_qa_history": stage_qa_history,
        "qa_result": {},
        "iterations": 0,
    }


_STAGE_ORDER = [
    "evidence_normalization",
    "clue_snapshot",
    "dimension_reduce",
    "knowledge_structuring",
    "claim_generation",
    "claim_verification",
    "report_generation",
]

_STAGE_CLEAR_MAP: dict[str, list[str]] = {
    "evidence_normalization": ["evidence_chunks", "clue_snapshots", "dimension_summaries", "knowledge_base", "schema_issues", "claims", "verification_results", "report"],
    "clue_snapshot": ["clue_snapshots", "dimension_summaries", "knowledge_base", "schema_issues", "claims", "verification_results", "report"],
    "dimension_reduce": ["dimension_summaries", "knowledge_base", "schema_issues", "claims", "verification_results", "report"],
    "knowledge_structuring": ["knowledge_base", "schema_issues", "claims", "verification_results", "report"],
    "claim_generation": ["claims", "verification_results", "report"],
    "claim_verification": ["verification_results", "report"],
    "report_generation": ["report"],
}


async def _classify_target_stage(feedback: str) -> str:
    if not feedback or not feedback.strip():
        return "report_generation"
    llm = LLMService()
    try:
        result, _ = await llm.json_chat(
            "你是一个工作流路由分析器。分析用户的审核意见，判断需要重新执行哪个阶段。"
            "只能返回 JSON: {\"target_stage\": \"阶段名\"}",
            f"""审核意见: {feedback}

可选阶段:
- evidence_normalization: 证据/来源/引用有问题
- clue_snapshot: 线索/模式识别有问题  
- dimension_reduce: 维度划分/聚合有问题
- knowledge_structuring: 知识库/竞品知识整理有问题
- claim_generation: 结论/分析判断有问题
- claim_verification: 结论验证/风险说明有问题
- report_generation: 写作风格/报告结构/格式有问题

返回目标的阶段名。如果不确定，返回 report_generation。""",
            fallback={"target_stage": "report_generation"},
            max_tokens=256,
            temperature=0.1,
        )
        stage = result.get("target_stage", "report_generation")
        if stage not in _STAGE_ORDER:
            return "report_generation"
        return stage
    except Exception:
        return "report_generation"


def _clear_stages_after(state: dict, target_stage: str) -> dict:
    cleared = _STAGE_CLEAR_MAP.get(target_stage, [])
    for field in cleared:
        state.pop(field, None)
    return state


async def _run_analysis_stages(state: dict, target_stage: str, *, task_id: str = "", task_data: dict = None, db=None) -> dict:
    if target_stage not in _STAGE_ORDER:
        return state
    start_idx = _STAGE_ORDER.index(target_stage)
    for stage in _STAGE_ORDER[start_idx:]:
        state["current_stage"] = stage
        state["qa_target"] = stage
        if stage == "report_generation":
            result = await writer.run(state)
        else:
            result = await analysis_integration.run(state)
        state.update(result)
        if db and task_id:
            agent_name = "analysis_integration" if stage != "report_generation" else "writer"
            crud.create_agent_run(db, {
                "task_id": task_id,
                "agent_name": agent_name,
                "analysis_mode": task_data.get("analysis_mode", "") if task_data else "",
                "status": "completed",
                "input_json": "{}",
                "output_json": json.dumps({
                    "type": "output",
                    "stage": stage,
                    "content": f"{stage} 重写完成",
                }),
                "token_input": result.get("token_input", 0),
                "token_output": result.get("token_output", 0),
                "latency_ms": result.get("latency_ms", 0),
            })
            db.commit()
    return state


async def _rework_report_sync_async(task_id: str, feedback: str, target_stage: str = "") -> None:
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        state = _tasks.get(task_id, {}).get("final_state")
        task_data = _tasks.get(task_id, {}).get("task_data")
        if not state or not task_data:
            state = _load_analysis_state_from_db(db, task_id)
            if not state:
                logger.error(f"Task {task_id}: cannot reconstruct state for rework")
                return
            task = crud.get_task(db, task_id)
            task_data = task.to_dict() if task else None
            if not task_data:
                return

        state = dict(state)
        if not target_stage:
            target_stage = await _classify_target_stage(feedback) if feedback.strip() else "report_generation"
        state = _clear_stages_after(state, target_stage)

        review_event = {
            "passed": False,
            "score": 0,
            "issues": [
                {
                    "issue_type": "human_review",
                    "severity": "high",
                    "location": "report",
                    "message": feedback or "人工审核未通过",
                    "target_agent": "analysis_integration" if target_stage != "report_generation" else "writer",
                    "target_stage": target_stage,
                    "required_action": feedback or "请根据审核意见修改报告",
                }
            ],
            "next_node": target_stage,
            "target_stage": target_stage,
            "stage": target_stage,
        }
        state["stage_qa_history"] = list(state.get("stage_qa_history", [])) + [review_event]
        state["stage_qa_result"] = {
            "passed": False,
            "score": 0,
            "stage": target_stage,
            "target_stage": target_stage,
            "next_node": target_stage,
            "issues": [
                {
                    "issue_type": "human_review",
                    "severity": "high",
                    "location": "report",
                    "message": feedback or "人工审核未通过",
                    "target_agent": "analysis_integration" if target_stage != "report_generation" else "writer",
                    "target_stage": target_stage,
                    "required_action": feedback or "请根据审核意见修改报告",
                }
            ],
        }
        state["qa_result"] = {}
        state["iterations"] = 0

        crud.create_agent_run(db, {
            "task_id": task_id,
            "agent_name": target_stage,
            "analysis_mode": task_data.get("analysis_mode", ""),
            "status": "running",
            "input_json": json.dumps({"stage": target_stage}),
            "output_json": json.dumps({"type": "output", "stage": target_stage, "content": f"返工改写中(从{target_stage})…"}),
            "token_input": 0,
            "token_output": 0,
            "latency_ms": 0,
        })
        db.commit()

        new_state = await _run_analysis_stages(state, target_stage, task_id=task_id, task_data=task_data, db=db)
        new_state = {**state, **new_state}

        report_content = new_state.get("report", "")
        if report_content:
            crud.create_report(db, {
                "task_id": task_id,
                "analysis_mode": task_data["analysis_mode"],
                "version": crud.next_report_version(db, task_id),
                "markdown_content": report_content,
                "qa_score": 100.0,
                "status": "pending_review",
            })
        crud.update_task_status(db, task_id, "pending_review")
        crud.create_agent_run(db, {
            "task_id": task_id,
            "agent_name": "writer",
            "analysis_mode": task_data.get("analysis_mode", ""),
            "status": "completed",
            "input_json": json.dumps({"stage": "report_generation"}),
            "output_json": json.dumps({"type": "finish", "stage": "report_generation", "content": "返工完成"}),
            "token_input": new_state.get("token_input", 0),
            "token_output": new_state.get("token_output", 0),
            "latency_ms": new_state.get("latency_ms", 0),
        })
        db.commit()

        entry = _tasks.get(task_id)
        if entry:
            entry["status"] = "pending_review"
            entry["rework_status"] = ""
            entry["final_output"] = report_content
            entry["final_state"] = new_state
        logger.info(f"Task {task_id}: rework completed, back to pending_review")
    except Exception as exc:
        logger.exception(f"Task {task_id} rework failed: {exc}")
        db.rollback()
        entry = _tasks.get(task_id)
        if entry:
            entry["rework_status"] = "failed"
            entry["rework_error"] = str(exc)
    finally:
        db.close()


@router.post("/{task_id}/review")
async def review_report(task_id: str, request: ReviewRequest, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status != "pending_review":
        raise HTTPException(status_code=400, detail=f"任务当前状态为 {task.status}，无法审核。")

    task_entry = _tasks.get(task_id)
    if request.action == "approve":
        crud.update_task_status(db, task_id, "completed")
        crud.update_report_status(db, task_id, "published")
        db.commit()
        if task_entry:
            task_entry["status"] = "completed"
        return {"task_id": task_id, "status": "completed", "action": "approve"}

    else:
        if task_entry:
            task_entry["rework_status"] = "rewriting"
        background_task = asyncio.create_task(
            _rework_report_sync_async(task_id, request.feedback, request.target_stage)
        )
        _background_tasks[f"{task_id}:rework"] = background_task
        return {"task_id": task_id, "status": "rewriting", "action": "reject", "feedback": request.feedback}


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
    rework_background = _background_tasks.get(f"{task_id}:rework")
    if rework_background and not rework_background.done():
        rework_background.cancel()

    deleted = crud.delete_task(db, task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Task not found")
    db.commit()
    _tasks.pop(task_id, None)
    _background_tasks.pop(task_id, None)
    _background_tasks.pop(f"{task_id}:analysis", None)
    _background_tasks.pop(f"{task_id}:rework", None)
    return {"task_id": task_id, "deleted": True}


@router.get("")
async def list_tasks(db: Session = Depends(get_db)):
    tasks = crud.list_tasks(db)
    result = []
    for t in tasks:
        d = t.to_dict()
        entry = _tasks.get(t.id)
        if entry:
            rs = entry.get("rework_status")
            if rs:
                d["rework_status"] = rs
            re = entry.get("rework_error")
            if re:
                d["rework_error"] = re
        result.append(d)
    return result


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
        return None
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
    protocol_action = call_tool_action(
        "information_collection",
        "parse_uploaded_file",
        {
            "task_id": task_id,
            "file_name": file.filename or "upload",
            "source_type": source_type,
            "dimension": dimension,
            "output_schema": "Evidence draft",
        },
        "用户上传资料后，Information Collection Agent 调用文件解析 Tool 生成证据。",
    )
    crud.create_agent_message(db, {
        "project_id": task.project_id or "default_project",
        "task_id": task_id,
        "from_agent": "information_collection",
        "to_agent": "analysis_integration",
        "message_type": "action",
        "payload": {
            "action": protocol_action,
            "tool": "parse_uploaded_file",
            "source_id": model.source_id,
            "source_type": model.source_type,
            "input": {"file_name": file.filename or "upload", "source_type": source_type, "dimension": dimension},
            "output": {"evidence": evidence},
            "schema": AGENT_SCHEMAS.get("information_collection", {}),
            "target_schema": AGENT_SCHEMAS.get("analysis_integration", {}),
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
        "message": "资料已上传并暂存为 Evidence。历史报告会保留，系统会等待用户点击开始分析生成新版报告。",
    }


@router.post("/{task_id}/survey/upload")
async def upload_survey_result(
    task_id: str,
    file: UploadFile = File(...),
    competitor: str = Form(""),
    db: Session = Depends(get_db),
):
    return await _upload_as_evidence(task_id, file, "survey_result", competitor, _default_task_dimension(db, task_id, "survey_result"), db)


@router.post("/{task_id}/interview/upload")
async def upload_interview_record(
    task_id: str,
    file: UploadFile = File(...),
    competitor: str = Form(""),
    db: Session = Depends(get_db),
):
    return await _upload_as_evidence(task_id, file, "user_interview", competitor, _default_task_dimension(db, task_id, "user_interview"), db)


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


@router.get("/{task_id}/survey/public")
async def get_public_survey(task_id: str, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Survey not found")
    content = await get_survey_questions(task_id, db)
    questions = content.get("questions", [])
    if not questions:
        raise HTTPException(status_code=404, detail="Survey is not ready")
    responses = crud.list_survey_responses(db, task_id)
    return {
        "task": task.to_dict(),
        "questions": questions,
        "response_count": len(responses),
    }


@router.post("/{task_id}/survey/responses")
async def submit_survey_response(task_id: str, request: SurveyResponseCreate, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Survey not found")
    content = await get_survey_questions(task_id, db)
    questions = content.get("questions", [])
    question_map = {question.get("question_id"): question for question in questions}
    if not question_map:
        raise HTTPException(status_code=400, detail="Survey is not ready")

    readable_answers = []
    for question_id, answer in request.answers.items():
        question = question_map.get(question_id, {})
        readable_answers.append({
            "question_id": question_id,
            "question": question.get("question", question_id),
            "dimension": question.get("dimension", ""),
            "answer": answer,
        })
    source_id = f"survey_response_{uuid.uuid4().hex[:8]}"
    snippet_parts = []
    for item in readable_answers:
        answer = item["answer"]
        answer_text = " / ".join(map(str, answer)) if isinstance(answer, list) else str(answer)
        snippet_parts.append(f"{item['question']}：{answer_text}")
    snippet = "；".join(snippet_parts)

    response = crud.create_survey_response(db, {
        "task_id": task_id,
        "respondent_name": request.respondent_name,
        "respondent_contact": request.respondent_contact,
        "answers": {
            "raw": request.answers,
            "readable": readable_answers,
        },
        "source_id": source_id,
    })
    evidence = crud.create_evidence(db, {
        "source_id": source_id,
        "task_id": task_id,
        "competitor": "all_products",
        "dimension": _default_task_dimension(db, task_id, "survey_response"),
        "source_type": "survey_response",
        "title": f"在线问卷答卷：{request.respondent_name or '匿名用户'}",
        "publisher": "online_survey",
        "access_time": _now(),
        "content_snippet": snippet,
        "raw_text": json.dumps(readable_answers, ensure_ascii=False),
        "credibility": "A",
        "collection_method": "online_survey",
    })
    crud.mark_sources_updated(db, task_id)
    crud.create_agent_message(db, {
        "project_id": task.project_id or "default_project",
        "task_id": task_id,
        "from_agent": "information_collection",
        "to_agent": "analysis_integration",
        "message_type": "action",
        "payload": {
            "action": call_agent_action(
                "information_collection",
                "analysis_integration",
                {"task_id": task_id, "source_id": evidence.source_id, "source_type": "survey_response"},
                "在线问卷提交完成，通知 Analysis Integration 接收新证据。",
            ),
            "input": {"response_id": response.id, "answer_count": len(readable_answers)},
            "output": {"evidence_source_id": evidence.source_id, "snippet": snippet[:240]},
            "schema": AGENT_SCHEMAS.get("information_collection", {}),
            "target_schema": AGENT_SCHEMAS.get("analysis_integration", {}),
        },
    })
    db.commit()
    return {
        "response_id": response.id,
        "source_id": evidence.source_id,
        "message": "提交成功，答卷已进入 Evidence Store，等待任务负责人确认后开始分析。",
    }


@router.get("/{task_id}/survey/responses")
async def list_survey_responses(task_id: str, db: Session = Depends(get_db)):
    responses = crud.list_survey_responses(db, task_id)
    return [
        {
            "id": response.id,
            "respondent_name": response.respondent_name,
            "respondent_contact": response.respondent_contact,
            "source_id": response.source_id,
            "answers": json.loads(response.answers_json) if response.answers_json else {},
            "created_at": response.created_at,
        }
        for response in responses
    ]


@router.get("/{task_id}/interview/guide")
async def get_interview_guide(task_id: str, db: Session = Depends(get_db)):
    items = [item for item in crud.list_knowledge_items(db, task_id) if item.knowledge_type == "interview_guide"]
    if not items:
        return {"guide": []}
    return json.loads(items[-1].content_json) if items[-1].content_json else {"guide": []}


@router.get("/{task_id}/interview/public")
async def get_public_interview(task_id: str, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Interview not found")
    guide = await get_interview_guide(task_id, db)
    if not guide.get("guide"):
        raise HTTPException(status_code=404, detail="Interview guide is not ready")
    sessions = crud.list_interview_sessions(db, task_id)
    return {
        "task": task.to_dict(),
        "guide": guide.get("guide", []),
        "session_count": len(sessions),
    }


def _interview_opening(task, guide: list[dict]) -> str:
    first = guide[0]["question"] if guide else "可以先介绍一下你当前的使用场景吗？"
    return (
        f"你好，我是 CompeteX-Agent 的 AI 访谈助手。今天想了解你对 {task.target_product} "
        "及相关竞品/替代方案的真实体验。我们会围绕使用场景、选择原因、痛点和改进建议展开。"
        f"\n\n第一个问题：{first}"
    )


@router.post("/{task_id}/interview/sessions")
async def create_interview_session(task_id: str, request: InterviewSessionCreate, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Interview not found")
    guide = await get_interview_guide(task_id, db)
    if not guide.get("guide"):
        raise HTTPException(status_code=400, detail="Interview guide is not ready")
    session = crud.create_interview_session(db, {
        "task_id": task_id,
        "interviewee_name": request.interviewee_name,
        "interviewee_contact": request.interviewee_contact,
    })
    opening = _interview_opening(task, guide.get("guide", []))
    message = crud.create_interview_message(db, {
        "session_id": session.id,
        "task_id": task_id,
        "role": "assistant",
        "content": opening,
    })
    db.commit()
    return {
        "session_id": session.id,
        "status": session.status,
        "message": {
            "id": message.id,
            "role": message.role,
            "content": message.content,
            "created_at": message.created_at,
        },
    }


async def _next_interview_reply(task, guide: list[dict], messages: list, user_message: str) -> tuple[str, dict]:
    transcript = "\n".join(f"{message.role}: {message.content}" for message in messages[-12:])
    guide_text = "\n".join(
        f"{index + 1}. {item.get('question', '')} 追问：{' / '.join(item.get('followups', [])[:3])}"
        for index, item in enumerate(guide[:8])
    )
    fallback = {
        "reply": "谢谢你的反馈。能否再具体举一个最近的真实场景，说明你为什么会这样选择？",
        "should_finish": False,
    }
    system_prompt = """你是 CompeteX-Agent 的 AI 访谈工具，正在做竞品调研访谈。
只能输出 JSON：{"reply": "下一句访谈回复", "should_finish": false}
规则：
1. 一次只问一个问题。
2. 优先根据访谈提纲推进，但要根据用户回答自然追问。
3. 不要诱导用户夸目标产品。
4. 如果主要问题已覆盖且回答充分，可以 should_finish=true 并礼貌收尾。"""
    user_prompt = f"""目标产品：{task.target_product}
竞品：{task.competitors}
行业：{task.industry}
访谈提纲：{guide_text}

最近对话：
{transcript}

用户刚刚回答：{user_message}"""
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=1024, temperature=0.35)
    reply = str(result.get("reply") or fallback["reply"])
    return reply, trace


@router.post("/{task_id}/interview/sessions/{session_id}/messages")
async def send_interview_message(task_id: str, session_id: str, request: InterviewMessageCreate, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    session = crud.get_interview_session(db, session_id)
    if not task or not session or session.task_id != task_id:
        raise HTTPException(status_code=404, detail="Interview session not found")
    if session.status == "completed":
        raise HTTPException(status_code=400, detail="Interview session already completed")
    user_text = request.content.strip()
    if not user_text:
        raise HTTPException(status_code=400, detail="Message cannot be empty")
    user_message = crud.create_interview_message(db, {
        "session_id": session_id,
        "task_id": task_id,
        "role": "user",
        "content": user_text,
    })
    guide = (await get_interview_guide(task_id, db)).get("guide", [])
    messages = crud.list_interview_messages(db, session_id)
    reply, trace = await _next_interview_reply(task, guide, messages, user_text)
    assistant_message = crud.create_interview_message(db, {
        "session_id": session_id,
        "task_id": task_id,
        "role": "assistant",
        "content": reply,
    })
    db.commit()
    return {
        "messages": [
            {"id": user_message.id, "role": user_message.role, "content": user_message.content, "created_at": user_message.created_at},
            {"id": assistant_message.id, "role": assistant_message.role, "content": assistant_message.content, "created_at": assistant_message.created_at},
        ],
        "llm": {"used_llm": trace.get("used_llm"), "latency_ms": trace.get("latency_ms"), "error": trace.get("error")},
    }


@router.post("/{task_id}/interview/sessions/{session_id}/finish")
async def finish_interview_session(task_id: str, session_id: str, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    session = crud.get_interview_session(db, session_id)
    if not task or not session or session.task_id != task_id:
        raise HTTPException(status_code=404, detail="Interview session not found")
    messages = crud.list_interview_messages(db, session_id)
    if len([message for message in messages if message.role == "user"]) < 1:
        raise HTTPException(status_code=400, detail="请至少完成一轮回答后再结束访谈。")

    transcript = "\n".join(f"{message.role}: {message.content}" for message in messages)
    source_id = f"interview_session_{uuid.uuid4().hex[:8]}"
    task_schema = _task_schema_for_db_task(db, task)
    fallback_summary = "；".join(message.content for message in messages if message.role == "user")[:800]
    default_dimension = _default_task_dimension(db, task_id, "general")
    fallback_structured = {
        "summary": fallback_summary,
        "participant_profile": {
            "role": session.interviewee_name or "unknown",
            "current_solution": "unknown",
            "mentioned_products": [task.target_product, *task.to_dict().get("competitors", [])],
        },
        "dimension_clues": [
            {
                "dimension": default_dimension,
                "summary": fallback_summary or "访谈已完成，但结构化线索不足。",
                "evidence_quote": fallback_summary[:180],
                "sentiment": "neutral",
                "competitor": "all_products",
                "keywords": [],
            }
        ] if fallback_summary else [],
        "limitations": "LLM 不可用或输出不可解析，系统保留原始 transcript 并生成保守摘要。",
    }
    structured_result, trace = await llm.json_chat(
        """你是 CompeteX-Agent 的访谈结构化工具。
请读取 task_schema 和完整 transcript，把访谈整理成结构化结果，后续 Map 阶段会直接用代码抽取，不再调用 LLM。

只能输出 JSON：
{
  "summary": "300 字以内访谈摘要",
  "participant_profile": {
    "role": "",
    "current_solution": "",
    "mentioned_products": []
  },
  "dimension_clues": [
    {
      "dimension": "必须来自 task_schema.dimensions",
      "summary": "该线索的简短摘要",
      "evidence_quote": "来自 transcript 的原话或近似原文片段",
      "sentiment": "positive/negative/neutral",
      "competitor": "相关产品名或 all_products",
      "keywords": []
    }
  ],
  "limitations": "样本限制或证据不足说明"
}

规则：
1. dimension_clues[].dimension 必须来自 task_schema.dimensions。
2. evidence_quote 必须来自 transcript，不能编造。
3. 没有证据就不要输出 clue。
4. summary 只是摘要，原始 transcript 会另行保存。""",
        f"""目标产品：{task.target_product}
竞品：{task.competitors}
行业：{task.industry}
task_schema：{task_schema}

完整 transcript：
{transcript}""",
        fallback=fallback_structured,
        max_tokens=3072,
        temperature=0.1,
    )
    structured = structured_result if isinstance(structured_result, dict) else fallback_structured
    summary = str(structured.get("summary") or fallback_summary)
    raw_payload = {
        "structured": structured,
        "transcript": transcript,
    }
    evidence = crud.create_evidence(db, {
        "source_id": source_id,
        "task_id": task_id,
        "competitor": "all_products",
        "dimension": default_dimension,
        "source_type": "ai_interview",
        "title": f"AI 在线访谈：{session.interviewee_name}",
        "publisher": "ai_interview_agent",
        "access_time": _now(),
        "content_snippet": summary,
        "raw_text": json.dumps(raw_payload, ensure_ascii=False),
        "credibility": "A",
        "collection_method": "online_ai_interview",
    })
    crud.update_interview_session(db, session_id, status="completed", source_id=evidence.source_id)
    crud.mark_sources_updated(db, task_id)
    crud.create_agent_message(db, {
        "project_id": task.project_id or "default_project",
        "task_id": task_id,
        "from_agent": "information_collection",
        "to_agent": "analysis_integration",
        "message_type": "action",
        "payload": {
            "action": call_agent_action(
                "information_collection",
                "analysis_integration",
                {"task_id": task_id, "source_id": evidence.source_id, "source_type": "ai_interview"},
                "AI 在线访谈结束并完成结构化，通知 Analysis Integration 接收访谈证据。",
            ),
            "input": {"session_id": session_id, "message_count": len(messages)},
            "output": {"evidence_source_id": evidence.source_id, "summary": summary[:240], "clue_count": len(structured.get("dimension_clues", []))},
            "schema": AGENT_SCHEMAS.get("information_collection", {}),
            "target_schema": AGENT_SCHEMAS.get("analysis_integration", {}),
        },
    })
    db.commit()
    return {
        "session_id": session_id,
        "source_id": evidence.source_id,
        "summary": summary,
        "structured": structured,
        "llm": {"used_llm": trace.get("used_llm"), "latency_ms": trace.get("latency_ms"), "error": trace.get("error")},
    }

@router.get("/{task_id}/interview/sessions")
async def list_interview_sessions(task_id: str, db: Session = Depends(get_db)):
    sessions = crud.list_interview_sessions(db, task_id)
    return [
        {
            "id": session.id,
            "interviewee_name": session.interviewee_name,
            "interviewee_contact": session.interviewee_contact,
            "status": session.status,
            "source_id": session.source_id,
            "created_at": session.created_at,
            "updated_at": session.updated_at,
        }
        for session in sessions
    ]


@router.get("/{task_id}/traces")
async def list_traces(task_id: str, db: Session = Depends(get_db)):
    memory_events = _tasks.get(task_id, {}).get("events", [])
    if memory_events:
        task_done = _tasks.get(task_id, {}).get("done", False)
        live_traces = [_event_to_trace(event) for event in memory_events]
        if not task_done:
            return live_traces

    runs = crud.list_agent_runs(db, task_id)
    persisted_traces = []
    for r in runs:
        output = json.loads(r.output_json) if r.output_json else {}
        persisted_traces.append({
            "agent_name": r.agent_name,
            "status": r.status,
            "token_input": r.token_input,
            "token_output": r.token_output,
            "latency_ms": r.latency_ms,
            "error_message": r.error_message,
            "created_at": output.get("timestamp", r.created_at),
            "input_json": json.loads(r.input_json) if r.input_json else {},
            "output_json": output,
        })
    return persisted_traces or [_event_to_trace(event) for event in memory_events]


@router.get("/{task_id}/qa")
async def get_qa_result(task_id: str, db: Session = Depends(get_db)):
    qa = crud.get_latest_qa_result(db, task_id)
    if not qa:
        return {"passed": True, "score": 100, "issues": []}
    issues, comparison = _parse_qa_payload(qa.issues_json)
    return {
        "passed": qa.passed,
        "score": qa.score,
        "issues": issues,
        "next_node": qa.next_node,
        "stage": comparison.get("stage", ""),
        "comparison": comparison,
    }


@router.get("/{task_id}/qa/history")
async def get_qa_history(task_id: str, db: Session = Depends(get_db)):
    results = crud.list_qa_results(db, task_id)
    history = []
    for index, qa in enumerate(results, start=1):
        issues, comparison = _parse_qa_payload(qa.issues_json)
        history.append({
            "version": comparison.get("version", index) if isinstance(comparison, dict) else index,
            "stage": comparison.get("stage", "") if isinstance(comparison, dict) else "",
            "passed": qa.passed,
            "score": qa.score,
            "issues": issues,
            "next_node": qa.next_node,
            "comparison": comparison,
            "created_at": qa.created_at,
        })
    return history


@router.get("/{task_id}/metrics")
async def get_metrics(task_id: str, db: Session = Depends(get_db)):
    task = crud.get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    evidences = crud.list_evidences(db, task_id)
    claims = crud.list_claims(db, task_id)
    traces = crud.list_agent_runs(db, task_id)
    qa = crud.get_latest_qa_result(db, task_id)
    qa_history = crud.list_qa_results(db, task_id)
    knowledge_items = crud.list_knowledge_items(db, task_id)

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
        and ("Routing back" in event.get("content", "") or "鎵撳洖" in event.get("content", ""))
    ])
    total_latency_ms = sum(run.latency_ms or 0 for run in traces)
    competitors = [task.target_product] + task.to_dict().get("competitors", [])
    covered_competitors = {
        evidence.competitor for evidence in evidences
        if evidence.competitor and evidence.competitor in competitors
    }
    evidence_coverage_rate = round((len(covered_competitors) / len(competitors)) * 100, 1) if competitors else 0
    manual_source_types = {"survey_response", "ai_interview", "uploaded_document", "survey_result", "user_interview"}
    manual_evidence_count = len([
        evidence for evidence in evidences
        if evidence.source_type in manual_source_types or evidence.collection_method in {"user_upload", "online_survey", "online_ai_interview"}
    ])
    qa_pass_rate = round((len([item for item in qa_history if item.passed]) / len(qa_history)) * 100, 1) if qa_history else (100 if qa and qa.passed else 0)
    issue_counts = []
    qa_versions = []
    for index, item in enumerate(qa_history, start=1):
        issues, comparison = _parse_qa_payload(item.issues_json)
        issue_counts.append(len(issues))
        qa_versions.append({
            "version": comparison.get("version", index) if isinstance(comparison, dict) else index,
            "stage": comparison.get("stage", "") if isinstance(comparison, dict) else "",
            "score": item.score,
            "passed": item.passed,
            "issue_count": len(issues),
            "next_node": item.next_node,
            "comparison": comparison,
        })

    workflow_plan = {}
    workflow_runtime = {}
    for item in knowledge_items:
        if item.knowledge_type not in {"workflow_plan", "workflow_runtime"}:
            continue
        try:
            content = json.loads(item.content_json) if item.content_json else {}
        except json.JSONDecodeError:
            content = {}
        if item.knowledge_type == "workflow_plan":
            workflow_plan = content
        elif item.knowledge_type == "workflow_runtime":
            workflow_runtime = content

    return {
        "task_id": task_id,
        "task_status": task.status,
        "evidence_count": len(evidences),
        "claim_count": len(claims),
        "trace_count": len(traces),
        "qa_score": qa.score if qa else 0,
        "qa_passed": qa.passed if qa else False,
        "qa_pass_rate": qa_pass_rate,
        "qa_versions": qa_versions,
        "workflow_plan": workflow_plan,
        "workflow_runtime": workflow_runtime,
        "rework_count": rework_count,
        "traceability_rate": round((cited_claims / len(claims)) * 100, 1) if claims else 0,
        "citation_coverage_rate": round((cited_claims / len(claims)) * 100, 1) if claims else 0,
        "evidence_coverage_rate": evidence_coverage_rate,
        "covered_competitor_count": len(covered_competitors),
        "expected_competitor_count": len(competitors),
        "manual_supplement_rate": round((manual_evidence_count / len(evidences)) * 100, 1) if evidences else 0,
        "avg_analysis_latency_ms": round(total_latency_ms / len(traces), 1) if traces else 0,
        "source_count_by_type": {
            source_type: len([e for e in evidences if e.source_type == source_type])
            for source_type in sorted({e.source_type for e in evidences})
        },
        "total_latency_ms": total_latency_ms,
        "token_total": sum((run.token_input or 0) + (run.token_output or 0) for run in traces),
    }



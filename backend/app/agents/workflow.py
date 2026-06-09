from __future__ import annotations

import copy
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any


ANALYSIS_STAGES = {
    "evidence_normalization",
    "clue_snapshot",
    "dimension_reduce",
    "knowledge_structuring",
    "claim_generation",
    "claim_verification",
    "report_generation",
}


DESIGN_STAGES = {
    "survey_generation",
    "interview_generation",
    "web_discovery",
}


TERMINAL_STAGES = {"design_complete", "final_report", "pending_review"}


def now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _stage(
    *,
    stage: str,
    owner_agent: str,
    output_refs: list[str],
    qa_target: str,
    output_schema: str,
    on_pass: str,
    on_fail: str | None = None,
    input_refs: list[str] | None = None,
    max_retries: int = 2,
    edge_type: str = "conditional",
) -> dict[str, Any]:
    return {
        "stage": stage,
        "owner_agent": owner_agent,
        "input_refs": input_refs or ["task"],
        "output_refs": output_refs,
        "qa_required": True,
        "qa_target": qa_target,
        "output_schema": output_schema,
        "on_pass": on_pass,
        "on_fail": on_fail or stage,
        "max_retries": max_retries,
        "edge_type": edge_type,
    }


def build_design_workflow_plan(state: dict[str, Any], collection_plan: dict[str, Any] | None = None) -> dict[str, Any]:
    stages = [
        _stage(
            stage="survey_generation",
            owner_agent="information_collection",
            input_refs=["task", "collection_plan"],
            output_refs=["survey_questions"],
            qa_target="survey",
            output_schema="SurveySchema",
            on_pass="interview_generation",
            max_retries=state.get("max_iterations", 3),
            edge_type="conditional",
        ),
        _stage(
            stage="interview_generation",
            owner_agent="information_collection",
            input_refs=["task", "collection_plan", "survey_questions"],
            output_refs=["interview_guide"],
            qa_target="interview",
            output_schema="InterviewGuide",
            on_pass="web_discovery",
            max_retries=state.get("max_iterations", 3),
            edge_type="conditional",
        ),
        _stage(
            stage="web_discovery",
            owner_agent="information_collection",
            input_refs=["collection_plan"],
            output_refs=["evidences"],
            qa_target="evidence",
            output_schema="Evidence[]",
            on_pass="design_complete",
            max_retries=state.get("max_iterations", 3),
            edge_type="conditional",
        ),
    ]
    return {
        "workflow_id": f"wf_design_{state['task_id']}",
        "workflow_type": "survey_first_design",
        "current_stage": "survey_generation",
        "mode": state.get("analysis_mode", ""),
        "planner_summary": {
            "analysis_dimensions": (collection_plan or {}).get("analysis_dimensions", []),
            "report_template": (collection_plan or {}).get("report_template", ""),
        },
        "stages": stages,
        "terminal_stages": ["design_complete"],
        "created_at": now_iso(),
    }


def build_analysis_workflow_plan(state: dict[str, Any]) -> dict[str, Any]:
    stages = [
        _stage(
            stage="evidence_normalization",
            owner_agent="analysis_integration",
            input_refs=["evidences", "uploaded_documents", "survey_responses", "interview_sessions"],
            output_refs=["evidences", "evidence_chunks"],
            qa_target="evidence",
            output_schema="Evidence[]",
            on_pass="clue_snapshot",
            edge_type="direct",
        ),
        _stage(
            stage="clue_snapshot",
            owner_agent="analysis_integration",
            input_refs=["evidence_chunks"],
            output_refs=["clue_snapshots"],
            qa_target="clue_snapshot",
            output_schema="ClueSnapshot[]",
            on_pass="dimension_reduce",
            edge_type="fan_out_map",
        ),
        _stage(
            stage="dimension_reduce",
            owner_agent="analysis_integration",
            input_refs=["clue_snapshots"],
            output_refs=["dimension_summaries"],
            qa_target="dimension_summary",
            output_schema="DimensionSummary{}",
            on_pass="knowledge_structuring",
            edge_type="fan_in_reduce",
        ),
        _stage(
            stage="knowledge_structuring",
            owner_agent="analysis_integration",
            input_refs=["dimension_summaries", "evidences"],
            output_refs=["knowledge_base"],
            qa_target="knowledge",
            output_schema="DynamicKnowledgeBase",
            on_pass="claim_generation",
            edge_type="direct",
        ),
        _stage(
            stage="claim_generation",
            owner_agent="analysis_integration",
            input_refs=["knowledge_base", "dimension_summaries", "evidences"],
            output_refs=["claims"],
            qa_target="claims",
            output_schema="Claim[]",
            on_pass="claim_verification",
            edge_type="conditional",
        ),
        _stage(
            stage="claim_verification",
            owner_agent="analysis_integration",
            input_refs=["claims", "evidences"],
            output_refs=["verification_results", "claims"],
            qa_target="verification",
            output_schema="VerificationResult[]",
            on_pass="report_generation",
            on_fail="claim_generation",
            edge_type="conditional",
        ),
        _stage(
            stage="report_generation",
            owner_agent="writer",
            input_refs=["claims", "dimension_summaries", "knowledge_base", "verification_results", "evidences"],
            output_refs=["report"],
            qa_target="report",
            output_schema="MarkdownReport",
            on_pass="final_report",
            max_retries=state.get("max_iterations", 3),
            edge_type="conditional",
        ),
    ]
    return {
        "workflow_id": f"wf_analysis_{state['task_id']}",
        "workflow_type": "evidence_to_report_analysis",
        "current_stage": "evidence_normalization",
        "mode": state.get("analysis_mode", ""),
        "stages": stages,
        "terminal_stages": ["final_report"],
        "created_at": now_iso(),
    }


def initialize_runtime(plan: dict[str, Any], *, current_stage: str | None = None) -> dict[str, Any]:
    stage_names = [stage["stage"] for stage in plan.get("stages", [])]
    selected = current_stage or plan.get("current_stage") or (stage_names[0] if stage_names else "")
    return {
        "workflow_id": plan.get("workflow_id", ""),
        "workflow_type": plan.get("workflow_type", ""),
        "current_stage": selected,
        "stage_status": {stage: ("pending" if stage != selected else "ready") for stage in stage_names},
        "retry_counts": {stage: 0 for stage in stage_names},
        "artifact_versions": {stage: 0 for stage in stage_names},
        "artifacts": [],
        "workflow_events": [
            {
                "event_id": f"evt_{uuid.uuid4().hex[:10]}",
                "event_type": "workflow.initialized",
                "stage": selected,
                "timestamp": now_iso(),
                "payload": {"workflow_id": plan.get("workflow_id", ""), "workflow_type": plan.get("workflow_type", "")},
            }
        ],
        "condition_results": [],
        "command_log": [],
        "checkpoints": [],
        "history": [
            {
                "type": "workflow_initialized",
                "stage": selected,
                "timestamp": now_iso(),
            }
        ],
        "last_action": {},
    }


def ensure_runtime(state: dict[str, Any], plan: dict[str, Any] | None = None) -> dict[str, Any]:
    active_plan = plan or state.get("workflow_plan") or {}
    runtime = copy.deepcopy(state.get("workflow_runtime") or {})
    if not runtime:
        return initialize_runtime(active_plan, current_stage=state.get("current_stage") or active_plan.get("current_stage"))
    runtime.setdefault("workflow_id", active_plan.get("workflow_id", ""))
    runtime.setdefault("workflow_type", active_plan.get("workflow_type", ""))
    runtime.setdefault("current_stage", state.get("current_stage") or active_plan.get("current_stage", ""))
    runtime.setdefault("stage_status", {})
    runtime.setdefault("retry_counts", {})
    runtime.setdefault("artifact_versions", {})
    runtime.setdefault("artifacts", [])
    runtime.setdefault("workflow_events", [])
    runtime.setdefault("condition_results", [])
    runtime.setdefault("command_log", [])
    runtime.setdefault("checkpoints", [])
    runtime.setdefault("history", [])
    runtime.setdefault("last_action", {})
    for stage in active_plan.get("stages", []):
        name = stage["stage"]
        runtime["stage_status"].setdefault(name, "pending")
        runtime["retry_counts"].setdefault(name, 0)
        runtime["artifact_versions"].setdefault(name, 0)
    return runtime


def get_stage(plan: dict[str, Any], stage_name: str) -> dict[str, Any]:
    for stage in plan.get("stages", []):
        if stage.get("stage") == stage_name:
            return stage
    return {}


def owner_for_stage(plan: dict[str, Any], stage_name: str) -> str:
    if stage_name in TERMINAL_STAGES:
        return ""
    return get_stage(plan, stage_name).get("owner_agent", "")


def qa_target_for_stage(plan: dict[str, Any], stage_name: str, fallback: str = "") -> str:
    return get_stage(plan, stage_name).get("qa_target", fallback)


def output_schema_for_stage(plan: dict[str, Any], stage_name: str, fallback: str = "") -> str:
    return get_stage(plan, stage_name).get("output_schema", fallback)


def record_workflow_event(
    state: dict[str, Any],
    *,
    event_type: str,
    stage: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    runtime = ensure_runtime(state)
    event = {
        "event_id": f"evt_{uuid.uuid4().hex[:10]}",
        "event_type": event_type,
        "stage": stage,
        "timestamp": now_iso(),
        "payload": payload or {},
    }
    runtime["workflow_events"].append(event)
    runtime["history"].append({
        "type": "workflow_event",
        "stage": stage,
        "event_type": event_type,
        "event_id": event["event_id"],
        "timestamp": event["timestamp"],
    })
    return runtime


def record_condition_result(
    state: dict[str, Any],
    *,
    stage: str,
    condition_name: str,
    passed: bool,
    edge_type: str,
    selected_target: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    runtime = ensure_runtime(state)
    result = {
        "condition_id": f"cond_{uuid.uuid4().hex[:10]}",
        "stage": stage,
        "condition_name": condition_name,
        "passed": passed,
        "edge_type": edge_type,
        "selected_target": selected_target,
        "details": details or {},
        "timestamp": now_iso(),
    }
    runtime["condition_results"].append(result)
    runtime["history"].append({
        "type": "condition_evaluated",
        "stage": stage,
        "condition_name": condition_name,
        "passed": passed,
        "selected_target": selected_target,
        "timestamp": result["timestamp"],
    })
    return runtime


def create_checkpoint(
    state: dict[str, Any],
    *,
    stage: str,
    checkpoint_type: str,
    artifact_refs: list[str] | None = None,
    status: str = "created",
) -> dict[str, Any]:
    runtime = ensure_runtime(state)
    checkpoint = {
        "checkpoint_id": f"ckpt_{uuid.uuid4().hex[:10]}",
        "stage": stage,
        "checkpoint_type": checkpoint_type,
        "artifact_refs": artifact_refs or [],
        "status": status,
        "replayable": True,
        "resumable": True,
        "cancellable": True,
        "timestamp": now_iso(),
    }
    runtime["checkpoints"].append(checkpoint)
    runtime["history"].append({
        "type": "checkpoint_created",
        "stage": stage,
        "checkpoint_id": checkpoint["checkpoint_id"],
        "checkpoint_type": checkpoint_type,
        "timestamp": checkpoint["timestamp"],
    })
    return runtime


def record_action(state: dict[str, Any], action: dict[str, Any]) -> dict[str, Any]:
    runtime = ensure_runtime(state)
    runtime["last_action"] = action
    command = {
        "command_id": f"cmd_{uuid.uuid4().hex[:10]}",
        "stage": state.get("current_stage") or runtime.get("current_stage", ""),
        "action": action.get("action", ""),
        "target": action.get("target", ""),
        "source": action.get("source", ""),
        "reason": action.get("reason", ""),
        "payload": action.get("payload", {}),
        "timestamp": now_iso(),
    }
    runtime["command_log"].append(command)
    runtime["history"].append({
        "type": "command_issued",
        "stage": command["stage"],
        "action": action,
        "command_id": command["command_id"],
        "timestamp": command["timestamp"],
    })
    return runtime


def record_stage_started(state: dict[str, Any], stage: str, agent_name: str) -> dict[str, Any]:
    runtime = ensure_runtime(state)
    runtime["current_stage"] = stage
    runtime["stage_status"][stage] = "running"
    runtime["workflow_events"].append({
        "event_id": f"evt_{uuid.uuid4().hex[:10]}",
        "event_type": "workflow.node.enter",
        "stage": stage,
        "timestamp": now_iso(),
        "payload": {"agent": agent_name},
    })
    runtime["history"].append({
        "type": "stage_started",
        "stage": stage,
        "agent": agent_name,
        "timestamp": now_iso(),
    })
    return runtime


def record_artifact(
    state: dict[str, Any],
    *,
    stage: str,
    produced_by: str,
    artifact_type: str,
    refs: list[str],
    summary: str,
) -> dict[str, Any]:
    runtime = ensure_runtime(state)
    version = int(runtime["artifact_versions"].get(stage, 0)) + 1
    runtime["artifact_versions"][stage] = version
    runtime["stage_status"][stage] = "qa_pending"
    artifact = {
        "artifact_id": f"artifact_{stage}_v{version}_{uuid.uuid4().hex[:6]}",
        "stage": stage,
        "version": version,
        "produced_by": produced_by,
        "artifact_type": artifact_type,
        "refs": refs,
        "summary": summary,
        "qa_status": "pending",
        "created_at": now_iso(),
    }
    runtime["artifacts"].append(artifact)
    runtime["workflow_events"].append({
        "event_id": f"evt_{uuid.uuid4().hex[:10]}",
        "event_type": "workflow.node.exit",
        "stage": stage,
        "timestamp": artifact["created_at"],
        "payload": {"artifact_id": artifact["artifact_id"], "version": version, "produced_by": produced_by},
    })
    runtime = create_checkpoint(
        {**state, "workflow_runtime": runtime},
        stage=stage,
        checkpoint_type="artifact_created",
        artifact_refs=[artifact["artifact_id"]],
    )
    runtime["history"].append({
        "type": "artifact_created",
        "stage": stage,
        "artifact_id": artifact["artifact_id"],
        "version": version,
        "produced_by": produced_by,
        "summary": summary,
        "timestamp": artifact["created_at"],
    })
    return runtime


def apply_qa_result(
    state: dict[str, Any],
    *,
    stage: str,
    result: dict[str, Any],
    next_stage: str,
) -> dict[str, Any]:
    runtime = ensure_runtime(state)
    passed = bool(result.get("passed", False))
    runtime["stage_status"][stage] = "qa_passed" if passed else "qa_failed"
    runtime["current_stage"] = next_stage
    if not passed:
        runtime["retry_counts"][stage] = int(runtime["retry_counts"].get(stage, 0)) + 1
    for artifact in reversed(runtime["artifacts"]):
        if artifact.get("stage") == stage and artifact.get("qa_status") == "pending":
            artifact["qa_status"] = "passed" if passed else "failed"
            artifact["qa_score"] = result.get("score", 0)
            artifact["issues"] = result.get("issues", [])
            break
    runtime["history"].append({
        "type": "qa_result",
        "stage": stage,
        "passed": passed,
        "score": result.get("score", 0),
        "issue_count": len(result.get("issues", [])),
        "next_stage": next_stage,
        "target_stage": result.get("target_stage", stage),
        "timestamp": now_iso(),
    })
    runtime["workflow_events"].append({
        "event_id": f"evt_{uuid.uuid4().hex[:10]}",
        "event_type": "qa.passed" if passed else "qa.failed",
        "stage": stage,
        "timestamp": now_iso(),
        "payload": {
            "score": result.get("score", 0),
            "issue_count": len(result.get("issues", [])),
            "next_stage": next_stage,
            "target_stage": result.get("target_stage", stage),
        },
    })
    runtime = create_checkpoint(
        {**state, "workflow_runtime": runtime},
        stage=stage,
        checkpoint_type="qa_result",
        artifact_refs=[
            artifact.get("artifact_id")
            for artifact in runtime.get("artifacts", [])
            if artifact.get("stage") == stage
        ][-1:],
        status="passed" if passed else "failed",
    )
    if next_stage and next_stage not in TERMINAL_STAGES:
        runtime["stage_status"].setdefault(next_stage, "pending")
        if passed:
            runtime["stage_status"][next_stage] = "ready"
    return runtime


def compact_runtime(runtime: dict[str, Any]) -> dict[str, Any]:
    return {
        "workflow_id": runtime.get("workflow_id", ""),
        "workflow_type": runtime.get("workflow_type", ""),
        "current_stage": runtime.get("current_stage", ""),
        "stage_status": runtime.get("stage_status", {}),
        "retry_counts": runtime.get("retry_counts", {}),
        "artifact_versions": runtime.get("artifact_versions", {}),
        "artifact_count": len(runtime.get("artifacts", [])),
        "event_count": len(runtime.get("workflow_events", [])),
        "command_count": len(runtime.get("command_log", [])),
        "condition_count": len(runtime.get("condition_results", [])),
        "checkpoint_count": len(runtime.get("checkpoints", [])),
        "last_action": runtime.get("last_action", {}),
    }

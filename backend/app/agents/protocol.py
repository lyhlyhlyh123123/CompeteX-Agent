from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any


AGENT_SCHEMAS: dict[str, dict[str, Any]] = {
    "orchestrator": {
        "input_schema": "TaskCreate + current AgentState",
        "output_schema": '{"action": "call_agent|call_tool|route_feedback|finish", "target": string, "payload": object} + workflow_runtime.last_action',
    },
    "planner": {
        "input_schema": "Task metadata + analysis_mode + target_product + competitors",
        "output_schema": "collection_plan.research_plan + analysis_dimensions + qa_policy + workflow_plan",
    },
    "information_collection": {
        "input_schema": "ResearchPlan + qa feedback + uploaded_files + online_survey_responses + ai_interview_sessions",
        "output_schema": "SurveySchema | InterviewGuide | UploadedDocumentEvidence",
    },
    "analysis_integration": {
        "input_schema": "Evidence[] + stage_qa_result",
        "output_schema": "Evidence[] | ClueSnapshot[] | DimensionSummary{} | KnowledgeBase | Claim[] | VerificationResult[] + workflow artifact",
    },
    "writer": {
        "input_schema": "claims[] + knowledge_base + evidences[] + qa_result",
        "output_schema": "markdown report with [evidence_id] citations",
    },
    "qa": {
        "input_schema": "stage output + qa_target + current_stage",
        "output_schema": "stage_qa_result | qa_result {passed,score,issues,next_node,target_stage,comparison} + workflow_runtime QA transition",
    },
}


def now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def action(
    *,
    action_type: str,
    target: str,
    payload: dict[str, Any],
    reason: str,
    source: str = "orchestrator",
) -> dict[str, Any]:
    return {
        "action_id": f"act_{uuid.uuid4().hex[:10]}",
        "action": action_type,
        "target": target,
        "reason": reason,
        "payload": payload,
        "source": source,
        "created_at": now_iso(),
    }


def call_agent_action(source: str, target: str, payload: dict[str, Any], reason: str) -> dict[str, Any]:
    return action(action_type="call_agent", target=target, payload=payload, reason=reason, source=source)


def call_tool_action(source: str, target: str, payload: dict[str, Any], reason: str) -> dict[str, Any]:
    return action(action_type="call_tool", target=target, payload=payload, reason=reason, source=source)


def route_feedback_action(source: str, target: str, payload: dict[str, Any], reason: str) -> dict[str, Any]:
    return action(action_type="route_feedback", target=target, payload=payload, reason=reason, source=source)


def finish_action(source: str, payload: dict[str, Any], reason: str) -> dict[str, Any]:
    return action(action_type="finish", target="final_report", payload=payload, reason=reason, source=source)

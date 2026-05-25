from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any


AGENT_SCHEMAS: dict[str, dict[str, Any]] = {
    "orchestrator": {
        "input_schema": "TaskCreate + current AgentState",
        "output_schema": '{"action": "call_agent|call_tool|route_feedback|finish", "target": string, "payload": object}',
    },
    "planner": {
        "input_schema": "Task metadata + analysis_mode + target_product + competitors",
        "output_schema": "collection_plan.research_plan + analysis_dimensions + qa_policy",
    },
    "survey": {
        "input_schema": "collection_plan.research_plan + survey_qa_result",
        "output_schema": "survey_questions[]",
    },
    "survey_qa": {
        "input_schema": "survey_questions[]",
        "output_schema": "survey_qa_result{passed,score,issues,next_node}",
    },
    "interview": {
        "input_schema": "collection_plan.research_plan + interview_qa_result",
        "output_schema": "interview_guide[]",
    },
    "interview_qa": {
        "input_schema": "interview_guide[]",
        "output_schema": "interview_qa_result{passed,score,issues,next_node}",
    },
    "information_collection": {
        "input_schema": "uploaded_files + online_survey_responses + ai_interview_sessions",
        "output_schema": "uploaded_documents[]",
    },
    "evidence_builder": {
        "input_schema": "uploaded_documents[] + evidences[]",
        "output_schema": "normalized evidences[]",
    },
    "structurer": {
        "input_schema": "evidences[]",
        "output_schema": "knowledge_base{adaptive_schema,competitor_profiles,offering_structures,pricing_models,target_users,user_voices}",
    },
    "analyst": {
        "input_schema": "knowledge_base + evidences[] + qa_result",
        "output_schema": "claims[] with evidence_ids",
    },
    "writer": {
        "input_schema": "claims[] + knowledge_base + evidences[] + qa_result",
        "output_schema": "markdown report with [evidence_id] citations",
    },
    "qa": {
        "input_schema": "claims[] + report + knowledge_base + evidences[]",
        "output_schema": "qa_result{passed,score,issues,next_node,comparison}",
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

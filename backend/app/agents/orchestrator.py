from datetime import datetime, timezone

from app.agents.state import AgentState


def _ts() -> str:
    return datetime.now(timezone.utc).isoformat()


async def run_design(state: AgentState) -> AgentState:
    action = {
        "action_type": "dispatch_graph",
        "workflow": "survey_first_design",
        "task_id": state["task_id"],
        "target_product": state["target_product"],
        "mode": state["analysis_mode"],
        "next_agents": ["planner", "survey", "survey_qa", "interview", "interview_qa"],
        "message_contract": "AgentState JSON + events[] + QA next_node routing",
        "tools": ["llm.json_chat"],
    }
    return {
        "events": [
            {
                "agent": "orchestrator",
                "type": "action",
                "content": "Main Agent 接收任务，按调研优先 DAG 调度 Planner、Survey、Interview 和 QA。",
                "timestamp": _ts(),
                "action": action,
            },
            {
                "agent": "orchestrator",
                "type": "handoff",
                "content": "结构化调度完成，交给 Planner Agent 生成调研方案。",
                "timestamp": _ts(),
            },
        ],
        "current_agent": "orchestrator",
    }


async def run_analysis(state: AgentState) -> AgentState:
    action = {
        "action_type": "dispatch_graph",
        "workflow": "evidence_to_report_analysis",
        "task_id": state["task_id"],
        "target_product": state["target_product"],
        "mode": state["analysis_mode"],
        "next_agents": ["evidence_builder", "structurer", "analyst", "writer", "qa"],
        "message_contract": "Evidence[] -> KnowledgeBase JSON -> Claim[] -> Report Markdown -> QAResult",
        "tools": ["parse_uploaded_file", "llm.json_chat", "qa_policy_checker"],
    }
    return {
        "events": [
            {
                "agent": "orchestrator",
                "type": "action",
                "content": "Main Agent 检测到已有上传资料，调度 Evidence、Structurer、Analyst、Writer 和 QA。",
                "timestamp": _ts(),
                "action": action,
            },
            {
                "agent": "orchestrator",
                "type": "handoff",
                "content": "结构化调度完成，交给 Evidence Builder 构建证据库。",
                "timestamp": _ts(),
            },
        ],
        "current_agent": "orchestrator",
    }

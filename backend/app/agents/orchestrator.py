from datetime import datetime, timedelta, timezone

from app.agents.protocol import call_agent_action
from app.agents.state import AgentState


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


async def run_design(state: AgentState) -> AgentState:
    action = call_agent_action(
        "orchestrator",
        "planner",
        {
            "task_id": state["task_id"],
            "workflow": "survey_first_design",
            "mode": state["analysis_mode"],
            "target_product": state["target_product"],
            "competitors": state["competitors"],
            "next_agents": ["planner", "survey", "survey_qa", "interview", "interview_qa"],
            "message_contract": "AgentState JSON + Main Agent Action Protocol",
            "tools": ["llm.json_chat"],
        },
        "新建竞品分析任务需要先生成调研计划。",
    )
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
    action = call_agent_action(
        "orchestrator",
        "evidence_builder",
        {
            "task_id": state["task_id"],
            "workflow": "evidence_to_report_analysis",
            "mode": state["analysis_mode"],
            "target_product": state["target_product"],
            "evidence_count": len(state.get("evidences", [])),
            "next_agents": ["evidence_builder", "structurer", "analyst", "writer", "qa"],
            "message_contract": "Evidence[] -> KnowledgeBase JSON -> Claim[] -> Report Markdown -> QAResult",
            "tools": ["parse_uploaded_file", "llm.json_chat", "qa_policy_checker"],
        },
        "用户已确认开始分析，需要把资料转成证据、知识、结论和报告。",
    )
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

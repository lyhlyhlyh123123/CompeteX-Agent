from __future__ import annotations

from app.agents.feedback import issue_summary
from app.agents.protocol import call_agent_action, finish_action, route_feedback_action
from app.agents.state import AgentState
from app.agents.workflow import (
    build_analysis_workflow_plan,
    get_stage,
    initialize_runtime,
    now_iso,
    owner_for_stage,
    record_action,
    record_condition_result,
    record_workflow_event,
)


def _stage_owner(state: AgentState, stage: str) -> str:
    return owner_for_stage(state.get("workflow_plan", {}), stage)


def _dispatch_payload(state: AgentState, stage: str) -> dict:
    stage_def = get_stage(state.get("workflow_plan", {}), stage)
    return {
        "task_id": state["task_id"],
        "workflow_id": (state.get("workflow_plan") or {}).get("workflow_id", ""),
        "workflow": (state.get("workflow_plan") or {}).get("workflow_type", ""),
        "stage": stage,
        "input_refs": stage_def.get("input_refs", []),
        "output_refs": stage_def.get("output_refs", []),
        "qa_target": stage_def.get("qa_target", ""),
        "output_schema": stage_def.get("output_schema", ""),
        "retry_count": (state.get("workflow_runtime") or {}).get("retry_counts", {}).get(stage, 0),
        "message_contract": "SubAgent must read AgentState, produce the stage artifact, then hand off to QA.",
    }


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
            "message_contract": "Main Agent Action Protocol + AgentState JSON",
            "required_output": ["research_plan", "workflow_plan"],
            "tools": ["llm.json_chat"],
        },
        "新建竞品分析任务，Main Agent 调用 Planner 生成调研计划和可执行状态机。",
    )
    runtime = record_action(state, action)
    return {
        "workflow_runtime": runtime,
        "events": [
            {
                "agent": "orchestrator",
                "type": "action",
                "content": "Main Agent 接收新任务，发出指令：调用 Planner 生成 research_plan 和 workflow_plan。",
                "timestamp": now_iso(),
                "action": action,
            },
            {
                "agent": "orchestrator",
                "type": "handoff",
                "content": "Orchestrator -> Planner：请规划调研目标、问卷/访谈重点和设计阶段状态机。",
                "timestamp": now_iso(),
            },
        ],
        "current_agent": "orchestrator",
    }


async def run_analysis(state: AgentState) -> AgentState:
    plan = build_analysis_workflow_plan(state)
    runtime = initialize_runtime(plan, current_stage="evidence_normalization")
    dispatch_state = {
        **state,
        "workflow_plan": plan,
        "workflow_runtime": runtime,
        "current_stage": "evidence_normalization",
    }
    action = call_agent_action(
        "orchestrator",
        "analysis_integration",
        {
            **_dispatch_payload(dispatch_state, "evidence_normalization"),
            "mode": state["analysis_mode"],
            "target_product": state["target_product"],
            "evidence_count": len(state.get("evidences", [])),
            "tools": ["chunk_processor.split_evidence", "context.select_clues", "llm.json_chat", "schema_guard.validate"],
        },
        "用户确认开始分析，Main Agent 初始化分析状态机并调用 evidence_normalization 阶段。",
    )
    runtime = record_action(dispatch_state, action)
    return {
        "workflow_plan": plan,
        "workflow_runtime": runtime,
        "current_stage": "evidence_normalization",
        "events": [
            {
                "agent": "orchestrator",
                "type": "action",
                "content": "Main Agent 初始化分析 workflow_plan，发出第一条子 Agent 指令：analysis_integration:evidence_normalization。",
                "timestamp": now_iso(),
                "action": action,
            },
            {
                "agent": "orchestrator",
                "type": "handoff",
                "content": "Orchestrator -> Analysis Integration：执行 evidence_normalization，并在产物完成后交给 QA。",
                "timestamp": now_iso(),
            },
        ],
        "current_agent": "orchestrator",
    }


async def dispatch_after_qa(state: AgentState) -> AgentState:
    stage = state.get("current_stage", "")
    qa_result = state.get("stage_qa_result", {}) or {}
    stage_def = get_stage(state.get("workflow_plan", {}), stage)
    edge_type = stage_def.get("edge_type", "conditional")

    if stage in {"design_complete", "final_report", "pending_review"}:
        runtime = record_condition_result(
            state,
            stage=stage,
            condition_name="terminal_stage",
            passed=True,
            edge_type="direct",
            selected_target=stage,
            details={"qa_score": qa_result.get("score", 0)},
        )
        action = finish_action(
            "orchestrator",
            {
                "task_id": state["task_id"],
                "stage": stage,
                "qa_score": qa_result.get("score", 0),
            },
            f"状态机进入终态 {stage}，Main Agent 结束当前工作流。",
        )
        runtime = record_action({**state, "workflow_runtime": runtime}, action)
        return {
            "workflow_runtime": runtime,
            "events": [
                {
                    "agent": "orchestrator",
                    "type": "action",
                    "content": f"Main Agent 确认流程进入终态：{stage}。",
                    "timestamp": now_iso(),
                    "action": action,
                }
            ],
            "current_agent": "orchestrator",
        }

    if qa_result.get("forced_stop"):
        runtime = record_condition_result(
            state,
            stage=stage,
            condition_name="retry_exceeded",
            passed=True,
            edge_type=edge_type,
            selected_target="final_report",
            details={
                "score": qa_result.get("score", 0),
                "issue_count": len(qa_result.get("issues", [])),
                "forced_stop": True,
            },
        )
        action = finish_action(
            "orchestrator",
            {
                "task_id": state["task_id"],
                "stage": stage,
                "qa_score": qa_result.get("score", 0),
                "issues": qa_result.get("issues", []),
            },
            "QA 重试次数已达到上限，Main Agent 停止本轮分析并保留问题。",
        )
        runtime = record_action({**state, "workflow_runtime": runtime}, action)
        return {
            "workflow_runtime": runtime,
            "status": "failed",
            "events": [
                {
                    "agent": "orchestrator",
                    "type": "action",
                    "content": f"Main Agent 停止流程：{stage} 达到最大重试次数。反馈：{issue_summary(qa_result.get('issues', []), limit=3)}",
                    "timestamp": now_iso(),
                    "action": action,
                }
            ],
            "current_agent": "orchestrator",
        }

    target = _stage_owner(state, stage)
    if not target:
        runtime = record_condition_result(
            state,
            stage=stage,
            condition_name="owner_agent_missing",
            passed=False,
            edge_type=edge_type,
            selected_target="final_report",
            details={"stage": stage},
        )
        action = finish_action(
            "orchestrator",
            {"task_id": state["task_id"], "stage": stage},
            f"状态机没有找到 {stage} 的 owner_agent，流程结束。",
        )
        runtime = record_action({**state, "workflow_runtime": runtime}, action)
        return {
            "workflow_runtime": runtime,
            "events": [
                {
                    "agent": "orchestrator",
                    "type": "action",
                    "content": f"Main Agent 未找到阶段 {stage} 的子 Agent，流程结束。",
                    "timestamp": now_iso(),
                    "action": action,
                }
            ],
            "current_agent": "orchestrator",
        }

    if qa_result and not qa_result.get("passed", True) and not qa_result.get("forced_forward"):
        condition_runtime = record_condition_result(
            state,
            stage=stage,
            condition_name="qa_failed_retry_available",
            passed=True,
            edge_type=edge_type,
            selected_target=target,
            details={
                "qa_score": qa_result.get("score", 0),
                "issue_count": len(qa_result.get("issues", [])),
                "target_stage": qa_result.get("target_stage", stage),
                "retry_count": (state.get("workflow_runtime") or {}).get("retry_counts", {}).get(stage, 0),
            },
        )
        action = route_feedback_action(
            "orchestrator",
            target,
            {
                **_dispatch_payload(state, stage),
                "feedback": {
                    "score": qa_result.get("score", 0),
                    "issues": qa_result.get("issues", []),
                    "feedback_summary": issue_summary(qa_result.get("issues", [])),
                    "source_stage": qa_result.get("stage", ""),
                    "target_stage": qa_result.get("target_stage", stage),
                    "comparison": qa_result.get("comparison", {}),
                },
            },
            f"QA 未通过，Main Agent 将 {stage} 带反馈打回 {target}。",
        )
        content = f"Main Agent 收到 QA 打回，调度 {target}:{stage} 重做。反馈：{issue_summary(qa_result.get('issues', []), limit=3)}"
    else:
        condition_runtime = record_condition_result(
            state,
            stage=stage,
            condition_name="qa_passed_or_stage_ready",
            passed=True,
            edge_type=edge_type,
            selected_target=target,
            details={
                "qa_score": qa_result.get("score", 0),
                "qa_passed": qa_result.get("passed", True),
                "input_refs": stage_def.get("input_refs", []),
                "output_refs": stage_def.get("output_refs", []),
            },
        )
        action = call_agent_action(
            "orchestrator",
            target,
            _dispatch_payload(state, stage),
            f"QA 通过或阶段就绪，Main Agent 调用 {target}:{stage}。",
        )
        content = f"Main Agent 根据状态机调度下一步：{target}:{stage}。"

    runtime = record_action({**state, "workflow_runtime": condition_runtime}, action)
    runtime = record_workflow_event(
        {**state, "workflow_runtime": runtime},
        event_type="workflow.command.dispatched",
        stage=stage,
        payload={"target": target, "action": action.get("action", ""), "edge_type": edge_type},
    )
    return {
        "workflow_runtime": runtime,
        "events": [
            {
                "agent": "orchestrator",
                "type": "action",
                "content": content,
                "timestamp": now_iso(),
                "action": action,
            },
            {
                "agent": "orchestrator",
                "type": "handoff",
                "content": f"Orchestrator -> {target}：执行 {stage}，完成后交给 QA。",
                "timestamp": now_iso(),
            },
        ],
        "current_agent": "orchestrator",
    }

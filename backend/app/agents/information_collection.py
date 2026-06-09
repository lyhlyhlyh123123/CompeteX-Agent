from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from app.agents import collection_interview, collection_survey, dev_data_augmenter, web_discovery
from app.agents.protocol import call_agent_action
from app.agents.state import AgentState
from app.agents.workflow import (
    output_schema_for_stage,
    qa_target_for_stage,
    record_artifact,
    record_stage_started,
)


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _target_stage(state: AgentState) -> str:
    stage = state.get("current_stage") or "survey_generation"
    if stage not in {"survey_generation", "interview_generation", "web_discovery"}:
        return "survey_generation"
    return stage


def _rewrite_events(raw_events: list[dict], *, stage: str, qa_target: str, output_schema: str) -> list[dict]:
    events: list[dict] = []
    for index, event in enumerate(raw_events, start=1):
        rewritten = dict(event)
        rewritten["agent"] = "information_collection"
        rewritten["stage"] = stage
        rewritten["sequence_in_stage"] = index
        if rewritten.get("type") == "handoff":
            rewritten["route"] = "qa"
            rewritten["content"] = f"{stage} 阶段产物已生成，交给统一 QA Agent 检查。"
            rewritten["action"] = call_agent_action(
                "information_collection",
                "qa",
                {
                    "qa_target": qa_target,
                    "target_stage": stage,
                    "output_schema": output_schema,
                },
                rewritten["content"],
            )
        events.append(rewritten)
    return events


async def run(state: AgentState) -> AgentState:
    stage = _target_stage(state)
    runtime = record_stage_started(state, stage, "information_collection")
    fallback_map = {"survey_generation": ("survey", "SurveySchema"), "interview_generation": ("interview", "InterviewGuide"), "web_discovery": ("evidence", "Evidence[]")}
    qa_fallback, schema_fallback = fallback_map.get(stage, ("evidence", "Evidence[]"))
    qa_target = qa_target_for_stage(state.get("workflow_plan", {}), stage, qa_fallback)
    output_schema = output_schema_for_stage(state.get("workflow_plan", {}), stage, schema_fallback)
    if stage == "survey_generation":
        if not state.get("need_survey", False):
            runtime = record_artifact(
                {**state, "workflow_runtime": runtime},
                stage=stage,
                produced_by="information_collection",
                artifact_type=output_schema,
                refs=[],
                summary="任务未启用问卷，阶段以空产物通过 QA 记录。",
            )
            return {
                "current_agent": "information_collection",
                "current_stage": "survey_generation",
                "qa_target": qa_target,
                "stage_qa_result": {},
                "workflow_runtime": runtime,
                "events": [
                    {
                        "agent": "information_collection",
                        "stage": "survey_generation",
                        "type": "skipped",
                        "content": "任务未启用问卷，survey_generation 阶段跳过并交给 QA 记录通过。",
                        "timestamp": _ts(),
                    }
                ],
            }
        result = await collection_survey.run(state)
        runtime = record_artifact(
            {**state, "workflow_runtime": runtime},
            stage=stage,
            produced_by="information_collection",
            artifact_type=output_schema,
            refs=["survey_questions"],
            summary=f"生成 {len(result.get('survey_questions', []))} 道可填写问卷题。",
        )
        return {
            "survey_questions": result.get("survey_questions", []),
            "schema_issues": result.get("schema_issues", []),
            "current_agent": "information_collection",
            "current_stage": "survey_generation",
            "qa_target": qa_target,
            "stage_qa_result": {},
            "workflow_runtime": runtime,
            "events": _rewrite_events(result.get("events", []), stage="survey_generation", qa_target=qa_target, output_schema=output_schema),
        }

    if stage == "web_discovery":
        result, syn_evidences = await asyncio.gather(
            web_discovery.run(state),
            dev_data_augmenter.augment(state),
        )
        base_evidences = result.get("evidences", state.get("evidences", []))
        aug_events: list[dict] = []
        if syn_evidences:
            syn_survey = sum(1 for e in syn_evidences if e.get("source_type") == "survey_response")
            syn_interview = sum(1 for e in syn_evidences if e.get("source_type") == "ai_interview")
            aug_events.append({
                "agent": "information_collection",
                "type": "output",
                "content": f"dev_data_augmenter: 生成 {syn_survey} 条模拟问卷 + {syn_interview} 条模拟访谈",
                "timestamp": _ts(),
            })
            base_evidences = base_evidences + syn_evidences

        runtime = record_artifact(
            {**state, "workflow_runtime": runtime},
            stage=stage,
            produced_by="information_collection",
            artifact_type=output_schema,
            refs=["evidences"],
            summary=result.get("events", [{}])[0].get("content", "web_discovery 阶段完成。") if result.get("events") else "web_discovery 阶段完成。",
        )
        return {
            "evidences": base_evidences,
            "current_agent": "information_collection",
            "current_stage": "web_discovery",
            "qa_target": qa_target,
            "stage_qa_result": {},
            "workflow_runtime": runtime,
            "events": _rewrite_events(result.get("events", []) + aug_events, stage="web_discovery", qa_target=qa_target, output_schema=output_schema),
        }

    if not state.get("need_interview", False):
        runtime = record_artifact(
            {**state, "workflow_runtime": runtime},
            stage=stage,
            produced_by="information_collection",
            artifact_type=output_schema,
            refs=[],
            summary="任务未启用访谈，阶段以空产物通过 QA 记录。",
        )
        return {
            "current_agent": "information_collection",
            "current_stage": "interview_generation",
            "qa_target": qa_target,
            "stage_qa_result": {},
            "workflow_runtime": runtime,
            "events": [
                {
                    "agent": "information_collection",
                    "stage": "interview_generation",
                    "type": "skipped",
                    "content": "任务未启用访谈，interview_generation 阶段跳过并交给 QA 记录通过。",
                    "timestamp": _ts(),
                }
            ],
        }
    result = await collection_interview.run(state)
    runtime = record_artifact(
        {**state, "workflow_runtime": runtime},
        stage=stage,
        produced_by="information_collection",
        artifact_type=output_schema,
        refs=["interview_guide"],
        summary=f"生成 {len(result.get('interview_guide', []))} 条访谈问题和追问。",
    )
    return {
        "interview_guide": result.get("interview_guide", []),
        "schema_issues": result.get("schema_issues", []),
        "current_agent": "information_collection",
        "current_stage": "interview_generation",
        "qa_target": qa_target,
        "stage_qa_result": {},
        "workflow_runtime": runtime,
        "events": _rewrite_events(result.get("events", []), stage="interview_generation", qa_target=qa_target, output_schema=output_schema),
    }

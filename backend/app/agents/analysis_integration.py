from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.agents import analysis_claims, analysis_clues, analysis_evidence, analysis_knowledge, analysis_reduce, analysis_verifier
from app.agents.feedback import collect_stage_feedback, feedback_event
from app.agents.protocol import call_agent_action
from app.agents.state import AgentState
from app.agents.workflow import (
    output_schema_for_stage,
    qa_target_for_stage,
    record_artifact,
    record_stage_started,
)


STAGES = {
    "evidence_normalization",
    "clue_snapshot",
    "dimension_reduce",
    "knowledge_structuring",
    "claim_generation",
    "claim_verification",
}


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _target_stage(state: AgentState) -> str:
    stage = state.get("current_stage") or "evidence_normalization"
    return stage if stage in STAGES else "evidence_normalization"


def _qa_target(stage: str) -> str:
    return {
        "evidence_normalization": "evidence",
        "clue_snapshot": "clue_snapshot",
        "dimension_reduce": "dimension_summary",
        "knowledge_structuring": "knowledge",
        "claim_generation": "claims",
        "claim_verification": "verification",
    }[stage]


def _output_schema(stage: str) -> str:
    return {
        "evidence_normalization": "Evidence[]",
        "clue_snapshot": "ClueSnapshot[]",
        "dimension_reduce": "DimensionSummary{}",
        "knowledge_structuring": "KnowledgeBase",
        "claim_generation": "Claim[]",
        "claim_verification": "VerificationResult[]",
    }[stage]


def _artifact_refs(stage: str) -> list[str]:
    return {
        "evidence_normalization": ["evidences", "evidence_chunks"],
        "clue_snapshot": ["clue_snapshots"],
        "dimension_reduce": ["dimension_summaries"],
        "knowledge_structuring": ["knowledge_base"],
        "claim_generation": ["claims"],
        "claim_verification": ["verification_results", "claims"],
    }[stage]


def _artifact_summary(stage: str, result: dict, state: AgentState) -> str:
    if stage == "evidence_normalization":
        return f"标准化 {len(result.get('evidences', state.get('evidences', [])))} 条 Evidence，生成 {len(result.get('evidence_chunks', state.get('evidence_chunks', [])))} 个文本块。"
    if stage == "clue_snapshot":
        return f"生成 {len(result.get('clue_snapshots', state.get('clue_snapshots', [])))} 份局部线索快照。"
    if stage == "dimension_reduce":
        return f"聚合 {len(result.get('dimension_summaries', state.get('dimension_summaries', {})))} 个分析维度摘要。"
    if stage == "knowledge_structuring":
        kb = result.get("knowledge_base", state.get("knowledge_base", {})) or {}
        return f"填充结构化知识 Schema，共 {len(kb.keys())} 类知识对象。"
    if stage == "claim_generation":
        return f"生成 {len(result.get('claims', state.get('claims', [])))} 条 Claim / SWOT / 建议。"
    return f"完成 {len(result.get('verification_results', state.get('verification_results', [])))} 条 Claim 支撑性核验。"


def _rewrite_events(raw_events: list[dict], *, stage: str, qa_target: str | None = None, output_schema: str | None = None) -> list[dict]:
    events: list[dict] = []
    qa_target = qa_target or _qa_target(stage)
    output_schema = output_schema or _output_schema(stage)
    for index, event in enumerate(raw_events, start=1):
        rewritten = dict(event)
        rewritten["agent"] = "analysis_integration"
        rewritten["stage"] = stage
        rewritten["sequence_in_stage"] = index
        if rewritten.get("type") == "handoff":
            rewritten["route"] = "qa"
            rewritten["content"] = f"{stage} 阶段产物已生成，交给统一 QA Agent 检查。"
            rewritten["action"] = call_agent_action(
                "analysis_integration",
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


def _with_feedback_event(state: AgentState, stage: str, events: list[dict]) -> list[dict]:
    feedback = collect_stage_feedback(state, stage)
    event = feedback_event("analysis_integration", stage, feedback, _ts())
    return ([event] if event else []) + events


async def run(state: AgentState) -> AgentState:
    stage = _target_stage(state)
    runtime = record_stage_started(state, stage, "analysis_integration")
    qa_target = qa_target_for_stage(state.get("workflow_plan", {}), stage, _qa_target(stage))
    output_schema = output_schema_for_stage(state.get("workflow_plan", {}), stage, _output_schema(stage))
    if stage == "evidence_normalization":
        result = await analysis_evidence.run(state)
        runtime = record_artifact(
            {**state, "workflow_runtime": runtime},
            stage=stage,
            produced_by="analysis_integration",
            artifact_type=output_schema,
            refs=_artifact_refs(stage),
            summary=_artifact_summary(stage, result, state),
        )
        return {
            "evidences": result.get("evidences", state.get("evidences", [])),
            "evidence_chunks": result.get("evidence_chunks", state.get("evidence_chunks", [])),
            "current_agent": "analysis_integration",
            "current_stage": stage,
            "qa_target": qa_target,
            "stage_qa_result": {},
            "workflow_runtime": runtime,
            "events": _with_feedback_event(state, stage, _rewrite_events(result.get("events", []), stage=stage, qa_target=qa_target, output_schema=output_schema)),
        }

    if stage == "clue_snapshot":
        result = await analysis_clues.run(state)
        runtime = record_artifact(
            {**state, "workflow_runtime": runtime},
            stage=stage,
            produced_by="analysis_integration",
            artifact_type=output_schema,
            refs=_artifact_refs(stage),
            summary=_artifact_summary(stage, result, state),
        )
        return {
            "clue_snapshots": result.get("clue_snapshots", state.get("clue_snapshots", [])),
            "current_agent": "analysis_integration",
            "current_stage": stage,
            "qa_target": qa_target,
            "stage_qa_result": {},
            "workflow_runtime": runtime,
            "events": _with_feedback_event(state, stage, _rewrite_events(result.get("events", []), stage=stage, qa_target=qa_target, output_schema=output_schema)),
        }

    if stage == "dimension_reduce":
        result = await analysis_reduce.run(state)
        runtime = record_artifact(
            {**state, "workflow_runtime": runtime},
            stage=stage,
            produced_by="analysis_integration",
            artifact_type=output_schema,
            refs=_artifact_refs(stage),
            summary=_artifact_summary(stage, result, state),
        )
        return {
            "dimension_summaries": result.get("dimension_summaries", state.get("dimension_summaries", {})),
            "current_agent": "analysis_integration",
            "current_stage": stage,
            "qa_target": qa_target,
            "stage_qa_result": {},
            "workflow_runtime": runtime,
            "events": _with_feedback_event(state, stage, _rewrite_events(result.get("events", []), stage=stage, qa_target=qa_target, output_schema=output_schema)),
        }

    if stage == "knowledge_structuring":
        result = await analysis_knowledge.run(state)
        runtime = record_artifact(
            {**state, "workflow_runtime": runtime},
            stage=stage,
            produced_by="analysis_integration",
            artifact_type=output_schema,
            refs=_artifact_refs(stage),
            summary=_artifact_summary(stage, result, state),
        )
        return {
            "knowledge_base": result.get("knowledge_base", state.get("knowledge_base", {})),
            "schema_issues": result.get("schema_issues", []),
            "current_agent": "analysis_integration",
            "current_stage": stage,
            "qa_target": qa_target,
            "stage_qa_result": {},
            "workflow_runtime": runtime,
            "events": _with_feedback_event(state, stage, _rewrite_events(result.get("events", []), stage=stage, qa_target=qa_target, output_schema=output_schema)),
        }

    if stage == "claim_generation":
        result = await analysis_claims.run(state)
        runtime = record_artifact(
            {**state, "workflow_runtime": runtime},
            stage=stage,
            produced_by="analysis_integration",
            artifact_type=output_schema,
            refs=_artifact_refs(stage),
            summary=_artifact_summary(stage, result, state),
        )
        return {
            "claims": result.get("claims", state.get("claims", [])),
            "schema_issues": result.get("schema_issues", []),
            "swot": result.get("swot"),
            "comparison_matrix": result.get("comparison_matrix"),
            "current_agent": "analysis_integration",
            "current_stage": stage,
            "qa_target": qa_target,
            "stage_qa_result": {},
            "workflow_runtime": runtime,
            "events": _rewrite_events(result.get("events", []), stage=stage, qa_target=qa_target, output_schema=output_schema),
        }

    result = await analysis_verifier.run(state)
    runtime = record_artifact(
        {**state, "workflow_runtime": runtime},
        stage=stage,
        produced_by="analysis_integration",
        artifact_type=output_schema,
        refs=_artifact_refs(stage),
        summary=_artifact_summary(stage, result, state),
    )
    return {
        "claims": result.get("claims", state.get("claims", [])),
        "verification_results": result.get("verification_results", state.get("verification_results", [])),
        "current_agent": "analysis_integration",
        "current_stage": stage,
        "qa_target": qa_target,
        "stage_qa_result": {},
        "workflow_runtime": runtime,
        "events": _with_feedback_event(state, stage, _rewrite_events(result.get("events", []), stage=stage, qa_target=qa_target, output_schema=output_schema)),
    }

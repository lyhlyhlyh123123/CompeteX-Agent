from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.services.llm_service import LLMService
from app.tools.context_tools import clue_context, group_clues_by_dimension, select_clues


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _fallback_summary(dimension: str, clues: list[dict]) -> dict:
    evidence_ids = []
    themes = []
    for clue in clues:
        evidence_ids.extend(clue.get("evidence_ids", []))
        if clue.get("summary"):
            themes.append(clue["summary"])
    return {
        "dimension": dimension,
        "summary": "；".join(themes[:5]) or "当前维度暂无足够线索。",
        "key_findings": themes[:5],
        "evidence_ids": sorted(set(evidence_ids))[:10],
        "source_count": len({eid for eid in evidence_ids if eid}),
        "limitations": "该摘要仅基于当前已收集资料的局部线索快照。",
    }


async def run(state: AgentState) -> AgentState:
    snapshots = state.get("clue_snapshots", [])
    clues = [clue for snapshot in snapshots for clue in snapshot.get("clues", [])]
    grouped = group_clues_by_dimension(clues)
    dimensions = (
        ["offering_structure", "pricing", "target_users", "user_voices", "roadmap_suggestions"]
        if state["analysis_mode"] == "product_manager"
        else ["market_opportunity", "positioning_matrix", "business_model", "target_users", "user_voices", "mvp_suggestions"]
    )
    summaries: dict[str, dict] = {}
    traces = []
    selection_traces = []
    for dimension in dimensions:
        selected, selection_trace = select_clues(
            grouped.get(dimension, []) or clues,
            dimension=dimension,
            query=f"{state['industry']} {dimension} {state.get('analysis_goal', '')}",
            top_k=20,
        )
        if not selected:
            selected = clues[:10]
        selection_traces.append(selection_trace)
        fallback = _fallback_summary(dimension, selected)
        if not fallback["evidence_ids"]:
            fallback["evidence_ids"] = [
                ev.get("source_id")
                for ev in state.get("evidences", [])[:3]
                if ev.get("source_id")
            ]
        system_prompt = """你是 CompeteX-Agent 的 Analysis Integration Agent，当前执行 dimension_reduce 阶段。
你的任务是把同一分析维度下的 clue 聚合成高密度维度摘要，不写报告。
只能输出 JSON：
{
  "dimension": "",
  "summary": "",
  "key_findings": [],
  "evidence_ids": [],
  "source_count": 0,
  "limitations": ""
}
规则：
1. evidence_ids 只能来自输入 clue。
2. 不能新增输入中没有的事实。
3. 如果线索不足，必须在 limitations 里说明。"""
        user_prompt = f"""维度：{dimension}
任务：{state['target_product']} vs {', '.join(state['competitors'])}
线索：
{clue_context(selected, max_chars_per_item=500)}"""
        result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=3072)
        summary = result if isinstance(result, dict) else fallback
        summary.setdefault("dimension", dimension)
        valid_ids = set(fallback["evidence_ids"])
        summary["evidence_ids"] = [eid for eid in summary.get("evidence_ids", []) if eid in valid_ids]
        if not summary.get("evidence_ids"):
            summary["evidence_ids"] = fallback["evidence_ids"]
        if not summary.get("key_findings"):
            summary["key_findings"] = fallback["key_findings"]
        if not summary.get("summary"):
            summary["summary"] = fallback["summary"]
        summary["source_count"] = len(set(summary.get("evidence_ids", [])))
        summaries[dimension] = summary
        traces.append(trace)

    events = [
        {
            "agent": "analysis_integration",
            "type": "thought",
            "content": f"Reduce 阶段开始：将 {len(clues)} 条 clue 按 {len(dimensions)} 个维度聚合。",
            "timestamp": _ts(),
        },
        *[
            {
                "agent": "analysis_integration",
                "type": "tool_call",
                "content": f"context.select_clues 为 {trace['input_json']['dimension']} 选择 {trace['output_json']['selected_count']} 条线索。",
                "timestamp": _ts(),
                "tool_trace": trace,
            }
            for trace in selection_traces
        ],
        *[
            {
                "agent": "analysis_integration",
                "type": "tool_call",
                "content": f"dimension_reduce 已生成 {dimension} 摘要。",
                "timestamp": _ts(),
                "tool_trace": trace,
            }
            for dimension, trace in zip(dimensions, traces)
        ],
        {
            "agent": "analysis_integration",
            "type": "output",
            "content": f"已生成 {len(summaries)} 个维度摘要，后续 Slot Filling 将基于这些摘要填充知识 Schema。",
            "timestamp": _ts(),
        },
        {
            "agent": "analysis_integration",
            "type": "handoff",
            "content": "dimension_reduce 阶段完成，交给统一 QA Agent 检查维度摘要。",
            "timestamp": _ts(),
        },
    ]
    return {
        "dimension_summaries": summaries,
        "events": events,
        "current_agent": "analysis_integration",
    }

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.agents.feedback import collect_stage_feedback, feedback_event, feedback_prompt
from app.agents.schema_guard import validate_claims
from app.agents.state import AgentState
from app.agents.task_schema import default_dimension, dimension_label, dimension_names, get_task_schema
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _summary_text(state: AgentState, dimension: str) -> str:
    summary = state.get("dimension_summaries", {}).get(dimension, {})
    return summary.get("summary", "") or "当前维度证据不足，只能形成低置信度线索。"


def _summary_ids(state: AgentState, dimension: str) -> list[str]:
    return state.get("dimension_summaries", {}).get(dimension, {}).get("evidence_ids", [])[:3]


def _fallback_claims(state: AgentState, feedback: dict | None = None) -> list[dict]:
    target = state["target_product"]
    competitors = state.get("competitors", [])
    dims = [
        dim for dim in dimension_names(state)
        if state.get("dimension_summaries", {}).get(dim, {}).get("evidence_ids")
    ]
    if not dims:
        dims = [
            dim for dim, summary in state.get("dimension_summaries", {}).items()
            if isinstance(summary, dict) and summary.get("evidence_ids")
        ]
    rework_note = ""
    if feedback and feedback.get("has_feedback"):
        rework_note = " 本结论已根据 QA / Verifier 反馈收窄表述。"
    claims = []
    for index, dimension in enumerate(dims, start=1):
        ids = _summary_ids(state, dimension)
        if not ids:
            continue
        summary_text = _summary_text(state, dimension)
        label = dimension_label(state, dimension)
        claims.append({
            "claim_id": f"claim_{index:03d}",
            "dimension": dimension,
            "claim": f"当前证据显示，「{label}」维度存在以下可复核线索：{summary_text[:180]}",
            "reasoning": summary_text,
            "competitors_involved": [target, *competitors],
            "evidence_ids": ids,
            "confidence": 0.62,
            "limitations": f"该结论来自当前 Evidence、Clue Snapshot 和维度摘要，不能代表全部用户或市场。{rework_note}".strip(),
        })
    if not claims:
        ids = [ev.get("source_id") for ev in state.get("evidences", [])[:2] if ev.get("source_id")]
        claims.append({
            "claim_id": "claim_001",
            "dimension": default_dimension(state),
            "claim": "当前证据不足，只能形成低置信度分析线索，不能输出确定性竞品判断。",
            "reasoning": "缺少可聚合的维度摘要，系统保守输出低置信度结论。",
            "competitors_involved": [target, *competitors],
            "evidence_ids": ids,
            "confidence": 0.3,
            "limitations": "需要补充更多问卷、AI 访谈或上传资料后再生成强结论。",
        })
    return claims


def _valid_evidence_refs(state: AgentState) -> list[dict]:
    return [
        {
            "source_id": ev.get("source_id"),
            "competitor": ev.get("competitor"),
            "dimension": ev.get("dimension"),
            "source_type": ev.get("source_type"),
            "url": ev.get("url", ""),
            "title": ev.get("title", ""),
        }
        for ev in state.get("evidences", [])
        if ev.get("source_id")
    ]


async def run(state: AgentState) -> AgentState:
    stage = "claim_generation"
    feedback = collect_stage_feedback(state, stage)
    fallback = {"claims": _fallback_claims(state, feedback)}
    dim_enum = "/".join(dimension_names(state)) or default_dimension(state)
    system_prompt = f"""你是 CompeteX-Agent 的 Analysis Integration Agent，当前执行 claim_generation。
请基于 task_schema、Dimension Summaries、KnowledgeBase 和 QA/Verifier 反馈生成 Claim、SWOT 或建议，不写报告。

只能输出 JSON：
{{
  "claims": [
    {{
      "claim_id": "claim_001",
      "dimension": "{dim_enum}",
      "claim": "中文结论",
      "reasoning": "基于维度摘要和证据的推理",
      "competitors_involved": [],
      "evidence_ids": [],
      "confidence": 0.0,
      "limitations": ""
    }}
  ],
  "swot": {{
    "strengths": [{{"point": "优势描述", "evidence_ids": []}}],
    "weaknesses": [{{"point": "劣势描述", "evidence_ids": []}}],
    "opportunities": [{{"point": "机会描述", "evidence_ids": []}}],
    "threats": [{{"point": "威胁描述", "evidence_ids": []}}]
  }},
  "comparison_matrix": {{
    "dimensions": ["对比维度1", "对比维度2"],
    "rows": [
      {{
        "dimension": "维度名称",
        "values": {{"竞品A": "描述", "竞品B": "描述"}},
        "evidence_ids": []
      }}
    ]
  }}
}}

硬性规则：
1. 每条 Claim 必须有 evidence_ids，且只能引用输入中的 source_id。
2. Claim 只能表达 Evidence、Dimension Summary 或 KnowledgeBase 能直接支撑的内容。
3. 证据不足时必须降低 confidence，并写入 limitations。
4. 如有 QA/Verifier 打回反馈，必须删除 unsupported claim，或改写成更窄、更保守、可被原文支撑的表述。
5. 不得新增输入中没有的事实。"""
    user_prompt = f"""任务：{state['target_product']} vs {', '.join(state['competitors'])}
行业：{state['industry']}
分析目标：{state.get('analysis_goal', '')}
task_schema：{get_task_schema(state)}

QA / Verifier 打回反馈：{feedback_prompt(feedback)}

可引用 Evidence IDs（已嵌入 Claims 和 Dimension Summaries 的 evidence_ids 中）：{_valid_evidence_refs(state)}

Dimension Summaries:
{state.get('dimension_summaries', {})}

KnowledgeBase:
{state.get('knowledge_base', {})}"""
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=6144)
    claims = result.get("claims", fallback["claims"]) if isinstance(result, dict) else fallback["claims"]
    swot = result.get("swot") if isinstance(result, dict) else None
    comparison_matrix = result.get("comparison_matrix") if isinstance(result, dict) else None
    evidence_ids = {ev.get("source_id") for ev in state.get("evidences", []) if ev.get("source_id")}
    claims, schema_issues = validate_claims(claims, evidence_ids)
    if schema_issues:
        claims, fallback_issues = validate_claims(fallback["claims"], evidence_ids)
        schema_issues = schema_issues + fallback_issues

    events: list[dict] = []
    fb_event = feedback_event("analysis_integration", stage, feedback, _ts())
    if fb_event:
        events.append(fb_event)
    events.extend([
        {"agent": "analysis_integration", "type": "thought", "content": "Analyst 阶段：基于动态知识结构和 QA/Verifier 反馈生成 Claim。", "timestamp": _ts()},
        {"agent": "analysis_integration", "type": "output", "content": f"已生成 {len(claims)} 条分析结论{'、SWOT 分析和竞品对比矩阵' if swot and comparison_matrix else ''}，并绑定 evidence_ids。LLM={'启用' if trace.get('used_llm') else '降级'}", "timestamp": _ts(), "tool_trace": trace},
        {"agent": "analysis_integration", "type": "handoff", "content": "claim_generation 阶段完成，交给统一 QA Agent 检查证据支撑。", "timestamp": _ts()},
    ])
    if schema_issues:
        events.insert(-1, {"agent": "analysis_integration", "type": "schema_validation", "content": f"Schema Guard 发现 Claim 字段问题 {len(schema_issues)} 处，已回退为保守结论。", "timestamp": _ts(), "issues": schema_issues})
    return {"claims": claims, "swot": swot, "comparison_matrix": comparison_matrix, "schema_issues": schema_issues, "events": events, "current_agent": "analysis_integration"}


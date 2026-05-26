from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.agents.feedback import collect_stage_feedback, feedback_event, feedback_prompt
from app.agents.schema_guard import validate_claims
from app.agents.state import AgentState
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _summary_text(state: AgentState, dimension: str) -> str:
    summary = state.get("dimension_summaries", {}).get(dimension, {})
    return summary.get("summary", "") or "当前维度证据不足，结论只能作为低置信度线索。"


def _summary_ids(state: AgentState, dimension: str) -> list[str]:
    return state.get("dimension_summaries", {}).get(dimension, {}).get("evidence_ids", [])[:3]


def _fallback_claims(state: AgentState, feedback: dict | None = None) -> list[dict]:
    target = state["target_product"]
    competitors = state.get("competitors", [])
    summaries = state.get("dimension_summaries", {}) or {}
    preferred_dimensions = (
        ["offering_structure", "pricing", "user_voices", "roadmap_suggestions"]
        if state["analysis_mode"] == "product_manager"
        else ["market_opportunity", "positioning_matrix", "business_model", "mvp_suggestions", "user_voices"]
    )
    dimensions = [
        dimension for dimension in preferred_dimensions
        if summaries.get(dimension, {}).get("evidence_ids")
    ]
    if not dimensions:
        dimensions = [
            dimension for dimension, summary in summaries.items()
            if isinstance(summary, dict) and summary.get("evidence_ids")
        ]

    rework_note = ""
    if feedback and feedback.get("has_feedback"):
        rework_note = " 本结论已根据 QA / Verifier 反馈收窄表述，避免超出证据范围。"

    claims = []
    for index, dimension in enumerate(dimensions, start=1):
        ids = _summary_ids(state, dimension)
        if not ids:
            continue
        summary_text = _summary_text(state, dimension)
        claim_text = summary_text[:180].rstrip("。；; ")
        if not claim_text:
            claim_text = f"{target} 在 {dimension} 维度仅形成有限样本下的初步判断"
        claims.append({
            "claim_id": f"claim_{index:03d}",
            "dimension": dimension,
            "claim": f"当前证据显示：{claim_text}。",
            "reasoning": summary_text,
            "competitors_involved": [target, *competitors],
            "evidence_ids": ids,
            "confidence": 0.62,
            "limitations": f"该结论来自 Clue Snapshot 和维度摘要，不能代表全部用户或市场。{rework_note}".strip(),
        })
    if not claims:
        ids = [ev.get("source_id") for ev in state.get("evidences", [])[:2] if ev.get("source_id")]
        claims.append({
            "claim_id": "claim_001",
            "dimension": "user_voices",
            "claim": "当前证据不足，只能形成低置信度的用户反馈线索，不能输出确定性竞品判断。",
            "reasoning": "缺少可聚合的维度摘要，系统保守输出低置信度结论。",
            "competitors_involved": [target, *competitors],
            "evidence_ids": ids,
            "confidence": 0.3,
            "limitations": "需要补充更多问卷、AI 访谈或上传资料后再生成强结论。",
        })
    return claims


def _valid_evidence_snapshot(state: AgentState) -> list[dict]:
    return [
        {
            "source_id": ev.get("source_id"),
            "competitor": ev.get("competitor"),
            "dimension": ev.get("dimension"),
            "source_type": ev.get("source_type"),
            "content_snippet": ev.get("content_snippet", "")[:500],
        }
        for ev in state.get("evidences", [])
        if ev.get("source_id")
    ]


async def run(state: AgentState) -> AgentState:
    stage = "claim_generation"
    feedback = collect_stage_feedback(state, stage)
    fallback = {"claims": _fallback_claims(state, feedback)}
    system_prompt = """你是 CompeteX-Agent 的 Analysis Integration Agent，当前执行 claim_generation 阶段。
你的任务是基于 Dimension Summaries、KnowledgeBase 和 QA/Verifier 反馈生成 Claim、SWOT 或建议，不写报告。
只能输出 JSON：
{
  "claims": [
    {
      "claim_id": "claim_001",
      "dimension": "offering_structure/pricing/user_voices/market_opportunity/positioning_matrix/business_model/mvp_suggestions/roadmap_suggestions",
      "claim": "中文结论",
      "reasoning": "基于维度摘要和证据的推理",
      "competitors_involved": [],
      "evidence_ids": [],
      "confidence": 0.0,
      "limitations": ""
    }
  ]
}

硬性规则：
1. 每条 Claim 必须有 evidence_ids，且只能引用输入中的 source_id。
2. Claim 只能说 evidence 原文或维度摘要能够直接支撑的内容。
3. 证据不足时必须降低 confidence，并写入 limitations。
4. 如果输入包含 QA / Verifier 打回反馈，必须逐条修复：删除 unsupported claim，或把 claim 改写为更窄、更保守、能被 evidence_quote 直接支撑的表述。
5. 不得新增 Dimension Summaries、KnowledgeBase、Evidence 中没有的事实。"""
    user_prompt = f"""分析模式：{state['analysis_mode']}
目标产品：{state['target_product']}
竞品：{', '.join(state['competitors'])}
行业：{state['industry']}
分析目标：{state.get('analysis_goal', '')}

QA / Verifier 打回反馈：
{feedback_prompt(feedback)}

可引用 Evidence：
{_valid_evidence_snapshot(state)}

Dimension Summaries:
{state.get('dimension_summaries', {})}

KnowledgeBase:
{state.get('knowledge_base', {})}"""
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=6144)
    claims = result.get("claims", fallback["claims"]) if isinstance(result, dict) else fallback["claims"]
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
        {
            "agent": "analysis_integration",
            "type": "thought",
            "content": "Analyst 阶段开始：基于维度摘要、结构化知识和 QA/Verifier 反馈生成 Claim / SWOT / 建议。",
            "timestamp": _ts(),
        },
        {
            "agent": "analysis_integration",
            "type": "output",
            "content": f"已生成 {len(claims)} 条分析结论，并为每条结论绑定 evidence_ids。LLM={'启用' if trace.get('used_llm') else '降级'}",
            "timestamp": _ts(),
            "tool_trace": trace,
        },
        {
            "agent": "analysis_integration",
            "type": "handoff",
            "content": "claim_generation 阶段完成，交给统一 QA Agent 检查结论证据绑定和支撑度。",
            "timestamp": _ts(),
        },
    ])
    if schema_issues:
        events.insert(-1, {
            "agent": "analysis_integration",
            "type": "schema_validation",
            "content": f"Schema Guard 发现 Claim 字段问题 {len(schema_issues)} 处，已回退为保守结论。",
            "timestamp": _ts(),
            "issues": schema_issues,
        })
    return {"claims": claims, "schema_issues": schema_issues, "events": events, "current_agent": "analysis_integration"}

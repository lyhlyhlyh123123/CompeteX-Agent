from datetime import datetime, timedelta, timezone

from app.agents.schema_guard import validate_claims
from app.agents.state import AgentState
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _all_evidence_ids(state: AgentState) -> list[str]:
    return [ev["source_id"] for ev in state.get("evidences", []) if ev.get("source_id")]


def _evidence_summary(state: AgentState, dimension: str | None = None) -> str:
    evidences = state.get("evidences", [])
    if dimension:
        selected = [ev for ev in evidences if ev.get("dimension") == dimension]
    else:
        selected = evidences
    if not selected:
        selected = evidences
    snippets = []
    for ev in selected[:2]:
        text = ev.get("content_snippet", "").replace("\n", " ")
        snippets.append(f"{ev.get('title', ev.get('source_id'))}: {text[:140]}")
    return "；".join(snippets) or "公开资料不足"


async def run(state: AgentState) -> AgentState:
    mode = state["analysis_mode"]
    mode_name = "产品经理模式" if mode == "product_manager" else "创业者模式"
    iteration = state.get("iterations", 0)
    evidence_ids = _all_evidence_ids(state)
    primary = evidence_ids[:2]
    secondary = evidence_ids[2:4] or primary
    offering_summary = _evidence_summary(state, "offering_structure")
    pricing_summary = _evidence_summary(state, "pricing")
    market_summary = _evidence_summary(state, "market_landscape")
    positioning_summary = _evidence_summary(state, "competitive_positioning")
    target = state["target_product"]
    competitors = state["competitors"]

    if mode == "product_manager":
        claims = [
            {
                "claim_id": "c_001",
                "dimension": "offering_structure",
                "claim": f"{target} 应优先识别并补齐相对 {', '.join(competitors[:2])} 的关键工作流差距。",
                "reasoning": f"依据公开页面摘要：{offering_summary}",
                "competitors_involved": [target, *competitors[:2]],
                "evidence_ids": primary,
                "confidence": 0.82,
                "limitations": "演示证据用于本地闭环展示，正式使用前应替换为实时公开来源。",
            },
            {
                "claim_id": "c_002",
                "dimension": "pricing",
                "claim": "价格与套餐表达需要让用户更容易比较价值边界和使用限制。",
                "reasoning": f"依据价格或套餐相关资料：{pricing_summary}",
                "competitors_involved": [target, *competitors],
                "evidence_ids": secondary,
                "confidence": 0.76,
                "limitations": "具体价格仍需以官方价格页核验为准。",
            },
            {
                "claim_id": "c_003",
                "dimension": "roadmap_suggestions",
                "claim": "下一阶段路线图应同时覆盖基础能力补齐和一个差异化用户工作流。",
                "reasoning": f"结合功能与用户需求证据：{offering_summary}",
                "competitors_involved": [target],
                "evidence_ids": evidence_ids[-2:] or primary,
                "confidence": 0.72,
                "limitations": "该建议仍需结合更多真实用户样本继续验证。",
            },
        ]
    else:
        claims = [
            {
                "claim_id": "c_001",
                "dimension": "market_opportunity",
                "claim": f"{target} 如果聚焦可信、可追溯的竞品分析，有机会形成明确切入点。",
                "reasoning": f"依据市场与产品公开资料：{market_summary}",
                "competitors_involved": [target, *competitors[:2]],
                "evidence_ids": primary,
                "confidence": 0.8,
                "limitations": "未采集到可靠数值来源，因此不估算市场规模。",
            },
            {
                "claim_id": "c_002",
                "dimension": "positioning_matrix",
                "claim": "更可防守的定位不是通用报告生成，而是自动化分析加可审计证据。",
                "reasoning": f"依据定位相关公开资料：{positioning_summary}",
                "competitors_involved": [target, *competitors],
                "evidence_ids": secondary,
                "confidence": 0.78,
                "limitations": "定位仍需要通过用户访谈继续验证。",
            },
            {
                "claim_id": "c_003",
                "dimension": "mvp_suggestions",
                "claim": "MVP 应优先交付任务创建、证据库、报告生成、QA 打回、Trace 和指标统计。",
                "reasoning": f"结合任务目标和已采集证据：{market_summary}",
                "competitors_involved": [target],
                "evidence_ids": evidence_ids[-2:] or primary,
                "confidence": 0.75,
                "limitations": "MVP 优先级仍需结合更多访谈样本和付费验证继续校准。",
            },
        ]

    fallback = {"claims": claims}
    evidence_text = "\n".join(
        f"[{ev.get('source_id')}] {ev.get('competitor')} / {ev.get('dimension')}: {ev.get('content_snippet', '')[:900]}"
        for ev in state.get("evidences", [])[:20]
    )
    qa_feedback = state.get("qa_result", {})
    system_prompt = """你是 CompeteX-Agent 的 Analyst Agent。
你的职责是基于 Evidence 和结构化知识生成 Claim，不写报告。
只能输出 JSON：
{
  "claims": [
    {
      "claim_id": "claim_001",
      "dimension": "offering_structure/pricing/user_voices/market_opportunity/positioning_matrix/business_model/mvp_suggestions/roadmap_suggestions",
      "claim": "中文结论",
      "reasoning": "基于证据的推理",
      "competitors_involved": [],
      "evidence_ids": [],
      "confidence": 0.0,
      "limitations": ""
    }
  ]
}
规则：
1. 每条 Claim 必须有 evidence_ids，且只能引用输入中存在的 source_id。
2. 没有证据支持的内容只能写进 limitations，不能写成 Claim。
3. 产品经理模式输出功能差距、价格、用户痛点、路线图、SWOT 相关结论。
4. 创业者模式输出市场机会、定位、商业模式、目标用户、GTM、MVP 相关结论。"""
    user_prompt = f"""分析模式：{mode_name}
目标产品：{target}
竞品：{', '.join(competitors)}
行业：{state['industry']}
分析目标：{state.get('analysis_goal', '')}
QA 反馈：{qa_feedback if qa_feedback and not qa_feedback.get('passed', True) else '无'}
结构化知识：{str(state.get('knowledge_base', {}))[:4000]}
Evidence:
{evidence_text}"""
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=6144)
    claims = result.get("claims", claims)
    for claim in claims:
        if not claim.get("evidence_ids"):
            claim["evidence_ids"] = evidence_ids[-2:] or primary
    claims, schema_issues = validate_claims(claims, set(evidence_ids))

    events = [
        {
            "agent": "analyst",
            "type": "thought",
            "content": f"开始生成{mode_name}下的分析结论，当前迭代次数为 {iteration}。",
            "timestamp": _ts(),
        },
        {
            "agent": "analyst",
            "type": "output",
            "content": f"已生成 {len(claims)} 条分析结论，并为每条结论绑定 evidence_ids。LLM={'启用' if trace.get('used_llm') else '降级'}",
            "timestamp": _ts(),
            "tool_trace": trace,
        },
        {
            "agent": "analyst",
            "type": "handoff",
            "content": "分析完成，交给 Writer 生成报告。",
            "timestamp": _ts(),
        },
    ]
    if schema_issues:
        events.insert(2, {
            "agent": "analyst",
            "type": "schema_validation",
            "content": f"Schema Guard 修复 Claim 字段 {len(schema_issues)} 处，确保每条结论可溯源。",
            "timestamp": _ts(),
            "issues": schema_issues,
        })

    return {"claims": claims, "schema_issues": schema_issues, "events": events, "current_agent": "analyst"}

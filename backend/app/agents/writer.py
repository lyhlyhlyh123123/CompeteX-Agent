from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _cite(evidence_ids: list[str]) -> str:
    return " ".join(f"[{eid}]" for eid in evidence_ids) if evidence_ids else "[缺少来源]"


DIMENSION_LABELS = {
    "offering_structure": "产品/服务结构",
    "pricing": "价格与套餐",
    "target_users": "目标用户",
    "user_voices": "用户反馈",
    "roadmap_suggestions": "路线图建议",
    "market_opportunity": "市场机会",
    "positioning_matrix": "定位矩阵",
    "business_model": "商业模式",
    "mvp_suggestions": "MVP 建议",
}


def _dimension_label(value: str) -> str:
    return DIMENSION_LABELS.get(value, value or "综合判断")


async def run(state: AgentState) -> AgentState:
    mode = state["analysis_mode"]
    title = (
        f"产品迭代型竞品分析报告：{state['target_product']}"
        if mode == "product_manager"
        else f"创业战略型竞品分析报告：{state['target_product']}"
    )
    claims = state.get("claims", [])
    evidences = state.get("evidences", [])

    lines = [
        f"# {title}",
        "",
        "## 执行摘要",
        f"本报告围绕 {state['industry']}，对 {state['target_product']} 与 {', '.join(state['competitors'])} 进行对比分析。",
        "本次分析遵循证据优先原则：每条关键结论都保留来源编号，便于 QA 检查和人工复核。",
        "",
        "## 关键结论",
    ]

    for claim in claims:
        lines.append(
            f"- **{_dimension_label(claim.get('dimension', 'general'))}**：{claim.get('claim', '')} "
            f"{_cite(claim.get('evidence_ids', []))}"
        )
        if claim.get("limitations"):
            lines.append(f"  - 局限说明：{claim['limitations']}")

    if mode == "product_manager":
        lines.extend(
            [
                "",
                "## 产品经理模式输出",
                "- 功能差距矩阵：重点比较核心工作流覆盖、价格清晰度和用户决策因素。",
                "- 路线图建议：先补齐基础能力差距，再投入一个具备清晰差异化的用户工作流。",
                "- 用户痛点：竞品信息分散、套餐边界不清晰、切换成本不确定。",
            ]
        )
    else:
        lines.extend(
            [
                "",
                "## 创业者模式输出",
                "- 市场机会：聚焦可追溯的多 Agent 调研，而不是通用摘要生成。",
                "- 产品定位：自动化分析 + 可审计证据 + QA 打回闭环。",
                "- MVP 建议：优先交付任务创建、证据库、报告、QA 修复、Trace 和指标统计。",
            ]
        )

    lines.extend(["", "## 来源列表"])
    for ev in evidences:
        lines.append(
            f"- [{ev.get('source_id')}] {ev.get('title', '')} - {ev.get('url', '')} "
            f"（来源类型：{ev.get('source_type', '')}，可信度：{ev.get('credibility', '')}）"
        )

    fallback_report = "\n".join(lines)
    evidence_text = "\n".join(
        f"[{ev.get('source_id')}] {ev.get('title')} {ev.get('url')} {ev.get('content_snippet', '')[:500]}"
        for ev in evidences[:30]
    )
    claims_text = "\n".join(
        f"{claim.get('claim_id')}: {claim.get('claim')} evidence={claim.get('evidence_ids')}"
        for claim in claims
    )
    qa_feedback = state.get("qa_result", {})
    rework_instruction = ""
    if qa_feedback and not qa_feedback.get("passed", True):
        rework_instruction = (
            "\n这是一次 Report QA 打回后的修订。必须优先修复以下问题，尤其是缺少引用、格式错误和 unsupported claim："
            f"{qa_feedback.get('issues', [])}"
        )
    system_prompt = """你是 CompeteX-Agent 的 Writer Agent。
请根据 Claim 和 Evidence 写中文 Markdown 报告。只能输出 JSON：
{"markdown_content": "..."}
规则：
1. 报告必须保留来源引用，格式如 [src_001][survey_result_xxx]。
2. 不得新增没有 evidence_ids 支撑的事实性结论。
3. 产品经理模式报告包含：执行摘要、数据来源、竞品概览、产品/服务结构对比、价格对比、用户痛点、路线图建议、SWOT、风险与限制、来源列表。
4. 创业者模式报告包含：执行摘要、市场背景、竞品格局、目标用户、定位矩阵、商业模式、进入策略、MVP、SWOT、风险与限制、来源列表。"""
    user_prompt = f"""报告标题：{title}
分析模式：{mode}
目标产品：{state['target_product']}
竞品：{', '.join(state['competitors'])}
行业：{state['industry']}
Claims:
{claims_text}
Evidence:
{evidence_text}
QA 修订要求：{rework_instruction or '无'}"""
    result, trace = await llm.json_chat(
        system_prompt,
        user_prompt,
        fallback={"markdown_content": fallback_report},
        max_tokens=8192,
        temperature=0.25,
    )
    content = result.get("markdown_content", fallback_report)
    if evidences and not any(f"[{ev.get('source_id')}]" in content for ev in evidences):
        content = fallback_report
    mode_name = "产品经理模式" if mode == "product_manager" else "创业者模式"
    events = [
        {
            "agent": "writer",
            "type": "thought",
            "content": f"开始撰写{mode_name}的 Markdown 报告。",
            "timestamp": _ts(),
        },
        {
            "agent": "writer",
            "type": "output",
            "content": f"{'已根据 QA 反馈重写' if rework_instruction else '已生成'}报告，包含 {len(claims)} 条结论和 {len(evidences)} 条来源。LLM={'启用' if trace.get('used_llm') else '降级'}",
            "timestamp": _ts(),
            "tool_trace": trace,
            "revision_of": qa_feedback if rework_instruction else {},
        },
        {
            "agent": "writer",
            "type": "handoff",
            "content": "报告生成完成，交给 QA 进行质检。",
            "timestamp": _ts(),
        },
    ]

    return {"report": content, "events": events, "current_agent": "writer"}

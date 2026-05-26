from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.agents.feedback import collect_stage_feedback, feedback_event, feedback_prompt
from app.agents.state import AgentState
from app.agents.workflow import record_artifact, record_stage_started
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _cite(evidence_ids: list[str]) -> str:
    return " ".join(f"[{eid}]" for eid in evidence_ids) if evidence_ids else "[缺少来源]"


DIMENSION_LABELS = {
    "offering_structure": "产品/服务结构",
    "pricing": "定价模型",
    "target_users": "用户画像",
    "user_voices": "用户反馈",
    "roadmap_suggestions": "路线图建议",
    "market_opportunity": "市场机会",
    "positioning_matrix": "定位矩阵",
    "business_model": "商业模式",
    "mvp_suggestions": "MVP 建议",
}


def _label(dimension: str) -> str:
    return DIMENSION_LABELS.get(dimension, dimension or "综合判断")


def _fallback_report(state: AgentState) -> str:
    mode = state["analysis_mode"]
    title = (
        f"产品迭代型竞品分析报告：{state['target_product']}"
        if mode == "product_manager"
        else f"创业战略型竞品分析报告：{state['target_product']}"
    )
    lines = [
        f"# {title}",
        "",
        "## 执行摘要",
        f"本报告围绕 {state['industry']}，对 {state['target_product']} 与 {', '.join(state['competitors'])} 进行竞品分析。",
        "本次分析采用 Evidence-centered Map-Reduce 流程：先将资料标准化为 Evidence，再抽取 Clue Snapshot，按维度聚合，最后生成可溯源结论。",
        "",
        "## 关键结论",
    ]
    for claim in state.get("claims", []):
        lines.append(f"- **{_label(claim.get('dimension', ''))}**：{claim.get('claim', '')} {_cite(claim.get('evidence_ids', []))}")
        if claim.get("limitations"):
            lines.append(f"  - 限制：{claim['limitations']}")
    lines.extend(["", "## 维度摘要"])
    for dimension, summary in state.get("dimension_summaries", {}).items():
        lines.append(f"### {_label(dimension)}")
        lines.append(f"{summary.get('summary', '')} {_cite(summary.get('evidence_ids', []))}")
        if summary.get("limitations"):
            lines.append(f"- 限制：{summary['limitations']}")
    lines.extend(["", "## 来源列表"])
    for ev in state.get("evidences", []):
        lines.append(f"- [{ev.get('source_id')}] {ev.get('title', '') or ev.get('source_type', '')}：{ev.get('content_snippet', '')[:160]}")
    return "\n".join(lines)


async def run(state: AgentState) -> AgentState:
    stage = "report_generation"
    feedback = collect_stage_feedback(state, stage)
    runtime = record_stage_started(state, stage, "writer")
    fallback_report = _fallback_report(state)
    claims_text = "\n".join(
        f"{claim.get('claim_id')}: {claim.get('claim')} evidence={claim.get('evidence_ids')} limitations={claim.get('limitations', '')}"
        for claim in state.get("claims", [])
    )
    system_prompt = """你是 CompeteX-Agent 的 Writer Agent。
请根据 Claim、Dimension Summaries、Verifier 结果和 QA 反馈写中文 Markdown 报告。
只能输出 JSON：{"markdown_content": "..."}

规则：
1. 每条关键结论必须保留 [evidence_id] 引用。
2. 不得新增没有 Claim 或 Dimension Summary 支撑的事实。
3. 如果 Verifier 标记部分支持或证据不足，必须在风险/限制中说明。
4. 如果输入包含 QA 打回反馈，必须逐条修复报告引用、逻辑或格式问题。"""
    user_prompt = f"""分析模式：{state['analysis_mode']}
目标产品：{state['target_product']}
竞品：{', '.join(state['competitors'])}
行业：{state['industry']}

QA 打回反馈：
{feedback_prompt(feedback)}

Dimension Summaries:
{state.get('dimension_summaries', {})}

Claims:
{claims_text}

Verifier:
{state.get('verification_results', [])}

Evidence source list:
{[{ev.get('source_id'): ev.get('content_snippet', '')[:180]} for ev in state.get('evidences', [])]}"""
    result, trace = await llm.json_chat(
        system_prompt,
        user_prompt,
        fallback={"markdown_content": fallback_report},
        max_tokens=8192,
        temperature=0.25,
    )
    content = result.get("markdown_content", fallback_report) if isinstance(result, dict) else fallback_report
    ev_ids = [ev.get("source_id") for ev in state.get("evidences", []) if ev.get("source_id")]
    if state.get("claims") and not any(f"[{eid}]" in content for eid in ev_ids):
        content = fallback_report

    events: list[dict] = []
    fb_event = feedback_event("writer", stage, feedback, _ts())
    if fb_event:
        events.append(fb_event)
    events.extend([
        {
            "agent": "writer",
            "type": "thought",
            "content": "开始基于 Claim、维度摘要、Verifier 结果和 QA 反馈撰写 Markdown 报告。",
            "timestamp": _ts(),
        },
        {
            "agent": "writer",
            "type": "output",
            "content": f"已生成报告，包含 {len(state.get('claims', []))} 条结论和 {len(state.get('evidences', []))} 条来源。LLM={'启用' if trace.get('used_llm') else '降级'}",
            "timestamp": _ts(),
            "tool_trace": trace,
        },
        {
            "agent": "writer",
            "type": "handoff",
            "content": "报告生成完成，交给 QA 检查引用、逻辑和格式。",
            "timestamp": _ts(),
        },
    ])
    runtime = record_artifact(
        {**state, "workflow_runtime": runtime},
        stage=stage,
        produced_by="writer",
        artifact_type="MarkdownReport",
        refs=["report"],
        summary=f"生成报告，包含 {len(state.get('claims', []))} 条结论和 {len(state.get('evidences', []))} 条来源。",
    )
    return {
        "report": content,
        "events": events,
        "current_agent": "writer",
        "current_stage": stage,
        "qa_target": "report",
        "stage_qa_result": {},
        "workflow_runtime": runtime,
    }

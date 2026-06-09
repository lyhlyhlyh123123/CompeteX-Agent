from __future__ import annotations
import re

from datetime import datetime, timedelta, timezone

from app.agents.feedback import collect_stage_feedback, feedback_event, feedback_prompt
from app.agents.state import AgentState
from app.agents.task_schema import dimension_label, get_task_schema
from app.agents.workflow import record_artifact, record_stage_started
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _cite(evidence_ids: list[str]) -> str:
    return " ".join(f"[{eid}]" for eid in evidence_ids) if evidence_ids else "[缺少来源]"


def _fallback_report(state: AgentState) -> str:
    schema = get_task_schema(state)
    title = f"竞品调研报告：{state['target_product']}"
    lines = [
        f"# {title}",
        "",
        "## 执行摘要",
        f"本报告围绕 {state.get('industry', '')}，对 {state['target_product']} 与 {', '.join(state.get('competitors', []))} 进行竞品调研。",
        "系统采用 Evidence-centered Map-Reduce 流程：Evidence 标准化、Clue 抽取、维度聚合、结构化知识、Claim 生成与验证。",
        "",
    ]
    for section in schema.get("report_framework", {}).get("sections", []):
        if section in {"执行摘要", "来源列表"}:
            continue
        if section == "SWOT 分析":
            lines.extend(["## SWOT 分析", ""])
            swot = state.get("swot") or {}
            for label, key in [("优势", "strengths"), ("劣势", "weaknesses"), ("机会", "opportunities"), ("威胁", "threats")]:
                items = swot.get(key, [])
                if items:
                    lines.append(f"### {label}")
                    for item in items:
                        lines.append(f"- {item.get('point', '')} {_cite(item.get('evidence_ids', []))}")
                    lines.append("")
            continue
        if section == "竞品对比矩阵":
            lines.extend(["## 竞品对比矩阵", ""])
            matrix = state.get("comparison_matrix") or {}
            rows = matrix.get("rows", [])
            if rows:
                competitors = list({k for row in rows for k in (row.get("values") or {}).keys()})
                if competitors:
                    header = "| 维度 | " + " | ".join(competitors) + " |"
                    sep = "| --- " + " | --- " * len(competitors) + " |"
                    lines.extend([header, sep])
                    for row in rows:
                        vals = row.get("values") or {}
                        cells = " | ".join(vals.get(c, "-") for c in competitors)
                        lines.append(f"| {row.get('dimension', '')} | {cells} |")
                    lines.append("")
                else:
                    for row in rows:
                        lines.append(f"- **{row.get('dimension', '')}**：{row.get('values', {})} {_cite(row.get('evidence_ids', []))}")
                    lines.append("")
            continue
        lines.extend([f"## {section}", ""])
        related_claims = [
            claim for claim in state.get("claims", [])
            if dimension_label(state, claim.get("dimension", "")) in section or claim.get("dimension", "") in section
        ]
        if not related_claims:
            related_claims = state.get("claims", [])[:2]
        for claim in related_claims:
            lines.append(f"- **{dimension_label(state, claim.get('dimension', ''))}**：{claim.get('claim', '')} {_cite(claim.get('evidence_ids', []))}")
            if claim.get("limitations"):
                lines.append(f"  - 限制：{claim['limitations']}")
        lines.append("")
    lines.extend(["## 维度摘要", ""])
    for dimension, summary in state.get("dimension_summaries", {}).items():
        lines.append(f"### {dimension_label(state, dimension)}")
        lines.append(f"{summary.get('summary', '')} {_cite(summary.get('evidence_ids', []))}")
        if summary.get("limitations"):
            lines.append(f"- 限制：{summary['limitations']}")
        lines.append("")
    lines.extend(["## 来源列表"])
    for ev in state.get("evidences", []):
        lines.append(f"- [{ev.get('source_id')}] {ev.get('title', '') or ev.get('source_type', '')}：{ev.get('url', '')}")
    return "\n".join(lines)


async def run(state: AgentState) -> AgentState:
    stage = "report_generation"
    feedback = collect_stage_feedback(state, stage)
    runtime = record_stage_started(state, stage, "writer")
    schema = get_task_schema(state)
    fallback_report = _fallback_report(state)
    system_prompt = """你是 CompeteX-Agent 的 Writer Agent。
请根据 task_schema.report_framework、Claims、Dimension Summaries、KnowledgeBase、Verifier 结果和 QA 反馈写中文 Markdown 报告。

只能输出 JSON：{"markdown_content": "..."}

规则：
1. 报告结构必须优先服从 task_schema.report_framework.sections。
2. SWOT 分析章节按优势/劣势/机会/威胁四个维度呈现，每条 SWOT 条目须保留 [evidence_id]。
3. 竞品对比矩阵章节用 Markdown 表格，行=维度，列=竞品，展示各维度对比。
4. 每条关键结论的每个 evidence_ids 都必须在报告正文中以 [source_id] 格式引用，不得遗漏。
5. 不得新增没有 Claim、SWOT、ComparisonMatrix、Dimension Summary 或 Evidence 支撑的事实。
6. 如果证据不足，必须在风险与限制中说明。
7. 如有 QA 打回反馈，必须逐条修复引用、逻辑或格式问题。"""
    user_prompt = f"""任务：{state['target_product']} vs {', '.join(state['competitors'])}
行业：{state['industry']}
分析模式：{state['analysis_mode']}
task_schema：{schema}

QA 打回反馈：{feedback_prompt(feedback)}

Dimension Summaries:
{state.get('dimension_summaries', {})}

KnowledgeBase:
{state.get('knowledge_base', {})}

Claims:
{state.get('claims', [])}

SWOT:
{state.get('swot', {})}

ComparisonMatrix:
{state.get('comparison_matrix', {})}

Verifier:
{state.get('verification_results', [])}

Evidence reference IDs:
{[ev.get('source_id') for ev in state.get('evidences', []) if ev.get('source_id')]}"""
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback={"markdown_content": fallback_report}, max_tokens=8192, temperature=0.25)
    content = result.get("markdown_content", fallback_report) if isinstance(result, dict) else fallback_report
    claims = state.get("claims", [])
    if claims:
        required_ids = set()
        for claim in claims:
            for eid in (claim.get("evidence_ids") or []):
                if eid:
                    required_ids.add(eid)
        if required_ids:
            cited = sum(1 for eid in required_ids if re.search(r'[\(\[\【]' + re.escape(eid) + r'[\)\]】]', content))
            if cited / len(required_ids) < 0.5:
                content = fallback_report

    events: list[dict] = []
    fb_event = feedback_event("writer", stage, feedback, _ts())
    if fb_event:
        events.append(fb_event)
    events.extend([
        {"agent": "writer", "type": "thought", "content": "开始按 task_schema.report_framework 撰写 Markdown 报告。", "timestamp": _ts()},
        {"agent": "writer", "type": "output", "content": f"已生成报告，包含 {len(state.get('claims', []))} 条结论和 {len(state.get('evidences', []))} 条来源。LLM={'启用' if trace.get('used_llm') else '降级'}", "timestamp": _ts(), "tool_trace": trace},
        {"agent": "writer", "type": "handoff", "content": "报告生成完成，交给 QA 检查引用、逻辑和格式。", "timestamp": _ts()},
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


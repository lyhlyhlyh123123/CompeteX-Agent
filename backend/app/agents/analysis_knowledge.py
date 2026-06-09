from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.agents.schema_guard import validate_knowledge_base
from app.agents.state import AgentState
from app.agents.task_schema import dimensions, get_task_schema
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _fallback_knowledge(state: AgentState) -> dict:
    summaries = state.get("dimension_summaries", {})
    evidences = state.get("evidences", [])
    products = [state["target_product"], *state.get("competitors", [])]
    evidence_by_product: dict[str, list[dict]] = defaultdict(list)
    for evidence in evidences:
        evidence_by_product[evidence.get("competitor") or state["target_product"]].append(evidence)

    def ids_for(product: str) -> list[str]:
        ids = [ev.get("source_id") for ev in evidence_by_product.get(product, []) if ev.get("source_id")]
        return ids[:5]

    dimension_knowledge = []
    for dim in dimensions(state):
        summary = summaries.get(dim["name"], {})
        dimension_knowledge.append({
            "dimension": dim["name"],
            "label": dim["label"],
            "description": dim.get("description", ""),
            "summary": summary.get("summary", ""),
            "competitor_insights": [
                {
                    "competitor": product,
                    "insight": summary.get("summary", "当前证据不足，暂无法形成明确判断。"),
                    "evidence_ids": ids_for(product) or summary.get("evidence_ids", [])[:3],
                }
                for product in products
            ],
            "structured_items": [
                {
                    "slot": slot,
                    "value": "unknown",
                    "evidence_ids": summary.get("evidence_ids", [])[:3],
                }
                for slot in dim.get("extraction_slots", [])
            ],
            "evidence_ids": summary.get("evidence_ids", []),
            "limitations": summary.get("limitations", ""),
        })

    return {
        "adaptive_schema": {
            "schema_name": get_task_schema(state).get("schema_name", "dynamic_competitive_research_schema"),
            "rationale": "基于 Planner task_schema、Clue Snapshot 和 Dimension Summary 填充的任务级知识结构。",
            "fields": dimensions(state),
            "evidence_ids": [ev.get("source_id") for ev in evidences[:5] if ev.get("source_id")],
        },
        "competitor_profiles": [
            {
                "competitor": product,
                "positioning": "unknown",
                "core_value_proposition": "unknown",
                "target_market": state.get("industry", ""),
                "evidence_ids": ids_for(product) or [ev.get("source_id") for ev in evidences[:2] if ev.get("source_id")],
            }
            for product in products
        ],
        "dimension_knowledge": dimension_knowledge,
    }


async def run(state: AgentState) -> AgentState:
    schema = get_task_schema(state)
    summaries = state.get("dimension_summaries", {})
    fallback = _fallback_knowledge(state)
    system_prompt = """你是 CompeteX-Agent 的 Analysis Integration Agent，当前执行 knowledge_structuring。
你的任务是把 dimension_summaries 填充为统一的动态知识结构，不写 Claim，不写报告。

只能输出 JSON：
{
  "adaptive_schema": {"schema_name": "", "rationale": "", "fields": [], "evidence_ids": []},
  "competitor_profiles": [{"competitor": "", "positioning": "", "core_value_proposition": "", "target_market": "", "evidence_ids": []}],
  "dimension_knowledge": [
    {
      "dimension": "",
      "label": "",
      "description": "",
      "summary": "",
      "competitor_insights": [{"competitor": "", "insight": "", "evidence_ids": []}],
      "structured_items": [{"slot": "", "value": "", "evidence_ids": []}],
      "evidence_ids": [],
      "limitations": ""
    }
  ]
}

规则：
1. 不再输出固定 offering_structures/pricing_models/target_users/user_voices。
2. dimension_knowledge 必须按 task_schema.dimensions 组织。
3. 每个知识条目必须绑定 evidence_ids；不确定写 unknown，不得编造。
4. competitor_insights 必须从对应维度的 key_findings 中提取有实际内容的 insight，不得复制 summary 中的统计数字（如"共聚合 N 条线索"）作为 insight。
5. 如果某个竞品在一个维度下没有有效数据（key_findings 中未提及该竞品），则该竞品在该维度的 competitor_insight 可以不填或写"当前数据不足"。
6. structured_items 的 value 如果无法从已有数据中计算出来，保留 unknown，不得编造。
7. competitor_profiles 的 positioning/core_value_proposition 如果找不到具体描述，写 unknown；evidence_ids 写 unknown 或留空。"""
    user_prompt = f"""任务：{state['target_product']} vs {', '.join(state['competitors'])}
行业：{state['industry']}
分析模式：{state['analysis_mode']}
task_schema：{schema}
维度摘要：{summaries}"""
    knowledge_base, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=8192)
    evidence_ids = {ev.get("source_id") for ev in state.get("evidences", []) if ev.get("source_id")}
    knowledge_base, schema_issues = validate_knowledge_base(knowledge_base, evidence_ids)
    return {
        "knowledge_base": knowledge_base,
        "schema_issues": schema_issues,
        "events": [
            {"agent": "analysis_integration", "type": "thought", "content": f"Slot Filling：基于 {len(summaries)} 个维度摘要生成 dimension_knowledge。", "timestamp": _ts()},
            {"agent": "analysis_integration", "type": "output", "content": f"已生成动态结构化知识库。LLM={'启用' if trace.get('used_llm') else '降级'}", "timestamp": _ts(), "tool_trace": trace},
            {"agent": "analysis_integration", "type": "handoff", "content": "knowledge_structuring 阶段完成，交给统一 QA Agent 检查结构化知识。", "timestamp": _ts()},
        ],
        "current_agent": "analysis_integration",
    }


from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.agents.schema_guard import validate_knowledge_base
from app.agents.state import AgentState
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

    def ids_for(product: str, dimension: str = "") -> list[str]:
        ids = [
            evidence.get("source_id")
            for evidence in evidence_by_product.get(product, [])
            if evidence.get("source_id") and (not dimension or evidence.get("dimension") == dimension)
        ]
        if not ids and summaries.get(dimension):
            ids = summaries[dimension].get("evidence_ids", [])
        return ids[:3]

    return {
        "adaptive_schema": {
            "schema_name": f"{state['industry']} competitive_research_schema",
            "rationale": "基于 Clue Snapshot 和维度摘要动态填充的竞品知识 Schema。",
            "fields": [
                {"name": "clue_coverage", "type": "object", "description": "各维度线索覆盖情况"},
                {"name": "evidence_limitations", "type": "list", "description": "证据不足或样本偏差说明"},
            ],
            "evidence_ids": [ev.get("source_id") for ev in evidences[:5] if ev.get("source_id")],
        },
        "competitor_profiles": [
            {
                "competitor": product,
                "company": "unknown",
                "positioning": summaries.get("positioning_matrix", summaries.get("market_opportunity", {})).get("summary", "unknown"),
                "core_value_proposition": summaries.get("offering_structure", {}).get("summary", "unknown"),
                "main_scenarios": summaries.get("user_voices", {}).get("key_findings", [])[:3],
                "target_market": state["industry"],
                "evidence_ids": ids_for(product) or [ev.get("source_id") for ev in evidences[:2] if ev.get("source_id")],
            }
            for product in products
        ],
        "offering_structures": [
            {
                "competitor": product,
                "offering_structure": [
                    {
                        "category": "核心能力",
                        "items": [
                            {
                                "name": "从线索快照抽取的产品/服务能力",
                                "description": summaries.get("offering_structure", {}).get("summary", "unknown"),
                                "attributes": {"source": "dimension_reduce"},
                                "evidence_ids": ids_for(product, "offering_structure") or summaries.get("offering_structure", {}).get("evidence_ids", [])[:2],
                            }
                        ],
                    }
                ],
            }
            for product in products
        ],
        "pricing_models": [
            {
                "competitor": product,
                "pricing_model": [
                    {
                        "plan_or_product": "待验证套餐",
                        "price": "unknown",
                        "currency": "",
                        "billing_or_unit": "",
                        "target_user": "unknown",
                        "included_value": summaries.get("pricing", {}).get("key_findings", [])[:3],
                        "limitations": [summaries.get("pricing", {}).get("limitations", "缺少足够定价证据。")],
                        "evidence_ids": ids_for(product, "pricing") or summaries.get("pricing", {}).get("evidence_ids", [])[:2],
                        "access_time": _ts(),
                    }
                ],
            }
            for product in products
        ],
        "target_users": [
            {
                "competitor": product,
                "target_users": [
                    {
                        "persona_name": "待验证目标用户",
                        "demographic_or_role": "unknown",
                        "needs": summaries.get("target_users", summaries.get("user_voices", {})).get("key_findings", [])[:5],
                        "pain_points": summaries.get("user_voices", {}).get("key_findings", [])[:5],
                        "usage_scenarios": summaries.get("offering_structure", {}).get("key_findings", [])[:3],
                        "decision_factors": summaries.get("pricing", {}).get("key_findings", [])[:3],
                        "evidence_ids": ids_for(product, "target_users") or summaries.get("target_users", {}).get("evidence_ids", [])[:2],
                    }
                ],
            }
            for product in products
        ],
        "user_voices": [
            {
                "competitor": product,
                "user_voices": [
                    {
                        "voice_id": f"voice_{index:03d}",
                        "sentiment": "neutral",
                        "topic": "用户反馈",
                        "summary": summaries.get("user_voices", {}).get("summary", "unknown"),
                        "frequency": "medium",
                        "source_type": "clue_snapshot",
                        "evidence_ids": ids_for(product, "user_voices") or summaries.get("user_voices", {}).get("evidence_ids", [])[:2],
                    }
                ],
            }
            for index, product in enumerate(products, start=1)
        ],
    }


async def run(state: AgentState) -> AgentState:
    summaries = state.get("dimension_summaries", {})
    fallback = _fallback_knowledge(state)
    system_prompt = """你是 CompeteX-Agent 的 Analysis Integration Agent，当前执行 Slot Filling。
你的任务是把 dimension_summaries 填充为统一竞品知识 Schema，不写 Claim，不写报告。
只能输出 JSON，字段固定：
{
  "adaptive_schema": {"schema_name": "", "rationale": "", "fields": [{"name": "", "type": "", "description": ""}], "evidence_ids": []},
  "competitor_profiles": [{"competitor": "", "company": "unknown", "positioning": "", "core_value_proposition": "", "main_scenarios": [], "target_market": "", "evidence_ids": []}],
  "offering_structures": [{"competitor": "", "offering_structure": [{"category": "", "items": [{"name": "", "description": "", "attributes": {}, "evidence_ids": []}]}]}],
  "pricing_models": [{"competitor": "", "pricing_model": [{"plan_or_product": "", "price": "unknown", "currency": "", "billing_or_unit": "", "target_user": "", "included_value": [], "limitations": [], "evidence_ids": [], "access_time": ""}]}],
  "target_users": [{"competitor": "", "target_users": [{"persona_name": "", "demographic_or_role": "", "needs": [], "pain_points": [], "usage_scenarios": [], "decision_factors": [], "evidence_ids": []}]}],
  "user_voices": [{"competitor": "", "user_voices": [{"voice_id": "", "sentiment": "positive/negative/neutral", "topic": "", "summary": "", "frequency": "high/medium/low", "source_type": "clue_snapshot", "evidence_ids": []}]}]
}
规则：
1. 每个知识条目必须绑定 evidence_ids。
2. 不确定的信息写 unknown，不能编造。
3. 使用 offering_structure，不使用 feature_tree。"""
    user_prompt = f"""任务：{state['target_product']} vs {', '.join(state['competitors'])}
行业：{state['industry']}
分析模式：{state['analysis_mode']}
维度摘要：
{summaries}"""
    knowledge_base, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=8192)
    evidence_ids = {ev.get("source_id") for ev in state.get("evidences", []) if ev.get("source_id")}
    knowledge_base, schema_issues = validate_knowledge_base(knowledge_base, evidence_ids)
    events = [
        {
            "agent": "analysis_integration",
            "type": "thought",
            "content": f"Slot Filling 开始：基于 {len(summaries)} 个维度摘要填充功能结构、定价模型和用户画像。",
            "timestamp": _ts(),
        },
        {
            "agent": "analysis_integration",
            "type": "output",
            "content": f"已生成结构化知识库。LLM={'启用' if trace.get('used_llm') else '降级'}",
            "timestamp": _ts(),
            "tool_trace": trace,
        },
        {
            "agent": "analysis_integration",
            "type": "handoff",
            "content": "knowledge_structuring 阶段完成，交给统一 QA Agent 检查结构化知识。",
            "timestamp": _ts(),
        },
    ]
    if schema_issues:
        events.insert(2, {
            "agent": "analysis_integration",
            "type": "schema_validation",
            "content": f"Schema Guard 修复知识库字段 {len(schema_issues)} 处。",
            "timestamp": _ts(),
            "issues": schema_issues,
        })
    return {"knowledge_base": knowledge_base, "schema_issues": schema_issues, "events": events, "current_agent": "analysis_integration"}

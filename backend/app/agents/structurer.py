from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.agents.schema_guard import validate_knowledge_base
from app.agents.state import AgentState
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


async def run(state: AgentState) -> AgentState:
    evidences = state.get("evidences", [])
    grouped: dict[str, list[dict]] = defaultdict(list)
    for evidence in evidences:
        grouped[evidence.get("competitor", "unknown")].append(evidence)

    profiles = []
    offerings = []
    pricing = []
    target_users = []
    user_voices = []

    for product, items in grouped.items():
        evidence_ids = [item["source_id"] for item in items]
        combined_text = " ".join(item.get("content_snippet", "") for item in items)
        text_preview = combined_text[:260] or "暂无可用正文"
        pricing_items = [item for item in items if item.get("dimension") in {"pricing", "business_model"}]
        profiles.append(
            {
                "competitor": product,
                "company": "unknown",
                "positioning": f"{product} 参与 {state['industry']} 赛道竞争。证据摘要：{text_preview}",
                "core_value_proposition": "核心价值主张来自公开页面中对产品能力、使用场景和目标用户的描述。",
                "main_scenarios": ["产品评估", "工作流采用", "团队决策"],
                "target_market": state["industry"],
                "evidence_ids": evidence_ids[:2],
            }
        )
        offerings.append(
            {
                "competitor": product,
                "offering_structure": [
                    {
                        "category": "核心能力",
                        "items": [
                            {
                                "name": "公开页面展示的核心能力",
                                "description": text_preview,
                                "attributes": {"maturity": "public", "availability": "online", "source_count": len(items)},
                                "evidence_ids": evidence_ids[:1],
                            }
                        ],
                    }
                ],
            }
        )
        pricing.append(
            {
                "competitor": product,
                "pricing_model": [
                    {
                        "plan_or_product": "公开套餐",
                        "price": "见官方页面" if pricing_items else "unknown",
                        "currency": "USD",
                        "billing_or_unit": "monthly",
                        "target_user": "个人用户与团队",
                        "included_value": [item.get("title", "公开页面") for item in items[:3]],
                        "limitations": ["具体额度需要以官方页面核验为准"],
                        "evidence_ids": [item["source_id"] for item in pricing_items[:1]] or evidence_ids[:1],
                        "access_time": _ts(),
                    }
                ],
            }
        )
        target_users.append(
            {
                "competitor": product,
                "target_users": [
                    {
                        "persona_name": "决策负责人",
                        "demographic_or_role": "产品经理、创业者或团队负责人",
                        "needs": ["比较替代方案", "降低决策不确定性", "确定投入优先级"],
                        "pain_points": ["信息分散", "价格和能力边界需要进一步核验"],
                        "usage_scenarios": ["竞品分析", "路线图规划"],
                        "decision_factors": ["能力匹配度", "价格", "可信度", "工作流集成"],
                        "evidence_ids": evidence_ids[:2],
                    }
                ],
            }
        )
        user_voices.append(
            {
                "competitor": product,
                "user_voices": [
                    {
                        "voice_id": f"voice_{product[:3].lower()}",
                        "sentiment": "neutral",
                        "topic": "采用决策",
                        "summary": f"公开资料显示，用户需要基于来源明确的资料判断 {product} 是否适合当前场景。",
                        "frequency": "medium",
                        "source_type": "demo_seed",
                        "evidence_ids": evidence_ids[-1:],
                    }
                ],
            }
        )

    fallback_knowledge_base = {
        "adaptive_schema": {
            "schema_name": f"{state['industry']} competitive_research_schema",
            "rationale": "根据当前行业、分析模式和已上传证据动态生成的补充字段。",
            "fields": [
                {"name": "evidence_coverage", "type": "object", "description": "各竞品在问卷、访谈和补充资料中的覆盖情况"},
                {"name": "decision_factors", "type": "list", "description": "用户选择、付费或切换时提到的关键因素"},
                {"name": "trust_requirements", "type": "list", "description": "用户信任 AI 报告或竞品结论所需的条件"},
            ],
            "evidence_ids": [ev.get("source_id") for ev in evidences[:5] if ev.get("source_id")],
        },
        "competitor_profiles": profiles,
        "offering_structures": offerings,
        "pricing_models": pricing,
        "target_users": target_users,
        "user_voices": user_voices,
    }

    evidence_text = "\n".join(
        f"[{ev.get('source_id')}] competitor={ev.get('competitor')} dimension={ev.get('dimension')} "
        f"type={ev.get('source_type')} title={ev.get('title')}\n{ev.get('content_snippet', '')[:1200]}"
        for ev in evidences[:20]
    )
    system_prompt = """你是 CompeteX-Agent 的 Structurer Agent。
你的职责是把 Evidence 转成统一竞品知识 Schema，不写分析结论。
只能输出 JSON，字段固定：
{
  "adaptive_schema": {"schema_name": "", "rationale": "", "fields": [{"name": "", "type": "", "description": ""}], "evidence_ids": []},
  "competitor_profiles": [{"competitor": "", "company": "unknown", "positioning": "", "core_value_proposition": "", "main_scenarios": [], "target_market": "", "evidence_ids": []}],
  "offering_structures": [{"competitor": "", "offering_structure": [{"category": "", "items": [{"name": "", "description": "", "attributes": {}, "evidence_ids": []}]}]}],
  "pricing_models": [{"competitor": "", "pricing_model": [{"plan_or_product": "", "price": "unknown", "currency": "", "billing_or_unit": "", "target_user": "", "included_value": [], "limitations": [], "evidence_ids": []}]}],
  "target_users": [{"competitor": "", "target_users": [{"persona_name": "", "demographic_or_role": "", "needs": [], "pain_points": [], "usage_scenarios": [], "decision_factors": [], "evidence_ids": []}]}],
  "user_voices": [{"competitor": "", "user_voices": [{"voice_id": "", "sentiment": "positive/negative/neutral", "topic": "", "summary": "", "frequency": "high/medium/low", "source_type": "", "evidence_ids": []}]}]
}
规则：
1. 每个条目必须绑定 evidence_ids。
2. 不确定的信息写 unknown，不要编造。
3. 使用 offering_structure，不要使用 feature_tree。
4. adaptive_schema 用来描述本次行业和证据需要额外抽取的动态字段。"""
    user_prompt = f"""任务：{state['target_product']} vs {', '.join(state['competitors'])}
行业：{state['industry']}
分析模式：{state['analysis_mode']}
Evidence:
{evidence_text}"""
    knowledge_base, trace = await llm.json_chat(
        system_prompt,
        user_prompt,
        fallback=fallback_knowledge_base,
        max_tokens=8192,
    )
    evidence_ids = {ev.get("source_id") for ev in evidences if ev.get("source_id")}
    knowledge_base, schema_issues = validate_knowledge_base(knowledge_base, evidence_ids)

    events = [
        {
            "agent": "structurer",
            "type": "thought",
            "content": f"开始将 {len(evidences)} 张证据卡片结构化为可复用知识。",
            "timestamp": _ts(),
        },
        {
            "agent": "structurer",
            "type": "output",
            "content": f"已为 {len(grouped)} 个产品生成结构化知识。LLM={'启用' if trace.get('used_llm') else '降级'}",
            "timestamp": _ts(),
            "tool_trace": trace,
        },
        {
            "agent": "structurer",
            "type": "handoff",
            "content": "结构化完成，交给 Analyst 生成分析结论。",
            "timestamp": _ts(),
        },
    ]
    if schema_issues:
        events.insert(2, {
            "agent": "structurer",
            "type": "schema_validation",
            "content": f"Schema Guard 修复知识库字段 {len(schema_issues)} 处。",
            "timestamp": _ts(),
            "issues": schema_issues,
        })

    return {"knowledge_base": knowledge_base, "schema_issues": schema_issues, "events": events, "current_agent": "structurer"}

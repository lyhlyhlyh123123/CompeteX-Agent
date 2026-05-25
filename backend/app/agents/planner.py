from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


PRODUCT_MANAGER_DIMENSIONS = [
    "offering_structure",
    "pricing",
    "target_users",
    "user_voices",
    "product_gaps",
    "roadmap",
    "swot",
]

FOUNDER_DIMENSIONS = [
    "market_landscape",
    "competitive_positioning",
    "business_model",
    "target_segments",
    "user_needs",
    "mvp",
    "swot",
]


def _fallback_research_plan(state: AgentState) -> dict:
    mode = state["analysis_mode"]
    if mode == "product_manager":
        return {
            "research_goal": state.get("analysis_goal") or "通过用户调研识别竞品体验差异、痛点和产品迭代机会。",
            "target_respondents": [
                "正在使用目标产品或竞品的真实用户",
                "有过同类产品比较和切换经历的用户",
                "能描述具体使用场景、满意点和痛点的用户",
            ],
            "survey_focus": [
                "使用频率与主要场景",
                "竞品认知和当前主用产品",
                "核心功能满意度",
                "价格与套餐感知",
                "切换意愿和阻碍",
                "开放改进建议",
            ],
            "interview_focus": [
                "为什么选择当前产品",
                "哪些功能不可替代",
                "哪些问题会导致放弃或切换",
                "目标产品最应该优先补齐什么",
            ],
            "required_outputs": [
                "feature_gap_matrix",
                "pricing_comparison",
                "user_pain_points",
                "roadmap_suggestions",
                "swot",
            ],
            "report_template": "product_iteration_report",
            "qa_policy": "product_manager_qa",
        }
    return {
        "research_goal": state.get("analysis_goal") or "通过需求调研验证市场机会、目标细分用户和 MVP 切入点。",
        "target_respondents": [
            "有竞品分析或市场调研需求的创业者、产品负责人或研究人员",
            "正在使用人工搜索、咨询报告、AI 搜索或知识库工具解决类似问题的用户",
            "能描述预算、信任条件和采购决策因素的用户",
        ],
        "survey_focus": [
            "需求强度和调研频率",
            "当前替代方案",
            "时间成本和最大痛点",
            "付费意愿与可接受价格",
            "对 AI 自动报告的信任条件",
            "MVP 期待",
        ],
        "interview_focus": [
            "现在如何完成竞品调研",
            "一次调研最耗时的环节",
            "什么情况下愿意付费",
            "什么证据会提升对 AI 报告的信任",
        ],
        "required_outputs": [
            "market_opportunity",
            "positioning_matrix",
            "business_model_comparison",
            "target_segment",
            "go_to_market_suggestions",
            "mvp_suggestions",
            "swot",
        ],
        "report_template": "founder_strategy_report",
        "qa_policy": "founder_qa",
    }


def _optional_public_sources(state: AgentState) -> list[dict]:
    products = [state["target_product"], *state["competitors"]]
    manual_urls = state.get("manual_urls", [])
    source_urls = state.get("source_urls", [])
    if not manual_urls and not source_urls:
        return []
    return [
        {
            "competitor": product,
            "targets": ["official_website", "pricing_page", "docs_or_reviews"],
            "queries": [
                f"{product} official website",
                f"{product} pricing",
                f"{product} user reviews",
            ],
        }
        for product in products
    ]


async def run(state: AgentState) -> AgentState:
    """Generate a survey-first research plan, falling back to deterministic rules."""
    mode = state["analysis_mode"]
    mode_name = "产品经理模式" if mode == "product_manager" else "创业者模式"
    dimensions = PRODUCT_MANAGER_DIMENSIONS if mode == "product_manager" else FOUNDER_DIMENSIONS
    fallback_plan = _fallback_research_plan(state)
    fallback = {
        "analysis_dimensions": dimensions,
        "research_plan": fallback_plan,
        "public_source_plan": _optional_public_sources(state),
        "survey_required": state.get("need_survey", True),
        "interview_required": state.get("need_interview", True),
        "report_template": fallback_plan["report_template"],
        "qa_policy": fallback_plan["qa_policy"],
        "required_outputs": fallback_plan["required_outputs"],
    }

    system_prompt = """你是 CompeteX-Agent 的 Planner Agent。
当前项目是调研优先的竞品分析系统，不以自动爬取网页为主线。
你要根据用户输入生成可执行的调研方案，只能输出 JSON。

JSON 字段：
{
  "analysis_dimensions": ["分析维度"],
  "research_plan": {
    "research_goal": "本次调研要回答的核心问题",
    "target_respondents": ["目标受访者"],
    "survey_focus": ["问卷必须覆盖的主题"],
    "interview_focus": ["访谈必须深挖的主题"],
    "required_evidence_types": ["survey_result", "user_interview", "uploaded_document"],
    "sample_suggestion": "建议样本量和样本结构",
    "quality_rules": ["质量要求"]
  },
  "public_source_plan": [
    {
      "competitor": "产品名",
      "targets": ["official_website", "pricing_page", "docs_or_reviews"],
      "queries": ["可选公开资料搜索词"]
    }
  ],
  "survey_required": true,
  "interview_required": true,
  "report_template": "product_iteration_report 或 founder_strategy_report",
  "qa_policy": "product_manager_qa 或 founder_qa",
  "required_outputs": ["最终分析必须产出的模块"]
}

要求：
1. 问卷和访谈是主线，公开网页只作为可选补充证据。
2. 产品经理模式关注功能体验、价格、痛点、切换意愿和路线图。
3. 创业者模式关注需求强度、替代方案、付费意愿、信任条件和 MVP。
4. 调研方案要能指导后续 Survey Agent 和 Interview Agent 生成可靠问题。"""
    user_prompt = f"""分析模式：{mode_name}
目标产品：{state['target_product']}
竞品列表：{', '.join(state['competitors'])}
行业：{state['industry']}
分析目标：{state.get('analysis_goal', '')}
需要问卷：{state.get('need_survey', True)}
需要访谈：{state.get('need_interview', True)}
用户提供 URL 数量：{len(state.get('source_urls', [])) + len(state.get('manual_urls', []))}"""
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=4096)
    research_plan = result.get("research_plan", fallback_plan)
    public_source_plan = result.get("public_source_plan", fallback["public_source_plan"])
    dimensions = result.get("analysis_dimensions", dimensions)
    required_outputs = result.get("required_outputs", fallback_plan["required_outputs"])

    events = [
        {
            "agent": "planner",
            "type": "thought",
            "content": f"开始规划 {state['target_product']} 的调研优先竞品分析任务，模式为{mode_name}，对比 {len(state['competitors'])} 个竞品。",
            "timestamp": _ts(),
        },
        {
            "agent": "planner",
            "type": "output",
            "content": f"已生成调研方案：包含 {len(dimensions)} 个分析维度、{len(research_plan.get('survey_focus', []))} 个问卷重点、{len(research_plan.get('interview_focus', []))} 个访谈重点。LLM={'启用' if trace.get('used_llm') else '降级'}",
            "timestamp": _ts(),
            "tool_trace": trace,
        },
        {
            "agent": "planner",
            "type": "handoff",
            "content": "调研方案完成，交给 Survey Agent 生成可发放问卷。",
            "timestamp": _ts(),
        },
    ]

    return {
        "collection_plan": {
            "analysis_dimensions": dimensions,
            "research_plan": research_plan,
            "collection_plan": public_source_plan,
            "public_source_plan": public_source_plan,
            "survey_required": result.get("survey_required", state.get("need_survey", True)),
            "interview_required": result.get("interview_required", state.get("need_interview", True)),
            "report_template": result.get("report_template", fallback_plan["report_template"]),
            "qa_policy": result.get("qa_policy", fallback_plan["qa_policy"]),
            "required_outputs": required_outputs,
        },
        "events": events,
        "current_agent": "planner",
    }

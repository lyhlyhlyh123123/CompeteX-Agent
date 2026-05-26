from __future__ import annotations

from app.agents.state import AgentState
from app.agents.workflow import build_design_workflow_plan, initialize_runtime, now_iso
from app.services.llm_service import LLMService


llm = LLMService()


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
    if state["analysis_mode"] == "product_manager":
        return {
            "research_goal": state.get("analysis_goal") or "通过调研识别竞品体验差异、用户痛点和产品迭代机会。",
            "target_respondents": [
                "正在使用目标产品或竞品的真实用户",
                "有过同类产品比较或切换经历的用户",
                "能够描述具体使用场景、满意点和痛点的用户",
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
            "required_evidence_types": ["survey_result", "user_interview", "uploaded_document"],
            "sample_suggestion": "建议至少收集 20 份问卷和 3-5 份访谈；演示环境可用较小样本跑通闭环。",
            "quality_rules": [
                "问题必须覆盖筛选、行为、满意度、价格、切换、开放反馈",
                "关键结论必须绑定 evidence_ids",
                "问卷题必须可直接填写，包含选择题、判断题、评分题和问答题",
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
            "能够描述预算、信任条件和采购决策因素的用户",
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
        "required_evidence_types": ["survey_result", "user_interview", "uploaded_document"],
        "sample_suggestion": "建议覆盖潜在购买者、实际使用者和替代方案使用者；演示环境可用较小样本跑通闭环。",
        "quality_rules": [
            "问题必须覆盖需求强度、替代方案、痛点、付费、信任、MVP",
            "关键结论必须绑定 evidence_ids",
            "访谈必须包含追问，用于挖掘购买决策和信任条件",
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
当前系统以问卷、AI 访谈和用户上传资料为主要信息来源，不做自动网页爬取。
请根据任务生成可执行调研计划，只输出 JSON。

JSON 字段：
{
  "analysis_dimensions": ["分析维度"],
  "research_plan": {
    "research_goal": "本次调研要回答的核心问题",
    "target_respondents": ["目标受访者"],
    "survey_focus": ["问卷必须覆盖的主题"],
    "interview_focus": ["访谈必须深化的主题"],
    "required_evidence_types": ["survey_result", "user_interview", "uploaded_document"],
    "sample_suggestion": "建议样本量和样本结构",
    "quality_rules": ["质量要求"]
  },
  "public_source_plan": [],
  "survey_required": true,
  "interview_required": true,
  "report_template": "product_iteration_report 或 founder_strategy_report",
  "qa_policy": "product_manager_qa 或 founder_qa",
  "required_outputs": ["最终分析必须产出的模块"]
}

要求：
1. 产品经理模式关注功能体验、价格、痛点、切换意愿和路线图。
2. 创业者模式关注需求强度、替代方案、付费意愿、信任条件和 MVP。
3. 调研计划要能指导 Information Collection Agent 生成可靠问卷和访谈问题。
4. 不要虚构已经收集到的数据。"""
    user_prompt = f"""分析模式：{mode_name}
目标产品：{state['target_product']}
竞品列表：{', '.join(state['competitors'])}
行业：{state['industry']}
分析目标：{state.get('analysis_goal', '')}
需要问卷：{state.get('need_survey', True)}
需要访谈：{state.get('need_interview', True)}
用户提供 URL 数量：{len(state.get('source_urls', [])) + len(state.get('manual_urls', []))}"""
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=4096)
    research_plan = result.get("research_plan", fallback_plan) if isinstance(result, dict) else fallback_plan
    collection_plan = {
        "analysis_dimensions": result.get("analysis_dimensions", dimensions) if isinstance(result, dict) else dimensions,
        "research_plan": research_plan,
        "collection_plan": result.get("public_source_plan", fallback["public_source_plan"]) if isinstance(result, dict) else fallback["public_source_plan"],
        "public_source_plan": result.get("public_source_plan", fallback["public_source_plan"]) if isinstance(result, dict) else fallback["public_source_plan"],
        "survey_required": result.get("survey_required", state.get("need_survey", True)) if isinstance(result, dict) else state.get("need_survey", True),
        "interview_required": result.get("interview_required", state.get("need_interview", True)) if isinstance(result, dict) else state.get("need_interview", True),
        "report_template": result.get("report_template", fallback_plan["report_template"]) if isinstance(result, dict) else fallback_plan["report_template"],
        "qa_policy": result.get("qa_policy", fallback_plan["qa_policy"]) if isinstance(result, dict) else fallback_plan["qa_policy"],
        "required_outputs": result.get("required_outputs", fallback_plan["required_outputs"]) if isinstance(result, dict) else fallback_plan["required_outputs"],
    }
    workflow_plan = build_design_workflow_plan(state, collection_plan)
    workflow_runtime = initialize_runtime(workflow_plan, current_stage="survey_generation")

    events = [
        {
            "agent": "planner",
            "type": "thought",
            "content": f"开始规划 {state['target_product']} 的调研优先竞品分析任务，模式为{mode_name}。",
            "timestamp": now_iso(),
        },
        {
            "agent": "planner",
            "type": "output",
            "content": (
                f"已生成调研方案和 workflow_plan："
                f"{len(collection_plan['analysis_dimensions'])} 个分析维度，"
                f"{len(research_plan.get('survey_focus', []))} 个问卷重点，"
                f"{len(research_plan.get('interview_focus', []))} 个访谈重点。"
                f"LLM={'启用' if trace.get('used_llm') else '降级'}"
            ),
            "timestamp": now_iso(),
            "tool_trace": trace,
        },
        {
            "agent": "planner",
            "type": "handoff",
            "content": "调研计划和状态机已生成，交给 Information Collection Agent 执行 survey_generation。",
            "timestamp": now_iso(),
        },
    ]

    return {
        "collection_plan": collection_plan,
        "workflow_plan": workflow_plan,
        "workflow_runtime": workflow_runtime,
        "current_stage": "survey_generation",
        "events": events,
        "current_agent": "planner",
    }

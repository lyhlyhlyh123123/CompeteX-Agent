from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.agents.task_schema import normalize_task_schema
from app.agents.workflow import build_design_workflow_plan, initialize_runtime
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _optional_public_sources(state: AgentState) -> list[dict]:
    manual_urls = state.get("manual_urls", [])
    sources = []
    for item in manual_urls:
        if isinstance(item, dict) and item.get("url"):
            sources.append({
                "competitor": item.get("competitor") or state["target_product"],
                "source_type": item.get("source_type", "manual_url"),
                "url": item["url"],
                "note": item.get("note", "用户补充 URL，可作为后续公开资料 Evidence。"),
            })
    return sources


def _template_search_tasks(state: AgentState, task_schema: dict) -> list[dict]:
    competitors = [state["target_product"]] + state.get("competitors", [])
    dimensions = task_schema.get("dimensions", [])
    tasks: list[dict] = []
    for comp in competitors:
        for dim in dimensions:
            name = dim.get("name", "")
            label = dim.get("label", "") or name
            tasks.append({
                "competitor": comp,
                "dimension": name,
                "query": f"{comp} {label} review",
            })
            tasks.append({
                "competitor": comp,
                "dimension": name,
                "query": f"{comp} {label} comparison vs",
            })
    return tasks


async def run(state: AgentState) -> AgentState:
    mode_name = "产品经理模式" if state["analysis_mode"] == "product_manager" else "创业者模式"
    fallback_schema = normalize_task_schema({}, state)
    fallback = {
        "task_schema": fallback_schema,
        "research_plan": {
            "research_goal": state.get("analysis_goal") or f"Research {state['target_product']} competitive landscape",
            "target_respondents": [],
            "dimension_focus": [],
            "survey_focus": [],
            "interview_focus": [],
            "analysis_outputs": [],
            "human_input_required": [],
        },
        "public_source_plan": _optional_public_sources(state),
        "search_tasks": _template_search_tasks(state, fallback_schema),
        "survey_required": state.get("need_survey", True),
        "interview_required": state.get("need_interview", True),
        "required_outputs": fallback_schema.get("report_framework", {}).get("sections", []),
    }

    system_prompt = """你是 CompeteX-Agent 的 Planner Agent。
你的任务不是写报告，而是为本次竞品调研生成任务级 task_schema 和 research_plan。

必须只输出 JSON：
{
  "task_schema": {
    "schema_name": "任务级 Schema 名称",
    "core_fields": ["competitor", "dimension", "sentiment", "keywords", "evidence_ids"],
    "dimensions": [
      {
        "name": "维度标识，英文 snake_case",
        "label": "中文标签",
        "description": "这个维度要研究什么",
        "question_goals": ["问卷/访谈要回答的问题"],
        "extraction_slots": ["从问卷/访谈/资料中要抽取的槽位"],
        "qa_rules": {
          "design": ["具体到本行业的该维度设计阶段质检要求"],
          "analysis": ["具体到本行业的该维度分析阶段质检要求"],
          "report": ["具体到本行业的该维度报告阶段质检要求"]
        },
        "report_section": "报告章节名",
        "keywords": ["用于检索和聚合的关键词"]
      }
    ],
    "competitors": ["目标产品和竞品列表"],
    "report_framework": {
      "structure": "dynamic_competitive_research_report",
      "sections": ["执行摘要", "章节名", "来源列表"]
    },
    "evidence_policy": {
      "require_evidence_ids": true,
      "require_quote_for_clue": true,
      "unsupported_claim_action": "revise_or_delete"
    },
    "qa_rules": {
      "design": ["具体到本行业的设计质检要求"],
      "analysis": ["具体到本行业的分析质检要求"],
      "report": ["具体到本行业的报告质检要求"]
    }
  },
  "research_plan": {
    "research_goal": "本次调研要回答的核心问题",
    "target_respondents": [],
    "dimension_focus": [],
    "survey_focus": [],
    "interview_focus": [],
    "analysis_outputs": [],
    "human_input_required": []
  },
  "public_source_plan": [],
  "survey_required": true,
  "interview_required": true,
  "required_outputs": [],
  "search_tasks": [
    {"competitor": "竞品名", "dimension": "维度标识", "query": "高密度中文检索句"}
  ]
}

规则：
1. task_schema 是本任务的统一协议，Collection、Evidence、Clue、Knowledge、Writer、QA 都会读取它。
2. dimensions 必须根据行业、目标产品、竞品和分析模式定制。
3. 产品经理模式偏功能体验、价格、用户反馈、路线图；创业者模式偏市场格局、定位、商业模式、用户细分、MVP。
4. 不要声称已经收集到任何真实数据。
5. qa_rules 必须按阶段(design/analysis/report)分三组，每组规则只适用于该阶段产物。
6. qa_rules 必须具体到行业、目标产品、竞品，不能写空数组或模板占位符。
    7. search_tasks 为每个竞品 × 分析维度生成搜索查询（作为 DuckDuckGo keywords 原样传入）。query 必须包含能触发第三方内容的关键词：
       - 中文竞品 → 加"评测 对比 优缺点 体验 评价"等词
       - 英文竞品 → 加"review vs comparison analysis"等词
       目标：搜到评测文章、用户反馈帖、对比分析页面，而非竞品官网首页。
    8. 绝对禁止使用纯产品名作为 query（例如 "GitHub Copilot" 或 "Claude" 或 "飞书"），每条 query 必须包含至少两个内容类型触发词。
    9. 必须避免搜索词过于宽泛导致返回官网首页的情况。
    正面示例：
       竞品=携程旅行, 维度=pricing → "携程 机票酒店 佣金 对比 飞猪 评测"
       竞品=飞书, 维度=user_experience → "飞书 用户体验 评价 痛点 优缺点"
       竞品=Slack, 维度=pricing → "Slack pricing vs Teams comparison review 2025"
       竞品=GitHub Copilot, 维度=features → "GitHub Copilot vs Cursor vs Codeium comparison review 2025"
       竞品=Claude, 维度=pricing → "Claude pricing vs GPT vs Gemini comparison 2025"
    反面示例（绝对禁止）：
       竞品=GitHub Copilot, 维度=features → "GitHub Copilot features" （❌ 纯产品名+维度，会返回官网）
       竞品=飞书, 维度=user_experience → "飞书 用户体验"（❌ 缺少内容触发词）
       竞品=Slack, 维度=pricing → "Slack 2025"（❌ 太宽泛）
       竞品=Claude, 维度=pricing → "Claude" （❌ 纯产品名）
    每个竞品 × 维度最多 2 条 query。"""

    user_prompt = f"""分析模式：{mode_name}
目标产品：{state['target_product']}
竞品列表：{', '.join(state['competitors'])}
行业：{state['industry']}
调研目标：{state.get('analysis_goal', '')}"""

    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=8192)
    if not isinstance(result, dict):
        result = fallback
    task_schema_raw = result.get("task_schema")
    task_schema = normalize_task_schema(task_schema_raw if isinstance(task_schema_raw, dict) else None, state)
    research_plan = result.get("research_plan") if isinstance(result.get("research_plan"), dict) else fallback["research_plan"]
    search_tasks = result.get("search_tasks") if isinstance(result.get("search_tasks"), list) and result["search_tasks"] else fallback["search_tasks"]
    collection_plan = {
        "task_schema": task_schema,
        "extraction_schema": task_schema,
        "analysis_dimensions": [item["name"] for item in task_schema.get("dimensions", [])],
        "research_plan": research_plan,
        "collection_plan": result.get("public_source_plan", _optional_public_sources(state)),
        "public_source_plan": result.get("public_source_plan", _optional_public_sources(state)),
        "search_tasks": search_tasks,
        "survey_required": bool(result.get("survey_required", state.get("need_survey", True))),
        "interview_required": bool(result.get("interview_required", state.get("need_interview", True))),
        "report_template": task_schema.get("report_framework", {}).get("structure", "dynamic_competitive_research_report"),
        "required_outputs": result.get("required_outputs", task_schema.get("report_framework", {}).get("sections", [])),
    }
    workflow_plan = build_design_workflow_plan({**state, "collection_plan": collection_plan}, collection_plan)
    runtime = initialize_runtime(workflow_plan)
    return {
        "collection_plan": collection_plan,
        "workflow_plan": workflow_plan,
        "workflow_runtime": runtime,
        "current_agent": "planner",
        "current_stage": "survey_generation",
        "events": [
            {
                "agent": "planner",
                "type": "thought",
                "content": f"Planner 生成 task_schema：{len(task_schema.get('dimensions', []))} 个维度，{len(search_tasks)} 条搜索查询。",
                "timestamp": _ts(),
                "tool_trace": trace,
            },
            {
                "agent": "planner",
                "type": "handoff",
                "content": "调研计划完成，交给 Information Collection Agent 按 task_schema 生成问卷。",
                "timestamp": _ts(),
            },
        ],
    }


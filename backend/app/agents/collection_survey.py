from __future__ import annotations
import json
import re

from datetime import datetime, timedelta, timezone

from app.agents.schema_guard import validate_survey_questions
from app.agents.state import AgentState
from app.agents.task_schema import default_dimension, dimension_prompt_enum, get_task_schema
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _product_options(state: AgentState) -> list[str]:
    return [state["target_product"], *state.get("competitors", []), "都没有使用过", "其他"]


def _default_options(question_type: str) -> list[str]:
    if question_type == "boolean":
        return ["是", "否", "不确定"]
    if question_type in {"single_choice", "multiple_choice"}:
        return ["非常符合", "比较符合", "一般", "不太符合", "完全不符合"]
    return []


def _fallback_questions(state: AgentState) -> list[dict]:
    schema = get_task_schema(state)
    products = _product_options(state)
    questions: list[dict] = [
        {
            "question": "你的角色或身份是？",
            "question_type": "single_choice",
            "dimension": "respondent_profile",
            "options": ["产品/业务负责人", "研发/设计/运营", "创始人/管理者", "普通用户", "其他"],
            "required": True,
        },
        {
            "question": "你是否使用过以下产品或替代方案？",
            "question_type": "multiple_choice",
            "dimension": "respondent_profile",
            "options": products,
            "required": True,
        },
        {
            "question": "你当前最常使用哪个产品或方案？",
            "question_type": "single_choice",
            "dimension": "respondent_profile",
            "options": products,
            "required": True,
        },
    ]
    type_cycle = ["single_choice", "multiple_choice", "boolean"]
    for index, dim in enumerate(schema.get("dimensions", []), start=1):
        qtype = type_cycle[(index - 1) % len(type_cycle)]
        if qtype == "multiple_choice":
            question = f"关于「{dim['label']}」，哪些因素最影响你的选择？"
        elif qtype == "boolean":
            question = f"你是否认为「{dim['label']}」是选择产品时的重要因素？"
        else:
            question = f"你如何评价当前产品在「{dim['label']}」方面的表现？"
        questions.append({
            "question": question,
            "question_type": qtype,
            "dimension": dim["name"],
            "options": _default_options(qtype),
            "required": True,
        })
    while len(questions) < 10:
        dim = schema["dimensions"][(len(questions) - 3) % len(schema["dimensions"])]
        questions.append({
            "question": f"如果优先改进「{dim['label']}」，你更关注哪一类收益？",
            "question_type": "single_choice",
            "dimension": dim["name"],
            "options": ["效率提升", "成本降低", "体验更好", "风险更低", "不确定"],
            "required": True,
        })
    return questions[:12]


def _research_plan(state: AgentState) -> dict:
    plan = state.get("collection_plan", {})
    return plan.get("research_plan", {}) if isinstance(plan, dict) else {}


def _normalize_question(item: dict, index: int, state: AgentState) -> dict | None:
    question = str(item.get("question", "")).strip()
    if not question:
        return None
    question_type = str(item.get("question_type", "text")).strip()
    if question_type in {"judgement", "judge", "yes_no"}:
        question_type = "boolean"
    if question_type not in {"single_choice", "multiple_choice", "boolean"}:
        question_type = "single_choice"
    options = item.get("options", [])
    if not isinstance(options, list):
        options = []
    options = [str(option).strip() for option in options if str(option).strip()]
    if not options:
        options = _default_options(question_type)
    qid = str(item.get("question_id", "") or "").strip()
    if not re.match(r'survey_q_\d{2}$', qid):
        qid = f"survey_q_{index:02d}"
    return {
        "question_id": qid,
        "question": question,
        "question_type": question_type,
        "dimension": item.get("dimension") or default_dimension(state),
        "options": options,
        "required": item.get("required", True),
    }


async def run(state: AgentState) -> AgentState:
    if not state.get("need_survey", False):
        return {"events": [{"agent": "information_collection", "type": "skipped", "content": "任务未启用问卷，跳过 survey_generation。", "timestamp": _ts()}]}

    schema = get_task_schema(state)
    fallback_questions = _fallback_questions(state)
    research_plan = _research_plan(state)
    qa_result = state.get("stage_qa_result", {}) or {}
    qa_feedback = qa_result if state.get("current_stage") == "survey_generation" and qa_result.get("target_stage") == "survey_generation" else {}
    rework_instruction = ""
    if qa_feedback and not qa_feedback.get("passed", True):
        top_issues = qa_feedback.get("issues", [])[:3]
        rework_instruction = f"""
这是 QA 打回后的修订，请修复以下问题：
{json.dumps(top_issues, ensure_ascii=False)}"""

    system_prompt = f"""你是 CompeteX-Agent 的 Information Collection Agent，当前执行 survey_generation。
请严格读取 Planner 的 task_schema，生成可直接发放和填写的结构化问卷。

只能输出 JSON：
{{
  "questions": [
    {{
      "question": "问题文本",
      "question_type": "single_choice/multiple_choice/boolean",
      "dimension": "{dimension_prompt_enum(state)}",
      "options": ["可直接勾选的选项"],
      "required": true
    }}
  ]
}}

规则：
1. 题目必须服务于 task_schema.dimensions，dimension 只能使用给定维度或 respondent_profile。
2. 只允许单选、多选、判断题，方便后续代码结构化抽取。
3. 每道题都必须给可直接勾选的 options。
4. 问题要中立，不能诱导用户认为目标产品更好。
5. 不要写成通用模板，必须结合行业、目标产品、竞品和调研目标。"""

    user_prompt = f"""分析模式：{state['analysis_mode']}
目标产品：{state['target_product']}
竞品：{', '.join(state['competitors'])}
行业：{state['industry']}
调研目标：{state.get('analysis_goal', '')}
task_schema：{schema}
Planner research_plan：{research_plan}
QA 修订要求：{rework_instruction or '无'}"""

    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback={"questions": fallback_questions}, max_tokens=4096)
    raw_questions = result.get("questions", fallback_questions) if isinstance(result, dict) else fallback_questions
    normalized = [_normalize_question(item, index, state) for index, item in enumerate(raw_questions, start=1)]
    survey_questions = [item for item in normalized if item]
    if len(survey_questions) < 8:
        survey_questions = [_normalize_question(item, index, state) for index, item in enumerate(fallback_questions, start=1)]
        survey_questions = [item for item in survey_questions if item]
    survey_questions, schema_issues = validate_survey_questions(survey_questions, default_dimension(state))

    return {
        "survey_questions": survey_questions,
        "schema_issues": schema_issues,
        "events": [
            {
                "agent": "information_collection",
                "type": "output",
                "content": f"{'已根据 QA 反馈重写' if rework_instruction else '已生成'} {len(survey_questions)} 道 schema-driven 可填写问卷题。LLM={'启用' if trace.get('used_llm') else '降级'}",
                "timestamp": _ts(),
                "tool_trace": trace,
                "revision_of": qa_feedback if rework_instruction else {},
            },
            {
                "agent": "information_collection",
                "type": "handoff",
                "content": "survey_generation 阶段完成，交给统一 QA Agent 检查问卷质量。",
                "timestamp": _ts(),
            },
        ],
    }

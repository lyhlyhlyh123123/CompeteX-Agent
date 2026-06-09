from __future__ import annotations
import json
import re

from datetime import datetime, timedelta, timezone

from app.agents.schema_guard import validate_interview_guide
from app.agents.state import AgentState
from app.agents.task_schema import default_dimension, dimension_prompt_enum, get_task_schema
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _research_plan(state: AgentState) -> dict:
    plan = state.get("collection_plan", {})
    return plan.get("research_plan", {}) if isinstance(plan, dict) else {}


def _fallback_guide(state: AgentState) -> list[dict]:
    schema = get_task_schema(state)
    guide = [
        {
            "question": f"你最近一次接触 {state['target_product']} 或相关竞品/替代方案是在什么场景？",
            "dimension": "respondent_profile",
            "followups": ["当时要完成什么任务？", "为什么会选择这个产品或方案？"],
        }
    ]
    for dim in schema.get("dimensions", []):
        goals = dim.get("question_goals", [])
        base = goals[0] if goals else f"了解受访者在「{dim['label']}」方面的真实判断"
        guide.append({
            "question": f"围绕「{dim['label']}」，{base}？",
            "dimension": dim["name"],
            "followups": [
                "能举一个最近发生的具体例子吗？",
                "这个因素会如何影响你的选择或决策？",
                "如果要改进，你最希望先改变什么？",
            ],
        })
    return guide[:8]


def _normalize(item: dict, index: int, state: AgentState) -> dict | None:
    question = str(item.get("question", "")).strip()
    if not question:
        return None
    followups = item.get("followups", [])
    if not isinstance(followups, list):
        followups = []
    qid = str(item.get("question_id", "") or "").strip()
    if not re.match(r'interview_q_\d{2}$', qid):
        qid = f"interview_q_{index:02d}"
    return {
        "question_id": qid,
        "question": question,
        "dimension": item.get("dimension") or default_dimension(state),
        "followups": [str(value).strip() for value in followups if str(value).strip()],
    }


async def run(state: AgentState) -> AgentState:
    if not state.get("need_interview", False):
        return {"events": [{"agent": "information_collection", "type": "skipped", "content": "任务未启用访谈，跳过 interview_generation。", "timestamp": _ts()}]}

    schema = get_task_schema(state)
    fallback = {"guide": _fallback_guide(state)}
    research_plan = _research_plan(state)
    qa_result = state.get("stage_qa_result", {}) or {}
    qa_feedback = qa_result if state.get("current_stage") == "interview_generation" and qa_result.get("target_stage") == "interview_generation" else {}
    rework_instruction = ""
    if qa_feedback and not qa_feedback.get("passed", True):
        top_issues = qa_feedback.get("issues", [])[:3]
        rework_instruction = f"""
这是 QA 打回后的修订，请修复以下问题：
{json.dumps(top_issues, ensure_ascii=False)}"""

    system_prompt = f"""你是 CompeteX-Agent 的 Information Collection Agent，当前执行 interview_generation。
请基于 Planner 的 task_schema 生成半结构化 AI 访谈提纲。

只能输出 JSON：
{{
  "guide": [
    {{"question": "主问题", "dimension": "{dimension_prompt_enum(state)}", "followups": ["追问1", "追问2"]}}
  ]
}}

规则：
1. dimension 必须来自 task_schema.dimensions 或 respondent_profile。
2. 每个主问题必须配 2-3 个追问，用来挖掘原因、场景、证据和决策因素。
3. 访谈可以开放表达，后续由 LLM 按同一 task_schema 抽取线索。
4. 问题必须中立，不要诱导用户夸目标产品。"""

    user_prompt = f"""分析模式：{state['analysis_mode']}
目标产品：{state['target_product']}
竞品：{', '.join(state['competitors'])}
行业：{state['industry']}
调研目标：{state.get('analysis_goal', '')}
task_schema：{schema}
Planner research_plan：{research_plan}
QA 修订要求：{rework_instruction or '无'}"""

    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=4096)
    raw_guide = result.get("guide", fallback["guide"]) if isinstance(result, dict) else fallback["guide"]
    normalized = [_normalize(item, index, state) for index, item in enumerate(raw_guide, start=1)]
    interview_guide = [item for item in normalized if item]
    if len(interview_guide) < 5:
        interview_guide = [_normalize(item, index, state) for index, item in enumerate(fallback["guide"], start=1)]
        interview_guide = [item for item in interview_guide if item]
    interview_guide, schema_issues = validate_interview_guide(interview_guide, default_dimension(state))

    return {
        "interview_guide": interview_guide,
        "schema_issues": schema_issues,
        "events": [
            {
                "agent": "information_collection",
                "type": "output",
                "content": f"{'已根据 QA 反馈重写' if rework_instruction else '已生成'} {len(interview_guide)} 条 schema-driven 访谈提纲。LLM={'启用' if trace.get('used_llm') else '降级'}",
                "timestamp": _ts(),
                "tool_trace": trace,
                "revision_of": qa_feedback if rework_instruction else {},
            },
            {
                "agent": "information_collection",
                "type": "handoff",
                "content": "interview_generation 阶段完成，交给统一 QA Agent 检查访谈质量。",
                "timestamp": _ts(),
            },
        ],
    }


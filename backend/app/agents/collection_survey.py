from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.agents.schema_guard import validate_survey_questions
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _product_options(state: AgentState) -> list[str]:
    return [state["target_product"], *state["competitors"], "都没有使用过", "其他"]


def _pm_fallback(state: AgentState) -> list[dict]:
    products = _product_options(state)
    return [
        {
            "question": "你的角色是？",
            "question_type": "single_choice",
            "dimension": "background",
            "options": ["产品经理", "研发工程师", "设计师", "运营/增长", "管理者", "其他"],
        },
        {
            "question": f"你是否使用过 {state['target_product']} 或以下竞品？",
            "question_type": "multiple_choice",
            "dimension": "screening",
            "options": products,
        },
        {
            "question": "你目前最常使用哪个产品？",
            "question_type": "single_choice",
            "dimension": "competitor_awareness",
            "options": products,
        },
        {
            "question": "你使用这类产品的频率是？",
            "question_type": "single_choice",
            "dimension": "behavior",
            "options": ["每天多次", "每天一次", "每周几次", "偶尔使用", "几乎不用"],
        },
        {
            "question": "你主要在什么场景使用这类产品？",
            "question_type": "multiple_choice",
            "dimension": "behavior",
            "options": ["代码补全", "代码解释", "调试/修复", "重构", "生成测试", "项目级问答", "自动执行任务", "其他"],
        },
        {
            "question": "请为你当前主用产品的整体满意度打分。",
            "question_type": "rating",
            "dimension": "satisfaction",
            "options": ["1", "2", "3", "4", "5"],
        },
        {
            "question": "你认为当前主用产品的价格/套餐是否可以接受？",
            "question_type": "single_choice",
            "dimension": "pricing",
            "options": ["非常可以接受", "基本可以接受", "一般", "偏贵", "完全不能接受", "不清楚价格"],
        },
        {
            "question": f"如果 {state['target_product']} 在关键功能上明显更好，你是否愿意切换？",
            "question_type": "boolean",
            "dimension": "switching",
            "options": ["是", "否", "不确定"],
        },
        {
            "question": "哪些因素最可能促使你切换到另一个产品？",
            "question_type": "multiple_choice",
            "dimension": "switching",
            "options": ["补全更准", "上下文理解更强", "价格更低", "IDE 体验更好", "隐私/安全更可靠", "团队协作更方便", "迁移成本更低"],
        },
        {
            "question": f"你希望 {state['target_product']} 优先改进什么？",
            "question_type": "text",
            "dimension": "open_feedback",
            "options": [],
        },
    ]


def _founder_fallback(state: AgentState) -> list[dict]:
    return [
        {
            "question": "你的角色或团队背景是？",
            "question_type": "single_choice",
            "dimension": "background",
            "options": ["创始人/联合创始人", "产品负责人", "市场/增长", "投资/咨询", "学生/研究者", "其他"],
        },
        {
            "question": "你是否经常需要做竞品分析或市场调研？",
            "question_type": "boolean",
            "dimension": "screening",
            "options": ["是", "否", "偶尔"],
        },
        {
            "question": "你现在主要如何完成竞品分析？",
            "question_type": "multiple_choice",
            "dimension": "competitor_awareness",
            "options": ["人工搜索整理", "咨询报告", "Perplexity/搜索引擎", "Notion/表格手动记录", "内部调研", "还没有固定方法"],
        },
        {
            "question": "一次完整竞品分析通常需要多久？",
            "question_type": "single_choice",
            "dimension": "behavior",
            "options": ["1 小时以内", "半天", "1-2 天", "3-5 天", "1 周以上"],
        },
        {
            "question": "当前方案最痛苦的环节是什么？",
            "question_type": "multiple_choice",
            "dimension": "user_needs",
            "options": ["找资料", "判断资料可靠性", "整理证据", "结构化对比", "写报告", "复核结论", "团队协作"],
        },
        {
            "question": "你对 AI 自动生成竞品分析报告的信任程度是？",
            "question_type": "rating",
            "dimension": "satisfaction",
            "options": ["1", "2", "3", "4", "5"],
        },
        {
            "question": "你是否愿意为自动化竞品分析工具付费？",
            "question_type": "boolean",
            "dimension": "pricing",
            "options": ["是", "否", "视价格而定"],
        },
        {
            "question": "你可以接受的月付价格区间是？",
            "question_type": "single_choice",
            "dimension": "pricing",
            "options": ["0-99 元", "100-299 元", "300-999 元", "1000 元以上", "只接受按次付费"],
        },
        {
            "question": "什么条件会让你更愿意切换到新的调研工具？",
            "question_type": "multiple_choice",
            "dimension": "switching",
            "options": ["来源可追溯", "报告可复核", "速度更快", "成本更低", "支持团队协作", "可导出标准报告", "结论更可信"],
        },
        {
            "question": f"如果要做 {state['target_product']} 的 MVP，你认为最应该优先解决什么？",
            "question_type": "text",
            "dimension": "open_feedback",
            "options": [],
        },
    ]


def _default_options(question_type: str) -> list[str]:
    if question_type == "boolean":
        return ["是", "否", "不确定"]
    if question_type == "rating":
        return ["1", "2", "3", "4", "5"]
    if question_type in {"single_choice", "multiple_choice"}:
        return ["选项 A", "选项 B", "选项 C", "其他"]
    return []


def _normalize_question(item: dict, index: int) -> dict | None:
    question = str(item.get("question", "")).strip()
    if not question:
        return None
    question_type = str(item.get("question_type", "text")).strip()
    if question_type in {"judgement", "judge", "yes_no"}:
        question_type = "boolean"
    if question_type not in {"single_choice", "multiple_choice", "rating", "text", "boolean"}:
        question_type = "text"
    options = item.get("options", [])
    if not isinstance(options, list):
        options = []
    options = [str(option).strip() for option in options if str(option).strip()]
    if question_type != "text" and not options:
        options = _default_options(question_type)
    return {
        "question_id": f"survey_q_{index:02d}",
        "question": question,
        "question_type": question_type,
        "dimension": item.get("dimension", "user_voices"),
        "options": options,
        "required": item.get("required", True),
    }


def _research_plan(state: AgentState) -> dict:
    plan = state.get("collection_plan", {})
    return plan.get("research_plan", {}) if isinstance(plan, dict) else {}


async def run(state: AgentState) -> AgentState:
    if not state.get("need_survey", False):
        return {
            "events": [
                {
                    "agent": "information_collection",
                    "type": "skipped",
                    "content": "任务未启用问卷，跳过 survey_generation 阶段。",
                    "timestamp": _ts(),
                }
            ],
        }

    fallback_questions = _pm_fallback(state) if state["analysis_mode"] == "product_manager" else _founder_fallback(state)
    research_plan = _research_plan(state)
    qa_feedback = state.get("stage_qa_result", {}) if state.get("current_stage") == "survey_generation" else {}
    rework_instruction = ""
    if qa_feedback and not qa_feedback.get("passed", True):
        rework_instruction = (
            "\n这是一次 QA 打回后的修订。必须逐条修复以下问题，避免复用原问卷缺陷："
            f"{qa_feedback.get('issues', [])}"
        )
    system_prompt = """你是 CompeteX-Agent 的 Information Collection Agent，当前执行 survey_generation 阶段。
请为竞品分析生成一份可以直接发放和填写的结构化问卷，只能输出 JSON。
JSON 格式：
{
  "questions": [
    {
      "question": "问题文本",
      "question_type": "single_choice/multiple_choice/boolean/rating/text",
      "dimension": "screening/background/competitor_awareness/behavior/satisfaction/pricing/switching/open_feedback",
      "options": ["选项"],
      "required": true
    }
  ]
}
要求：
1. 必须覆盖判断题、单选题、多选题、评分题、问答题。
2. 单选、多选、判断、评分题必须给出可直接勾选的 options。
3. 问题要中立、可发放给真实用户，不要诱导用户认为目标产品更好。
4. 必须优先服从 Planner Agent 的 research_plan，不要把问卷写成通用模板。
5. 产品经理模式关注使用场景、功能满意度、价格、切换意愿、改进建议。
6. 创业者模式关注需求强度、替代方案、痛点、付费意愿、信任条件、MVP。"""
    user_prompt = f"""分析模式：{state['analysis_mode']}
目标产品：{state['target_product']}
竞品：{', '.join(state['competitors'])}
行业：{state['industry']}
调研目标：{state.get('analysis_goal', '')}
Planner research_plan：{research_plan}
QA 修订要求：{rework_instruction or '无'}"""
    fallback = {"questions": fallback_questions}
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=4096)
    raw_questions = result.get("questions", fallback_questions)
    normalized = [_normalize_question(item, index) for index, item in enumerate(raw_questions, start=1)]
    survey_questions = [item for item in normalized if item]
    if len(survey_questions) < 8:
        survey_questions = [_normalize_question(item, index) for index, item in enumerate(fallback_questions, start=1)]
        survey_questions = [item for item in survey_questions if item]
    survey_questions, schema_issues = validate_survey_questions(survey_questions)

    events = [
            {
                "agent": "information_collection",
                "type": "output",
                "content": f"{'已根据 QA 反馈重写' if rework_instruction else '已生成'} {len(survey_questions)} 道可填写问卷题，包含选择题、判断题、评分题和问答题。LLM={'启用' if trace.get('used_llm') else '降级'}",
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
    ]
    if schema_issues:
        events.insert(1, {
            "agent": "information_collection",
            "type": "schema_validation",
            "content": f"Schema Guard 自动修复问卷字段 {len(schema_issues)} 处，继续进入 QA。",
            "timestamp": _ts(),
            "issues": schema_issues,
        })

    return {
        "survey_questions": survey_questions,
        "schema_issues": schema_issues,
        "events": events,
    }

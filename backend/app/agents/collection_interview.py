from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.agents.schema_guard import validate_interview_guide
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _research_plan(state: AgentState) -> dict:
    plan = state.get("collection_plan", {})
    return plan.get("research_plan", {}) if isinstance(plan, dict) else {}


def _fallback_guide(state: AgentState) -> list[dict]:
    target = state["target_product"]
    competitors = "、".join(state["competitors"])
    if state["analysis_mode"] == "product_manager":
        return [
            {
                "question": f"你最近一次使用 {target} 或 {competitors} 是在什么场景？",
                "dimension": "behavior",
                "followups": ["当时要完成什么任务？", "这个场景出现的频率高吗？"],
            },
            {
                "question": "你为什么选择当前主用产品，而不是其他竞品？",
                "dimension": "competitor_awareness",
                "followups": ["这个选择是个人习惯还是团队要求？", "有没有比较过替代方案？"],
            },
            {
                "question": "哪些功能或体验对你来说最不可替代？",
                "dimension": "offering_structure",
                "followups": ["能举一个具体例子吗？", "这个功能缺失会造成什么影响？"],
            },
            {
                "question": "当前主用产品最让你不满意的问题是什么？",
                "dimension": "user_voices",
                "followups": ["这个问题出现频率如何？", "你现在如何绕过这个问题？"],
            },
            {
                "question": "你如何评价当前产品的价格、套餐和使用限制？",
                "dimension": "pricing",
                "followups": ["哪些限制会影响购买或续费？", "你觉得合理价格区间是多少？"],
            },
            {
                "question": f"如果 {target} 想吸引你切换，最需要先解决什么？",
                "dimension": "switching",
                "followups": ["哪些条件会让你立刻尝试？", "哪些风险会阻止你切换？"],
            },
            {
                "question": "如果让你安排下一阶段产品路线图，你会如何排序？",
                "dimension": "roadmap",
                "followups": ["为什么这样排序？", "哪些能力是必须先做的？"],
            },
        ]
    return [
        {
            "question": "你现在如何完成竞品分析或市场调研？",
            "dimension": "current_solution",
            "followups": ["具体会用哪些工具？", "哪些环节最依赖人工判断？"],
        },
        {
            "question": "一次完整调研通常要花多久，成本主要在哪里？",
            "dimension": "behavior",
            "followups": ["时间花在资料收集、整理还是写报告？", "有没有因为太慢而放弃调研？"],
        },
        {
            "question": "当前方案最痛苦或最不可靠的环节是什么？",
            "dimension": "user_needs",
            "followups": ["这个痛点会影响业务决策吗？", "你现在如何降低风险？"],
        },
        {
            "question": "你在什么情况下会信任 AI 生成的竞品分析报告？",
            "dimension": "trust",
            "followups": ["来源引用、可复核、人工确认哪个更重要？", "哪些错误是不能接受的？"],
        },
        {
            "question": "你是否愿意为自动化竞品分析工具付费？",
            "dimension": "pricing",
            "followups": ["按次付费和订阅你更接受哪种？", "预算大概是多少？"],
        },
        {
            "question": f"如果 {target} 只做 MVP，你认为必须包含哪些能力？",
            "dimension": "mvp",
            "followups": ["哪些能力可以后置？", "第一个可购买版本必须证明什么价值？"],
        },
    ]


def _normalize(item: dict, index: int) -> dict | None:
    question = str(item.get("question", "")).strip()
    if not question:
        return None
    followups = item.get("followups", [])
    if not isinstance(followups, list):
        followups = []
    return {
        "question_id": f"interview_q_{index:02d}",
        "question": question,
        "dimension": item.get("dimension", "user_voices"),
        "followups": [str(value).strip() for value in followups if str(value).strip()],
    }


async def run(state: AgentState) -> AgentState:
    if not state.get("need_interview", False):
        return {
            "events": [
                {
                    "agent": "information_collection",
                    "type": "skipped",
                    "content": "任务未启用访谈，跳过 interview_generation 阶段。",
                    "timestamp": _ts(),
                }
            ],
        }

    research_plan = _research_plan(state)
    fallback = {"guide": _fallback_guide(state)}
    qa_feedback = state.get("stage_qa_result", {}) if state.get("current_stage") == "interview_generation" else {}
    rework_instruction = ""
    if qa_feedback and not qa_feedback.get("passed", True):
        rework_instruction = (
            "\n这是一次 QA 打回后的修订。必须逐条修复以下问题，补足追问和缺失维度："
            f"{qa_feedback.get('issues', [])}"
        )
    system_prompt = """你是 CompeteX-Agent 的 Information Collection Agent，当前执行 interview_generation 阶段。
请基于 Planner Agent 的 research_plan 生成半结构化访谈提纲，只能输出 JSON。
JSON 格式：
{
  "guide": [
    {"question": "主问题", "dimension": "维度", "followups": ["追问1", "追问2"]}
  ]
}
要求：
1. 访谈问题必须服务于本次竞品分析目标，不要写成泛泛的满意度访谈。
2. 每个主问题必须配 2-3 个追问，用来挖掘原因、场景、证据和决策因素。
3. 产品经理模式关注功能差距、使用场景、痛点、价格、切换、路线图。
4. 创业者模式关注替代方案、需求强度、付费意愿、信任条件、MVP 和进入策略。"""
    user_prompt = f"""分析模式：{state['analysis_mode']}
目标产品：{state['target_product']}
竞品：{', '.join(state['competitors'])}
行业：{state['industry']}
调研目标：{state.get('analysis_goal', '')}
Planner research_plan：{research_plan}
QA 修订要求：{rework_instruction or '无'}"""
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=4096)
    raw_guide = result.get("guide", fallback["guide"])
    normalized = [_normalize(item, index) for index, item in enumerate(raw_guide, start=1)]
    interview_guide = [item for item in normalized if item]
    if len(interview_guide) < 5:
        interview_guide = [_normalize(item, index) for index, item in enumerate(fallback["guide"], start=1)]
        interview_guide = [item for item in interview_guide if item]
    interview_guide, schema_issues = validate_interview_guide(interview_guide)

    events = [
            {
                "agent": "information_collection",
                "type": "output",
                "content": f"{'已根据 QA 反馈重写' if rework_instruction else '已生成'} {len(interview_guide)} 条动态访谈提纲，并绑定追问。LLM={'启用' if trace.get('used_llm') else '降级'}",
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
    ]
    if schema_issues:
        events.insert(1, {
            "agent": "information_collection",
            "type": "schema_validation",
            "content": f"Schema Guard 自动修复访谈提纲字段 {len(schema_issues)} 处，继续进入 QA。",
            "timestamp": _ts(),
            "issues": schema_issues,
        })

    return {
        "interview_guide": interview_guide,
        "schema_issues": schema_issues,
        "events": events,
    }

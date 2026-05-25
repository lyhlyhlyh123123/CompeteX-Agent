from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


REQUIRED_KEYWORDS = {
    "goal": ["为什么", "目标", "希望"],
    "background": ["现在", "当前", "背景"],
    "competitor_experience": ["产品", "竞品", "使用"],
    "pain_probe": ["痛苦", "问题", "困难", "不满意"],
    "pricing": ["付费", "价格", "预算"],
    "switching": ["切换", "放弃", "选择"],
    "open_advice": ["建议", "还有", "补充"],
}


async def run(state: AgentState) -> AgentState:
    guide = state.get("interview_guide", [])
    text = "\n".join(question.get("question", "") for question in guide)
    followup_count = sum(len(question.get("followups", [])) for question in guide)
    issues = []

    if len(guide) < 6:
        issues.append({
            "issue_type": "weak_interview_guide",
            "severity": "high",
            "location": "interview.guide",
            "message": "访谈提纲问题数量不足，难以支持深入追问。",
            "target_agent": "interview",
            "required_action": "补充背景、竞品体验、痛点、付费和开放建议问题。",
        })

    if followup_count < 3:
        issues.append({
            "issue_type": "missing_followups",
            "severity": "medium",
            "location": "interview.followups",
            "message": "访谈提纲缺少追问，可能难以挖掘真实原因。",
            "target_agent": "interview",
            "required_action": "为关键问题补充 2-3 个追问。",
        })

    for key, keywords in REQUIRED_KEYWORDS.items():
        if not any(keyword in text for keyword in keywords):
            issues.append({
                "issue_type": "missing_interview_dimension",
                "severity": "high" if key in {"pain_probe", "pricing"} else "medium",
                "location": f"interview.{key}",
                "message": f"访谈提纲缺少 {key} 相关问题。",
                "target_agent": "interview",
                "required_action": "补充该维度问题，确保访谈能支撑后续分析。",
            })

    high = [issue for issue in issues if issue["severity"] == "high"]
    medium = [issue for issue in issues if issue["severity"] == "medium"]
    score = max(0, 100 - len(high) * 25 - len(medium) * 10)
    passed = not high and score >= 70
    result = {
        "passed": passed,
        "score": score,
        "issues": issues,
        "next_node": "" if passed else "interview",
    }
    next_iterations = state.get("interview_iterations", 0) + (0 if passed else 1)

    return {
        "interview_qa_result": result,
        "interview_iterations": next_iterations,
        "events": [
            {
                "agent": "interview_qa",
                "type": "output",
                "content": f"访谈 QA {'通过' if passed else '未通过'}，得分 {score}，问题 {len(issues)} 个。",
                "timestamp": _ts(),
            },
            {
                "agent": "interview_qa",
                "type": "handoff",
                "content": "访谈提纲通过，进入资料汇聚。" if passed else f"访谈提纲需要打回 Interview Designer 修正，当前返工轮次 {next_iterations}。",
                "timestamp": _ts(),
                "route": "" if passed else "interview",
                "issues": issues,
            },
        ],
        "current_agent": "interview_qa",
    }

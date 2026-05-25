from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


REQUIRED_KEYWORDS = {
    "screening": ["是否", "使用过", "角色"],
    "background": ["角色", "背景", "身份"],
    "competitor_awareness": ["竞品", "产品", "使用过", "最常使用"],
    "behavior": ["场景", "频率", "使用"],
    "satisfaction": ["满意", "评价", "打分"],
    "pricing": ["价格", "付费", "套餐", "接受"],
    "switching": ["切换", "更换", "迁移"],
    "open_feedback": ["建议", "开放", "补充", "改进"],
}


async def run(state: AgentState) -> AgentState:
    questions = state.get("survey_questions", [])
    text = "\n".join(question.get("question", "") for question in questions)
    issues = []

    if len(questions) < 8:
        issues.append({
            "issue_type": "weak_survey_design",
            "severity": "high",
            "location": "survey.questions",
            "message": "问卷题目数量不足，建议至少覆盖 8-12 道核心问题。",
            "target_agent": "survey",
            "required_action": "补充筛选题、背景题、价格敏感度、切换意愿和开放反馈题。",
        })

    for key, keywords in REQUIRED_KEYWORDS.items():
        if not any(keyword in text for keyword in keywords):
            issues.append({
                "issue_type": "missing_survey_dimension",
                "severity": "high" if key in {"pricing", "switching", "screening"} else "medium",
                "location": f"survey.{key}",
                "message": f"问卷缺少 {key} 相关问题。",
                "target_agent": "survey",
                "required_action": "补充该维度问题，确保能支撑后续分析。",
            })

    leading_words = ["是不是", "难道", "显然", "你是否认为我们的产品更好"]
    if any(word in text for word in leading_words):
        issues.append({
            "issue_type": "leading_question",
            "severity": "medium",
            "location": "survey.questions",
            "message": "问卷中可能存在诱导性表达。",
            "target_agent": "survey",
            "required_action": "改写为中性问题。",
        })

    high = [issue for issue in issues if issue["severity"] == "high"]
    medium = [issue for issue in issues if issue["severity"] == "medium"]
    score = max(0, 100 - len(high) * 25 - len(medium) * 10)
    passed = not high and score >= 70
    result = {
        "passed": passed,
        "score": score,
        "issues": issues,
        "next_node": "" if passed else "survey",
    }
    next_iterations = state.get("survey_iterations", 0) + (0 if passed else 1)

    return {
        "survey_qa_result": result,
        "survey_iterations": next_iterations,
        "events": [
            {
                "agent": "survey_qa",
                "type": "output",
                "content": f"问卷 QA {'通过' if passed else '未通过'}，得分 {score}，问题 {len(issues)} 个。",
                "timestamp": _ts(),
            },
            {
                "agent": "survey_qa",
                "type": "handoff",
                "content": "问卷设计通过，进入访谈设计。" if passed else f"问卷设计需要打回 Survey Designer 修正，当前返工轮次 {next_iterations}。",
                "timestamp": _ts(),
                "route": "" if passed else "survey",
                "issues": issues,
            },
        ],
        "current_agent": "survey_qa",
    }

from __future__ import annotations

from typing import Any


def issue(agent: str, location: str, message: str, severity: str = "medium") -> dict[str, Any]:
    return {
        "issue_type": "schema_validation",
        "severity": severity,
        "location": location,
        "message": message,
        "target_agent": agent,
        "required_action": "按当前任务 task_schema 补齐字段，或由当前 Agent 自动修复后继续。",
    }


def validate_survey_questions(questions: list[dict], default_dimension: str = "general") -> tuple[list[dict], list[dict]]:
    fixed: list[dict] = []
    issues: list[dict] = []
    valid_types = {"single_choice", "multiple_choice", "boolean"}
    for index, question in enumerate(questions, start=1):
        if not isinstance(question, dict):
            issues.append(issue("information_collection", f"survey_questions[{index}]", "题目不是对象，已跳过。", "high"))
            continue
        item = dict(question)
        item.setdefault("question_id", f"survey_q_{index:02d}")
        item.setdefault("question", "")
        item.setdefault("question_type", "single_choice")
        item.setdefault("dimension", default_dimension)
        item.setdefault("options", [])
        item.setdefault("required", True)
        if item["question_type"] in {"judgement", "judge", "yes_no"}:
            item["question_type"] = "boolean"
        if item["question_type"] not in valid_types:
            issues.append(issue("information_collection", f"survey_questions[{index}].question_type", "题型非法，已改为 single_choice。"))
            item["question_type"] = "single_choice"
        if not item.get("options"):
            issues.append(issue("information_collection", f"survey_questions[{index}].options", "封闭题缺少 options，已补默认选项。", "high"))
            if item["question_type"] == "boolean":
                item["options"] = ["是", "否", "不确定"]
            else:
                item["options"] = ["选项 A", "选项 B", "选项 C", "其他"]
        fixed.append(item)
    return fixed, issues


def validate_interview_guide(guide: list[dict], default_dimension: str = "general") -> tuple[list[dict], list[dict]]:
    fixed: list[dict] = []
    issues: list[dict] = []
    for index, question in enumerate(guide, start=1):
        if not isinstance(question, dict):
            issues.append(issue("information_collection", f"interview_guide[{index}]", "访谈问题不是对象，已跳过。", "high"))
            continue
        item = dict(question)
        item.setdefault("question_id", f"interview_q_{index:02d}")
        item.setdefault("question", "")
        item.setdefault("dimension", default_dimension)
        followups = item.get("followups", [])
        item["followups"] = followups if isinstance(followups, list) else [str(followups)]
        item["followups"] = [str(value).strip() for value in item["followups"] if str(value).strip()]
        if not item["question"]:
            issues.append(issue("information_collection", f"interview_guide[{index}].question", "访谈问题为空。", "high"))
        fixed.append(item)
    return fixed, issues


def _valid_evidence_ids(evidence_ids: Any, known_ids: set[str]) -> list[str]:
    if isinstance(evidence_ids, str):
        evidence_ids = [evidence_ids]
    if not isinstance(evidence_ids, list):
        return []
    return [eid for eid in evidence_ids if isinstance(eid, str) and eid in known_ids]


def validate_claims(claims: list[dict], known_ids: set[str]) -> tuple[list[dict], list[dict]]:
    fixed: list[dict] = []
    issues: list[dict] = []
    for index, claim in enumerate(claims, start=1):
        if not isinstance(claim, dict):
            issues.append(issue("analysis_integration", f"claims[{index}]", "Claim 不是对象，已跳过。", "high"))
            continue
        item = dict(claim)
        item.setdefault("claim_id", f"claim_{index:03d}")
        item.setdefault("dimension", "general")
        item.setdefault("claim", "")
        item.setdefault("reasoning", "")
        item.setdefault("competitors_involved", [])
        item.setdefault("confidence", 0.5)
        item.setdefault("limitations", "该结论基于当前可用证据。")
        evidence_ids = _valid_evidence_ids(item.get("evidence_ids", []), known_ids)
        if not evidence_ids:
            issues.append(issue("analysis_integration", f"claims[{index}].evidence_ids", "Claim 缺少有效 evidence_ids，必须打回重做或删除该结论。", "high"))
        item["evidence_ids"] = evidence_ids
        fixed.append(item)
    return fixed, issues


def _clean_ids(value: Any, known_ids: set[str]) -> list[str]:
    return _valid_evidence_ids(value, known_ids)


def validate_knowledge_base(knowledge_base: dict, known_ids: set[str]) -> tuple[dict, list[dict]]:
    issues: list[dict] = []
    fixed = knowledge_base if isinstance(knowledge_base, dict) else {}
    if not fixed.get("adaptive_schema"):
        issues.append(issue("analysis_integration", "knowledge_base.adaptive_schema", "缺少 adaptive_schema，已补空结构。", "medium"))
        fixed["adaptive_schema"] = {
            "schema_name": "dynamic_competitive_research_schema",
            "rationale": "系统补齐的任务级知识结构说明。",
            "fields": [],
            "evidence_ids": list(known_ids)[:3],
        }
    if not isinstance(fixed.get("competitor_profiles"), list):
        issues.append(issue("analysis_integration", "knowledge_base.competitor_profiles", "competitor_profiles 必须是列表，已补空列表。", "medium"))
        fixed["competitor_profiles"] = []
    if not isinstance(fixed.get("dimension_knowledge"), list):
        issues.append(issue("analysis_integration", "knowledge_base.dimension_knowledge", "缺少 dimension_knowledge，已补空列表。", "high"))
        fixed["dimension_knowledge"] = []

    for index, item in enumerate(fixed.get("competitor_profiles", [])):
        if isinstance(item, dict):
            item["evidence_ids"] = _clean_ids(item.get("evidence_ids", []), known_ids)

    for index, item in enumerate(fixed.get("dimension_knowledge", [])):
        if not isinstance(item, dict):
            issues.append(issue("analysis_integration", f"knowledge_base.dimension_knowledge[{index}]", "维度知识不是对象，已跳过。", "medium"))
            continue
        item.setdefault("dimension", "general")
        item.setdefault("label", item["dimension"])
        item.setdefault("summary", "")
        item.setdefault("competitor_insights", [])
        item.setdefault("structured_items", [])
        item.setdefault("limitations", "")
        item["evidence_ids"] = _clean_ids(item.get("evidence_ids", []), known_ids)
        if not item["evidence_ids"]:
            issues.append(issue("analysis_integration", f"knowledge_base.dimension_knowledge[{index}].evidence_ids", "维度知识缺少有效 evidence_ids。", "high"))
    return fixed, issues

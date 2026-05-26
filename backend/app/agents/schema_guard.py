from __future__ import annotations

from typing import Any


def issue(agent: str, location: str, message: str, severity: str = "medium") -> dict[str, Any]:
    return {
        "issue_type": "schema_validation",
        "severity": severity,
        "location": location,
        "message": message,
        "target_agent": agent,
        "required_action": "按预定义 Schema 补齐字段，或由当前 Agent 自动修复后继续。",
    }


def validate_survey_questions(questions: list[dict]) -> tuple[list[dict], list[dict]]:
    fixed: list[dict] = []
    issues: list[dict] = []
    valid_types = {"single_choice", "multiple_choice", "boolean", "rating", "text"}
    for index, question in enumerate(questions, start=1):
        if not isinstance(question, dict):
            issues.append(issue("information_collection", f"survey_questions[{index}]", "题目不是对象，已跳过。", "high"))
            continue
        item = dict(question)
        item.setdefault("question_id", f"survey_q_{index:02d}")
        item.setdefault("question", "")
        item.setdefault("question_type", "text")
        item.setdefault("dimension", "open_feedback")
        item.setdefault("options", [])
        item.setdefault("required", True)
        if item["question_type"] not in valid_types:
            issues.append(issue("information_collection", f"survey_questions[{index}].question_type", "题型非法，已改为 text。"))
            item["question_type"] = "text"
        if item["question_type"] in {"single_choice", "multiple_choice", "boolean", "rating"} and not item.get("options"):
            issues.append(issue("information_collection", f"survey_questions[{index}].options", "选择/判断/评分题缺少 options，已补默认选项。", "high"))
            if item["question_type"] == "boolean":
                item["options"] = ["是", "否"]
            elif item["question_type"] == "rating":
                item["options"] = ["1", "2", "3", "4", "5"]
            else:
                item["options"] = ["选项 A", "选项 B", "其他"]
        fixed.append(item)
    return fixed, issues


def validate_interview_guide(guide: list[dict]) -> tuple[list[dict], list[dict]]:
    fixed: list[dict] = []
    issues: list[dict] = []
    for index, question in enumerate(guide, start=1):
        if not isinstance(question, dict):
            issues.append(issue("information_collection", f"interview_guide[{index}]", "访谈问题不是对象，已跳过。", "high"))
            continue
        item = dict(question)
        item.setdefault("question_id", f"interview_q_{index:02d}")
        item.setdefault("question", "")
        item.setdefault("dimension", "user_voices")
        followups = item.get("followups", [])
        item["followups"] = followups if isinstance(followups, list) else [str(followups)]
        if not item["question"]:
            issues.append(issue("interview", f"interview_guide[{index}].question", "访谈问题为空。", "high"))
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
            issues.append(issue("analysis_integration", f"claims[{index}].evidence_ids", "Claim 缺少有效 evidence_ids，未自动补证据，必须打回重做或删除该结论。", "high"))
        item["evidence_ids"] = evidence_ids
        fixed.append(item)
    return fixed, issues


def validate_knowledge_base(knowledge_base: dict, known_ids: set[str]) -> tuple[dict, list[dict]]:
    issues: list[dict] = []
    fixed = knowledge_base if isinstance(knowledge_base, dict) else {}
    required_keys = [
        "adaptive_schema",
        "competitor_profiles",
        "offering_structures",
        "pricing_models",
        "target_users",
        "user_voices",
    ]
    for key in required_keys:
        if key not in fixed:
            issues.append(issue("analysis_integration", f"knowledge_base.{key}", f"缺少 {key}，已补空结构。", "high"))
            fixed[key] = {} if key == "adaptive_schema" else []
    if not fixed.get("adaptive_schema"):
        fixed["adaptive_schema"] = {
            "schema_name": "competitive_research_schema",
            "rationale": "LLM 输出缺少 adaptive_schema，系统补入默认结构。",
            "fields": [],
            "evidence_ids": list(known_ids)[:3],
        }
    return fixed, issues

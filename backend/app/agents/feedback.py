from __future__ import annotations

import json
from typing import Any


def issue_summary(issues: list[dict[str, Any]], limit: int = 6) -> str:
    if not issues:
        return "无返工问题。"
    lines = []
    for index, issue in enumerate(issues[:limit], start=1):
        lines.append(
            f"{index}. [{issue.get('severity', 'unknown')}] "
            f"{issue.get('location', '')}: {issue.get('message', '')} "
            f"修复动作：{issue.get('required_action', '')}"
        )
    if len(issues) > limit:
        lines.append(f"... 另有 {len(issues) - limit} 个问题。")
    return "\n".join(lines)


def collect_stage_feedback(state: dict[str, Any], stage: str) -> dict[str, Any]:
    qa_result = state.get("stage_qa_result") or {}
    target_stage = qa_result.get("target_stage")
    applies = bool(qa_result) and not qa_result.get("passed", True) and (target_stage in {"", None, stage} or state.get("current_stage") == stage)
    issues = qa_result.get("issues", []) if applies else []
    feedback: dict[str, Any] = {
        "has_feedback": bool(issues),
        "stage": stage,
        "source_stage": qa_result.get("stage", ""),
        "qa_score": qa_result.get("score"),
        "target_stage": target_stage,
        "next_node": qa_result.get("next_node", ""),
        "issues": issues,
        "feedback_summary": issue_summary(issues),
        "comparison": qa_result.get("comparison", {}),
    }

    if stage == "claim_generation":
        verification_feedback = []
        for item in state.get("verification_results", []) or []:
            verdict = item.get("verdict", "")
            score = float(item.get("support_score", 0) or 0)
            if verdict in {"unsupported", "partially_supported"} or score < 0.6:
                verification_feedback.append({
                    "claim_id": item.get("claim_id", ""),
                    "verdict": verdict or ("unsupported" if score < 0.06 else "partially_supported"),
                    "support_score": score,
                    "unsupported_parts": item.get("unsupported_parts", []),
                    "required_action": item.get("required_action", "收窄结论或补充能直接支撑该结论的 Evidence。"),
                    "supporting_quotes": item.get("supporting_quotes", []),
                })
        if verification_feedback:
            feedback["has_feedback"] = True
            feedback["verification_feedback"] = verification_feedback
            feedback["feedback_summary"] = (
                feedback["feedback_summary"]
                + "\nVerifier 反馈：\n"
                + issue_summary([
                    {
                        "severity": "high" if item["verdict"] == "unsupported" else "medium",
                        "location": item["claim_id"],
                        "message": f"verdict={item['verdict']} support_score={item['support_score']}",
                        "required_action": item["required_action"],
                    }
                    for item in verification_feedback
                ])
            ).strip()
    return feedback


def feedback_prompt(feedback: dict[str, Any]) -> str:
    if not feedback.get("has_feedback"):
        return "本轮没有 QA 打回反馈。"
    return json.dumps(feedback, ensure_ascii=False, indent=2)


def feedback_event(agent: str, stage: str, feedback: dict[str, Any], timestamp: str) -> dict[str, Any] | None:
    if not feedback.get("has_feedback"):
        return None
    return {
        "agent": agent,
        "stage": stage,
        "type": "feedback",
        "content": f"{stage} 收到 QA 打回反馈，将按反馈重做：{feedback.get('feedback_summary', '')}",
        "timestamp": timestamp,
        "feedback": feedback,
    }

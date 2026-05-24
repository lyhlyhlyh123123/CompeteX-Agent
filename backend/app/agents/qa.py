from datetime import datetime, timezone

from app.agents.state import AgentState


def _ts() -> str:
    return datetime.now(timezone.utc).isoformat()


async def run(state: AgentState) -> AgentState:
    issues = []
    claims = state.get("claims", [])
    evidences = state.get("evidences", [])
    ev_ids = {ev.get("source_id") for ev in evidences}
    report = state.get("report", "")

    for index, claim in enumerate(claims):
        evidence_ids = claim.get("evidence_ids", [])
        if not evidence_ids:
            issues.append(
                {
                    "issue_type": "unsupported_claim",
                    "severity": "high",
                    "location": f"claims[{index}]",
                    "message": f"结论 {claim.get('claim_id', index)} 缺少 evidence_ids。",
                    "target_agent": "analyst",
                    "required_action": "补充 evidence_ids，或将该表述移动到局限说明中。",
                }
            )
        for evidence_id in evidence_ids:
            if evidence_id not in ev_ids:
                issues.append(
                    {
                        "issue_type": "missing_evidence",
                        "severity": "high",
                        "location": f"claims[{index}].evidence_ids",
                        "message": f"证据 {evidence_id} 在证据库中不存在。",
                        "target_agent": "analyst",
                        "required_action": "修正来源编号，或补充缺失的证据卡片。",
                    }
                )

    cited_ids = [evidence_id for evidence_id in ev_ids if evidence_id and f"[{evidence_id}]" in report]
    if claims and not cited_ids:
        issues.append(
            {
                "issue_type": "missing_citation",
                "severity": "high",
                "location": "report",
                "message": "报告中没有找到 [src_xxx] 形式的来源引用。",
                "target_agent": "writer",
                "required_action": "在报告关键结论旁补充来源引用。",
            }
        )

    kb = state.get("knowledge_base", {})
    if state["analysis_mode"] == "product_manager" and not kb.get("offering_structures"):
        issues.append(
            {
                "issue_type": "schema_incomplete",
                "severity": "medium",
                "location": "knowledge_base.offering_structures",
                "message": "产品经理模式需要包含 offering_structures。",
                "target_agent": "structurer",
                "required_action": "补充带 evidence_ids 的产品/服务结构条目。",
            }
        )
    if state["analysis_mode"] == "founder" and not kb.get("competitor_profiles"):
        issues.append(
            {
                "issue_type": "schema_incomplete",
                "severity": "medium",
                "location": "knowledge_base.competitor_profiles",
                "message": "创业者模式需要包含 competitor_profiles。",
                "target_agent": "structurer",
                "required_action": "补充带 evidence_ids 的竞品画像。",
            }
        )

    high = [issue for issue in issues if issue["severity"] == "high"]
    medium = [issue for issue in issues if issue["severity"] == "medium"]
    score = max(0, 100 - len(high) * 35 - len(medium) * 15)
    passed = not high and score >= 60
    next_node = ""
    if not passed:
        target_agents = [issue["target_agent"] for issue in high] or [issue["target_agent"] for issue in medium]
        next_node = max(set(target_agents), key=target_agents.count)

    qa_result = {"passed": passed, "score": score, "issues": issues, "next_node": next_node}
    events = [
        {
            "agent": "qa",
            "type": "thought",
            "content": "开始检查结论证据、证据是否存在、报告引用和模式专属 Schema。",
            "timestamp": _ts(),
        },
        {
            "agent": "qa",
            "type": "output",
            "content": f"QA {'通过' if passed else '未通过'}，得分 {score}，发现问题 {len(issues)} 个。",
            "timestamp": _ts(),
        },
    ]
    if next_node:
        events.append(
            {
                "agent": "qa",
                "type": "handoff",
                "content": f"发现需要修复的问题，打回 {next_node} 重新处理。",
                "timestamp": _ts(),
            }
        )
    else:
        events.append(
            {
                "agent": "qa",
                "type": "handoff",
                "content": "QA 通过，工作流完成。",
                "timestamp": _ts(),
            }
        )

    next_iterations = state.get("iterations", 0) + (0 if passed else 1)
    return {
        "qa_result": qa_result,
        "events": events,
        "current_agent": "qa",
        "iterations": next_iterations,
    }

from __future__ import annotations

from app.agents.protocol import call_agent_action, finish_action, route_feedback_action
from app.agents.state import AgentState
from app.agents.feedback import issue_summary
from app.agents.workflow import (
    ANALYSIS_STAGES,
    apply_qa_result,
    get_stage,
    now_iso,
    owner_for_stage,
)
from app.tools.context_tools import support_diagnostics


SURVEY_KEYWORDS = {
    "screening": ["是否", "使用过", "角色"],
    "background": ["角色", "背景", "身份"],
    "competitor_awareness": ["竞品", "产品", "使用过", "最常使用"],
    "behavior": ["场景", "频率", "使用"],
    "satisfaction": ["满意", "评价", "打分"],
    "pricing": ["价格", "付费", "套餐", "接受"],
    "switching": ["切换", "更换", "迁移"],
    "open_feedback": ["建议", "开放", "补充", "改进"],
}

INTERVIEW_KEYWORDS = {
    "goal": ["为什么", "目标", "希望"],
    "background": ["现在", "当前", "背景"],
    "competitor_experience": ["产品", "竞品", "使用"],
    "pain_probe": ["痛苦", "问题", "困难", "不满意"],
    "pricing": ["付费", "价格", "预算"],
    "switching": ["切换", "放弃", "选择"],
    "open_advice": ["建议", "还有", "补充"],
}


def _target_agent(target_stage: str) -> str:
    if target_stage in {"survey_generation", "interview_generation"}:
        return "information_collection"
    if target_stage == "report_generation":
        return "writer"
    return "analysis_integration"


def _issue(issue_type: str, severity: str, location: str, message: str, target_stage: str, required_action: str) -> dict:
    return {
        "issue_type": issue_type,
        "severity": severity,
        "location": location,
        "message": message,
        "target_agent": _target_agent(target_stage),
        "target_stage": target_stage,
        "required_action": required_action,
    }


def _score(issues: list[dict], *, high_cost: int = 30, medium_cost: int = 12) -> tuple[bool, int]:
    high = [issue for issue in issues if issue["severity"] == "high"]
    medium = [issue for issue in issues if issue["severity"] == "medium"]
    score = max(0, 100 - len(high) * high_cost - len(medium) * medium_cost)
    return (not high and score >= 70), score


def _survey_qa(state: AgentState) -> tuple[dict, str]:
    if not state.get("need_survey", False):
        return {"passed": True, "score": 100, "issues": [], "next_node": "", "target_stage": "survey_generation"}, "interview_generation"
    questions = state.get("survey_questions", [])
    text = "\n".join(question.get("question", "") for question in questions)
    issues: list[dict] = []
    if len(questions) < 8:
        issues.append(_issue("weak_survey_design", "high", "survey.questions", "问卷题目数量不足，建议至少覆盖 8-12 道核心问题。", "survey_generation", "补充筛选、背景、价格、切换和开放反馈题。"))
    for key, keywords in SURVEY_KEYWORDS.items():
        if not any(keyword in text for keyword in keywords):
            severity = "high" if key in {"pricing", "switching", "screening"} else "medium"
            issues.append(_issue("missing_survey_dimension", severity, f"survey.{key}", f"问卷缺少 {key} 相关问题。", "survey_generation", "补充该维度问题，确保能支撑后续分析。"))
    if any(word in text for word in ["是不是", "难道", "显然", "你是否认为我们的产品更好"]):
        issues.append(_issue("leading_question", "medium", "survey.questions", "问卷中可能存在诱导性表达。", "survey_generation", "改写为中性问题。"))
    passed, score = _score(issues, high_cost=25, medium_cost=10)
    return {"passed": passed, "score": score, "issues": issues, "next_node": "" if passed else "information_collection", "target_stage": "survey_generation"}, "interview_generation" if passed else "survey_generation"


def _interview_qa(state: AgentState) -> tuple[dict, str]:
    if not state.get("need_interview", False):
        return {"passed": True, "score": 100, "issues": [], "next_node": "", "target_stage": "interview_generation"}, "design_complete"
    guide = state.get("interview_guide", [])
    text = "\n".join(question.get("question", "") for question in guide)
    followup_count = sum(len(question.get("followups", [])) for question in guide)
    issues: list[dict] = []
    if len(guide) < 6:
        issues.append(_issue("weak_interview_guide", "high", "interview.guide", "访谈提纲问题数量不足，难以支撑深入追问。", "interview_generation", "补充背景、竞品体验、痛点、付费和开放建议问题。"))
    if followup_count < 3:
        issues.append(_issue("missing_followups", "medium", "interview.followups", "访谈提纲缺少追问，可能难以挖掘真实原因。", "interview_generation", "为关键问题补充 2-3 个追问。"))
    for key, keywords in INTERVIEW_KEYWORDS.items():
        if not any(keyword in text for keyword in keywords):
            severity = "high" if key in {"pain_probe", "pricing"} else "medium"
            issues.append(_issue("missing_interview_dimension", severity, f"interview.{key}", f"访谈提纲缺少 {key} 相关问题。", "interview_generation", "补充该维度问题，确保访谈能支撑后续分析。"))
    passed, score = _score(issues, high_cost=25, medium_cost=10)
    return {"passed": passed, "score": score, "issues": issues, "next_node": "" if passed else "information_collection", "target_stage": "interview_generation"}, "design_complete" if passed else "interview_generation"


def _evidence_qa(state: AgentState) -> tuple[dict, str]:
    evidences = state.get("evidences", [])
    issues: list[dict] = []
    if not evidences:
        issues.append(_issue("missing_evidence", "high", "evidences", "没有可分析的 Evidence。", "evidence_normalization", "请先收集问卷、访谈或上传资料。"))
    seen = set()
    for index, evidence in enumerate(evidences):
        source_id = evidence.get("source_id")
        if not source_id:
            issues.append(_issue("missing_source_id", "high", f"evidences[{index}].source_id", "证据缺少 source_id。", "evidence_normalization", "补齐唯一 source_id。"))
        if source_id in seen:
            issues.append(_issue("duplicated_source_id", "medium", f"evidences[{index}].source_id", "证据 source_id 重复。", "evidence_normalization", "去重或重新编号。"))
        seen.add(source_id)
        if not evidence.get("content_snippet"):
            issues.append(_issue("empty_snippet", "medium", f"evidences[{index}].content_snippet", "证据缺少内容摘要。", "evidence_normalization", "从原始文本生成可读摘要。"))
    passed, score = _score(issues)
    return {"passed": passed, "score": score, "issues": issues, "next_node": "" if passed else "analysis_integration", "target_stage": "evidence_normalization"}, "clue_snapshot" if passed else "evidence_normalization"


def _clue_snapshot_qa(state: AgentState) -> tuple[dict, str]:
    snapshots = state.get("clue_snapshots", [])
    evidence_ids = {ev.get("source_id") for ev in state.get("evidences", []) if ev.get("source_id")}
    issues: list[dict] = []
    if not snapshots:
        issues.append(_issue("missing_clue_snapshots", "high", "clue_snapshots", "没有生成局部线索快照。", "clue_snapshot", "按每份资料抽取带 evidence_quote 的 clue。"))
    for s_index, snapshot in enumerate(snapshots):
        if not snapshot.get("source_id"):
            issues.append(_issue("missing_snapshot_source", "high", f"clue_snapshots[{s_index}].source_id", "线索快照缺少 source_id。", "clue_snapshot", "补充快照来源。"))
        clues = snapshot.get("clues", [])
        if not clues:
            issues.append(_issue("empty_snapshot", "medium", f"clue_snapshots[{s_index}].clues", "该资料没有抽取到 clue。", "clue_snapshot", "重新抽取线索或标记资料无有效内容。"))
        for c_index, clue in enumerate(clues):
            if not clue.get("summary"):
                issues.append(_issue("missing_clue_summary", "medium", f"clue_snapshots[{s_index}].clues[{c_index}].summary", "clue 缺少摘要。", "clue_snapshot", "补充 summary。"))
            if not clue.get("evidence_quote"):
                issues.append(_issue("missing_evidence_quote", "high", f"clue_snapshots[{s_index}].clues[{c_index}].evidence_quote", "clue 缺少原文摘录。", "clue_snapshot", "补充支撑线索的原文短句。"))
            for eid in clue.get("evidence_ids", []):
                if eid not in evidence_ids:
                    issues.append(_issue("invalid_clue_evidence", "high", f"clue_snapshots[{s_index}].clues[{c_index}].evidence_ids", f"clue 引用了不存在的 Evidence：{eid}", "clue_snapshot", "修正 evidence_ids。"))
    passed, score = _score(issues)
    return {"passed": passed, "score": score, "issues": issues, "next_node": "" if passed else "analysis_integration", "target_stage": "clue_snapshot"}, "dimension_reduce" if passed else "clue_snapshot"


def _dimension_summary_qa(state: AgentState) -> tuple[dict, str]:
    summaries = state.get("dimension_summaries", {})
    issues: list[dict] = []
    if not summaries:
        issues.append(_issue("missing_dimension_summaries", "high", "dimension_summaries", "没有生成维度摘要。", "dimension_reduce", "按维度聚合 clue。"))
    for dimension, summary in summaries.items():
        if not summary.get("summary"):
            issues.append(_issue("empty_dimension_summary", "high", f"dimension_summaries.{dimension}.summary", "维度摘要为空。", "dimension_reduce", "补充该维度摘要。"))
        if not summary.get("evidence_ids"):
            issues.append(_issue("dimension_summary_no_sources", "high", f"dimension_summaries.{dimension}.evidence_ids", "维度摘要缺少 evidence_ids。", "dimension_reduce", "保留聚合线索的来源。"))
    passed, score = _score(issues)
    return {"passed": passed, "score": score, "issues": issues, "next_node": "" if passed else "analysis_integration", "target_stage": "dimension_reduce"}, "knowledge_structuring" if passed else "dimension_reduce"


def _knowledge_qa(state: AgentState) -> tuple[dict, str]:
    kb = state.get("knowledge_base", {})
    issues: list[dict] = []
    required = ["adaptive_schema", "competitor_profiles", "offering_structures", "pricing_models", "target_users", "user_voices"]
    for key in required:
        if not kb.get(key):
            severity = "high" if key in {"offering_structures", "competitor_profiles"} else "medium"
            issues.append(_issue("schema_incomplete", severity, f"knowledge_base.{key}", f"结构化知识缺少 {key}。", "knowledge_structuring", f"补充 {key}，并绑定 evidence_ids。"))
    passed, score = _score(issues)
    return {"passed": passed, "score": score, "issues": issues, "next_node": "" if passed else "analysis_integration", "target_stage": "knowledge_structuring"}, "claim_generation" if passed else "knowledge_structuring"


def _claims_qa(state: AgentState) -> tuple[dict, str]:
    claims = state.get("claims", [])
    evidence_by_id = {ev.get("source_id"): ev for ev in state.get("evidences", []) if ev.get("source_id")}
    issues: list[dict] = []
    diagnostics: list[dict] = []
    if not claims:
        issues.append(_issue("missing_claims", "high", "claims", "未生成分析结论。", "claim_generation", "基于 KnowledgeBase 生成 Claim、SWOT 和建议。"))
    for index, claim in enumerate(claims):
        evidence_ids = claim.get("evidence_ids", [])
        if not evidence_ids:
            issues.append(_issue("unsupported_claim", "high", f"claims[{index}].evidence_ids", "结论缺少 evidence_ids。", "claim_generation", "补充证据引用或删除该结论。"))
            continue
        claim_evidences = []
        for evidence_id in evidence_ids:
            if evidence_id not in evidence_by_id:
                issues.append(_issue("missing_evidence", "high", f"claims[{index}].evidence_ids", f"证据 {evidence_id} 不存在。", "claim_generation", "修正来源编号或补充证据。"))
            else:
                claim_evidences.append(evidence_by_id[evidence_id])
        if claim_evidences:
            diagnostic = support_diagnostics(claim, claim_evidences)
            diagnostics.append(diagnostic)
            if not diagnostic["supported"]:
                issues.append(_issue("weak_claim_support", "high", f"claims[{index}].evidence_ids", "Claim 与引用证据的文本/维度相关性不足，存在幻觉风险。", "claim_generation", "重新选择更相关证据，或收窄/删除该结论。"))
    passed, score = _score(issues)
    return {
        "passed": passed,
        "score": score,
        "issues": issues,
        "next_node": "" if passed else "analysis_integration",
        "target_stage": "claim_generation",
        "support_diagnostics": diagnostics,
    }, "claim_verification" if passed else "claim_generation"


def _verification_qa(state: AgentState) -> tuple[dict, str]:
    results = state.get("verification_results", [])
    issues: list[dict] = []
    if not results:
        issues.append(_issue("missing_verification", "high", "verification_results", "缺少 Verifier 核查结果。", "claim_verification", "逐条核查 Claim 是否被 Evidence 支撑。"))
    unsupported = [
        item for item in results
        if item.get("verdict") == "unsupported" or float(item.get("support_score", 0) or 0) < 0.06
    ]
    for item in unsupported:
        issues.append(_issue("claim_not_verified", "high", f"verification_results.{item.get('claim_id')}", "Verifier 判定 Claim 缺少充分原文支撑。", "claim_generation", item.get("required_action", "收窄结论或补充 Evidence。")))
    if results:
        supported_count = len([
            item for item in results
            if item.get("verdict") == "supported" and float(item.get("support_score", 0) or 0) >= 0.6
        ])
        partial_count = len([
            item for item in results
            if item.get("verdict") == "partially_supported" or 0.06 <= float(item.get("support_score", 0) or 0) < 0.6
        ])
        score = round(((supported_count + partial_count * 0.5) / len(results)) * 100)
        passed = not issues and score >= 70
    else:
        passed, score = _score(issues)
    return {
        "passed": passed,
        "score": score,
        "issues": issues,
        "next_node": "" if passed else "analysis_integration",
        "target_stage": "claim_generation" if unsupported else "claim_verification",
    }, "report_generation" if passed else ("claim_generation" if unsupported else "claim_verification")


def _report_qa(state: AgentState) -> tuple[dict, str]:
    issues: list[dict] = []
    claims = state.get("claims", [])
    evidences = state.get("evidences", [])
    report = state.get("report", "")
    ev_ids = {ev.get("source_id") for ev in evidences}
    if not report:
        issues.append(_issue("missing_report", "high", "report", "报告为空。", "report_generation", "重新生成报告。"))
    cited_ids = [evidence_id for evidence_id in ev_ids if evidence_id and f"[{evidence_id}]" in report]
    if claims and not cited_ids:
        issues.append(_issue("missing_citation", "high", "report", "报告中没有找到来源引用。", "report_generation", "在关键结论旁补充 [evidence_id] 引用。"))
    for index, claim in enumerate(claims):
        if not claim.get("evidence_ids"):
            issues.append(_issue("unsupported_claim", "high", f"claims[{index}]", "报告依赖的 Claim 缺少证据。", "claim_generation", "重做 claim_generation 并补充 evidence_ids。"))
        for evidence_id in claim.get("evidence_ids", []):
            if evidence_id and f"[{evidence_id}]" not in report:
                issues.append(_issue("claim_citation_missing", "high", f"report.claims[{index}]", f"报告未保留 Claim 引用 [{evidence_id}]。", "report_generation", "在对应结论后补充完整 evidence_id 引用。"))
    passed, score = _score(issues, high_cost=35, medium_cost=15)
    next_stage = "final_report" if passed else issues[0].get("target_stage", "report_generation")
    next_node = "" if passed else issues[0].get("target_agent", "writer")
    return {"passed": passed, "score": score, "issues": issues, "next_node": next_node, "target_stage": "report_generation"}, next_stage


def _comparison(history: list[dict], score: int, issues: list[dict], next_node: str) -> dict:
    version = len(history) + 1
    previous = history[-1] if history else {}
    previous_score = previous.get("score")
    resolved_issue_count = max(0, len(previous.get("issues", [])) - len(issues)) if previous else 0
    return {
        "version": version,
        "previous_score": previous_score,
        "current_score": score,
        "score_delta": (score - previous_score) if isinstance(previous_score, (int, float)) else None,
        "previous_issue_count": len(previous.get("issues", [])) if previous else 0,
        "current_issue_count": len(issues),
        "resolved_issue_count": resolved_issue_count,
        "rework_from": previous.get("next_node", "") if previous else "",
        "improvement_summary": (
            f"QA v{version} 较上一版提升 {score - previous_score} 分，减少 {resolved_issue_count} 个问题。"
            if isinstance(previous_score, (int, float))
            else "首次阶段 QA，作为后续返工对比基线。"
        ),
    }


def _qa_for_stage(stage: str, state: AgentState) -> tuple[dict, str]:
    if stage == "survey_generation":
        return _survey_qa(state)
    if stage == "interview_generation":
        return _interview_qa(state)
    if stage == "evidence_normalization":
        return _evidence_qa(state)
    if stage == "clue_snapshot":
        return _clue_snapshot_qa(state)
    if stage == "dimension_reduce":
        return _dimension_summary_qa(state)
    if stage == "knowledge_structuring":
        return _knowledge_qa(state)
    if stage == "claim_generation":
        return _claims_qa(state)
    if stage == "claim_verification":
        return _verification_qa(state)
    return _report_qa(state)


def _next_node_from_workflow(state: AgentState, result: dict, next_stage: str) -> str:
    if next_stage in {"design_complete", "final_report"}:
        return ""
    plan = state.get("workflow_plan", {})
    owner = owner_for_stage(plan, next_stage)
    return owner or result.get("next_node") or _target_agent(next_stage)


async def run(state: AgentState) -> AgentState:
    stage = state.get("current_stage") or "report_generation"
    result, next_stage = _qa_for_stage(stage, state)

    plan_stage = get_stage(state.get("workflow_plan", {}), stage)
    retry_count = int((state.get("workflow_runtime") or {}).get("retry_counts", {}).get(stage, 0))
    max_retries = int(plan_stage.get("max_retries", state.get("max_iterations", 3) or 3))
    if not result["passed"] and retry_count + 1 >= max_retries:
        # 演示和上线都不能无限循环；超过重试次数后带问题推进或结束，并保留 QA issues。
        if stage == "survey_generation":
            next_stage = "interview_generation"
            result["next_node"] = ""
            result["forced_forward"] = True
        elif stage == "interview_generation":
            next_stage = "design_complete"
            result["next_node"] = ""
            result["forced_forward"] = True
        elif stage in ANALYSIS_STAGES:
            result["forced_stop"] = True

    issues = result["issues"]
    history_for_stage = [
        item for item in state.get("stage_qa_history", [])
        if item.get("stage") == stage
    ]
    next_node = _next_node_from_workflow(state, result, next_stage)
    result["next_node"] = next_node
    comparison = _comparison(history_for_stage, result["score"], issues, next_node)
    result["comparison"] = comparison
    runtime = apply_qa_result(state, stage=stage, result=result, next_stage=next_stage)

    if result["passed"]:
        if next_stage == "final_report":
            qa_action = finish_action("qa", {"task_id": state["task_id"], "stage": stage, "score": result["score"]}, "最终报告 QA 通过。")
            handoff_text = f"{stage} QA 通过，流程进入 final_report。"
        else:
            qa_action = call_agent_action("qa", next_node, {"task_id": state["task_id"], "stage": next_stage}, f"{stage} QA 通过，进入 {next_stage}。")
            handoff_text = f"{stage} QA 通过，进入 {next_stage}。"
    else:
        qa_action = route_feedback_action(
            "qa",
            next_node,
            {
                "task_id": state["task_id"],
                "target_stage": result.get("target_stage", stage),
                "score": result["score"],
                "issues": issues,
                "feedback_summary": issue_summary(issues),
                "previous_stage": stage,
                "retry_count": retry_count + 1,
                "max_retries": max_retries,
            },
            f"{stage} QA 未通过，需要返工。",
        )
        handoff_text = f"{stage} QA 打回 {next_node}:{result.get('target_stage', stage)}。反馈：{issue_summary(issues, limit=3)}"

    events = [
        {
            "agent": "qa",
            "stage": stage,
            "type": "output",
            "content": f"{stage} QA {'通过' if result['passed'] else '未通过'}，得分 {result['score']}，问题 {len(issues)} 个。",
            "timestamp": now_iso(),
            "comparison": comparison,
        },
        {
            "agent": "qa",
            "stage": stage,
            "type": "handoff",
            "content": handoff_text,
            "timestamp": now_iso(),
            "action": qa_action,
            "issues": issues,
        },
    ]

    updates: dict = {
        "stage_qa_result": result,
        "stage_qa_history": state.get("stage_qa_history", []) + [{**result, "stage": stage}],
        "events": events,
        "current_agent": "qa",
        "current_stage": next_stage,
        "workflow_runtime": runtime,
    }
    if stage == "survey_generation":
        updates["survey_iterations"] = state.get("survey_iterations", 0) + (0 if result["passed"] else 1)
    elif stage == "interview_generation":
        updates["interview_iterations"] = state.get("interview_iterations", 0) + (0 if result["passed"] else 1)
    elif stage == "report_generation":
        updates["qa_result"] = result
        updates["qa_history"] = state.get("qa_history", []) + [result]
        updates["iterations"] = state.get("iterations", 0) + (0 if result["passed"] else 1)
    elif stage in ANALYSIS_STAGES:
        updates["iterations"] = state.get("iterations", 0) + (0 if result["passed"] else 1)
    return updates

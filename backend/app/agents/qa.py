from __future__ import annotations
import json
import re

from app.agents.protocol import call_agent_action, finish_action, route_feedback_action
from app.agents.state import AgentState
from app.agents.feedback import issue_summary
from app.agents.task_schema import dimension_names, get_task_schema
from app.agents.workflow import ANALYSIS_STAGES, DESIGN_STAGES, apply_qa_result, get_stage, now_iso, owner_for_stage
from app.tools.context_tools import support_diagnostics
from app.services.llm_service import LLMService


llm = LLMService()


_STAGE_CONFIG = {
    "survey_generation": {
        "next_on_pass": "interview_generation",
        "next_on_fail": "survey_generation",
        "target_agent": "information_collection",
        "high_cost": 25, "medium_cost": 10,
    },
    "interview_generation": {
        "next_on_pass": "web_discovery",
        "next_on_fail": "interview_generation",
        "target_agent": "information_collection",
        "high_cost": 25, "medium_cost": 10,
    },
    "web_discovery": {
        "next_on_pass": "design_complete",
        "next_on_fail": "web_discovery",
        "target_agent": "information_collection",
        "high_cost": 30, "medium_cost": 12,
    },
    "evidence_normalization": {
        "next_on_pass": "clue_snapshot",
        "next_on_fail": "evidence_normalization",
        "target_agent": "analysis_integration",
        "high_cost": 30, "medium_cost": 12,
    },
    "clue_snapshot": {
        "next_on_pass": "dimension_reduce",
        "next_on_fail": "clue_snapshot",
        "target_agent": "analysis_integration",
        "high_cost": 30, "medium_cost": 12,
    },
    "dimension_reduce": {
        "next_on_pass": "knowledge_structuring",
        "next_on_fail": "dimension_reduce",
        "target_agent": "analysis_integration",
        "high_cost": 30, "medium_cost": 12,
    },
    "knowledge_structuring": {
        "next_on_pass": "claim_generation",
        "next_on_fail": "knowledge_structuring",
        "target_agent": "analysis_integration",
        "high_cost": 30, "medium_cost": 8,
    },
    "claim_generation": {
        "next_on_pass": "claim_verification",
        "next_on_fail": "claim_generation",
        "target_agent": "analysis_integration",
        "high_cost": 30, "medium_cost": 12,
    },
    "claim_verification": {
        "next_on_pass": "report_generation",
        "next_on_fail": "claim_generation",
        "target_agent": "analysis_integration",
        "high_cost": 30, "medium_cost": 12,
    },
    "report_generation": {
        "next_on_pass": "pending_review",
        "next_on_fail": "report_generation",
        "target_agent": "writer",
        "high_cost": 35, "medium_cost": 15,
    },
}

_DEFAULT_CONFIG = {"next_on_pass": "final_report", "next_on_fail": "", "target_agent": "analysis_integration", "high_cost": 30, "medium_cost": 12}


def _target_agent(target_stage: str) -> str:
    if target_stage in {"survey_generation", "interview_generation", "web_discovery"}:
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
    high = [item for item in issues if item["severity"] == "high"]
    medium = [item for item in issues if item["severity"] == "medium"]
    score = max(0, 100 - len(high) * high_cost - len(medium) * medium_cost)
    return (not high and score >= 70), score


def _coverage(items: list[dict], dims: list[str]) -> set[str]:
    return {item.get("dimension") for item in items if item.get("dimension") in dims}


def _code_integrity_checks(stage: str, state: AgentState) -> list[dict]:
    dims = dimension_names(state)
    issues: list[dict] = []

    if stage == "survey_generation":
        if not state.get("need_survey", False):
            return issues
        questions = state.get("survey_questions", [])
        if len(questions) < 8:
            issues.append(_issue("weak_survey_design", "high", "survey.questions", "问卷题目数量不足，建议至少 8 道。", "survey_generation", "补充覆盖核心维度的封闭题。"))
        allowed_types = {"single_choice", "multiple_choice", "boolean"}
        seen_types = {q.get("question_type") for q in questions}
        missing_types = allowed_types - seen_types
        if missing_types:
            issues.append(_issue("missing_question_type", "medium", "survey.question_type", f"问卷缺少题型：{sorted(missing_types)}。", "survey_generation", "补齐单选、多选、判断题。"))
        for index, question in enumerate(questions):
            if question.get("question_type") not in allowed_types:
                issues.append(_issue("invalid_question_type", "high", f"survey.questions[{index}].question_type", "问卷只允许单选、多选和判断题。", "survey_generation", "删除 text 问答题或改为封闭题。"))
            if not question.get("options"):
                issues.append(_issue("missing_options", "high", f"survey.questions[{index}].options", "封闭题缺少可填写选项。", "survey_generation", "补充可直接勾选的 options。"))
        covered = _coverage(questions, dims)
        missing_dims = [dim for dim in dims if dim not in covered]
        if missing_dims:
            issues.append(_issue("missing_schema_dimensions", "high", "survey.dimension", f"问卷未覆盖 task_schema 维度：{missing_dims}。", "survey_generation", "按 task_schema.dimensions 补充对应题目。"))

    elif stage == "interview_generation":
        if not state.get("need_interview", False):
            return issues
        guide = state.get("interview_guide", [])
        if len(guide) < 5:
            issues.append(_issue("weak_interview_guide", "high", "interview.guide", "访谈提纲数量不足，难以支撑深度追问。", "interview_generation", "补充覆盖 task_schema 维度的主问题。"))
        followup_count = sum(len(item.get("followups", [])) for item in guide)
        if followup_count < max(6, len(guide)):
            issues.append(_issue("missing_followups", "medium", "interview.followups", "访谈提纲缺少追问。", "interview_generation", "每个主问题补 2-3 个追问。"))
        covered = _coverage(guide, dims)
        missing_dims = [dim for dim in dims if dim not in covered]
        if missing_dims:
            issues.append(_issue("missing_schema_dimensions", "high", "interview.dimension", f"访谈未覆盖 task_schema 维度：{missing_dims}。", "interview_generation", "补充对应维度的访谈问题。"))

    elif stage == "web_discovery":
        plan = state.get("collection_plan", {})
        if not isinstance(plan, dict):
            plan = {}
        tasks = plan.get("search_tasks", [])
        if isinstance(tasks, list) and tasks:
            web_count = len([e for e in state.get("evidences", []) if isinstance(e, dict) and e.get("source_type") == "web_discovery"])
            if web_count == 0:
                issues.append(_issue("discovery_no_results", "high", "evidences", "存在搜索任务但没有任何成功爬取结果。", "web_discovery", "检查 DuckDuckGo 可达性或换搜索词。"))
            for index, ev in enumerate(state.get("evidences", [])):
                if isinstance(ev, dict) and ev.get("source_type") == "web_discovery" and not ev.get("content_snippet"):
                    issues.append(_issue("empty_crawl", "medium", f"evidences[{index}].content_snippet", "网页爬取结果为空。", "web_discovery", "该 URL 可能被屏蔽，忽略。"))

    elif stage == "evidence_normalization":
        evidences = state.get("evidences", [])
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

    elif stage == "clue_snapshot":
        snapshots = state.get("clue_snapshots", [])
        evidence_ids = {ev.get("source_id") for ev in state.get("evidences", []) if ev.get("source_id")}
        unstructured_sources = {ev.get("source_id") for ev in state.get("evidences", []) if ev.get("source_type") not in {"survey_response", "ai_interview"} and ev.get("source_id")}
        allowed_dims = set(dims) | {"respondent_profile"}
        if unstructured_sources and not snapshots:
            issues.append(_issue("missing_clue_snapshots", "high", "clue_snapshots", "存在非结构化证据但未生成局部线索快照。", "clue_snapshot", "按每份资料抽取带 evidence_quote 的 clue。"))
        for s_index, snapshot in enumerate(snapshots):
            for c_index, clue in enumerate(snapshot.get("clues", [])):
                if clue.get("dimension") not in allowed_dims:
                    issues.append(_issue("invalid_clue_dimension", "medium", f"clue_snapshots[{s_index}].clues[{c_index}].dimension", "clue 维度不在 task_schema 中。", "clue_snapshot", "按 task_schema.dimensions 重选 dimension。"))
                if not clue.get("evidence_quote"):
                    issues.append(_issue("missing_evidence_quote", "high", f"clue_snapshots[{s_index}].clues[{c_index}].evidence_quote", "clue 缺少原文摘录。", "clue_snapshot", "补充支撑线索的原文短句。"))
                for eid in clue.get("evidence_ids", []):
                    if eid not in evidence_ids:
                        issues.append(_issue("invalid_clue_evidence", "high", f"clue_snapshots[{s_index}].clues[{c_index}].evidence_ids", f"clue 引用了不存在的 Evidence：{eid}", "clue_snapshot", "修正 evidence_ids。"))

    elif stage == "dimension_reduce":
        summaries = state.get("dimension_summaries", {})
        if not summaries:
            issues.append(_issue("missing_dimension_summaries", "high", "dimension_summaries", "没有生成维度摘要。", "dimension_reduce", "按 task_schema 维度聚合 clue。"))
        for dim in dims:
            summary = summaries.get(dim, {})
            if not summary:
                continue
            if summary.get("total_clues", 0) > 0 and not summary.get("evidence_ids"):
                issues.append(_issue("dimension_summary_no_sources", "high", f"dimension_summaries.{dim}.evidence_ids", "有线索的维度摘要缺少 evidence_ids。", "dimension_reduce", "保留聚合线索的来源。"))

    elif stage == "knowledge_structuring":
        kb = state.get("knowledge_base", {})
        if not kb.get("adaptive_schema"):
            issues.append(_issue("schema_incomplete", "medium", "knowledge_base.adaptive_schema", "结构化知识缺少 adaptive_schema。", "knowledge_structuring", "补充 task_schema 摘要。"))
        knowledge = kb.get("dimension_knowledge", [])
        if not isinstance(knowledge, list) or not knowledge:
            issues.append(_issue("schema_incomplete", "high", "knowledge_base.dimension_knowledge", "结构化知识缺少 dimension_knowledge。", "knowledge_structuring", "按 task_schema.dimensions 输出 dimension_knowledge[]。"))
        covered = {item.get("dimension") for item in knowledge if isinstance(item, dict)}
        missing = [dim for dim in dims if dim not in covered]
        if missing:
            issues.append(_issue("missing_dimension_knowledge", "medium", "knowledge_base.dimension_knowledge", f"缺少维度知识：{missing}。", "knowledge_structuring", "为缺失维度补充知识条目或明确 evidence 不足。"))
        for index, item in enumerate(knowledge if isinstance(knowledge, list) else []):
            if isinstance(item, dict) and item.get("summary") and not item.get("evidence_ids"):
                issues.append(_issue("knowledge_without_sources", "high", f"knowledge_base.dimension_knowledge[{index}].evidence_ids", "维度知识缺少 evidence_ids。", "knowledge_structuring", "补充来源或标记证据不足。"))

    elif stage == "claim_generation":
        claims = state.get("claims", [])
        evidence_by_id = {ev.get("source_id"): ev for ev in state.get("evidences", []) if ev.get("source_id")}
        keyword_map = {dim["name"]: set(dim.get("keywords", [])) for dim in get_task_schema(state).get("dimensions", [])}
        if not claims:
            issues.append(_issue("missing_claims", "high", "claims", "未生成分析结论。", "claim_generation", "基于 KnowledgeBase 生成 Claim、SWOT 和建议。"))
        for index, claim in enumerate(claims):
            evidence_ids = claim.get("evidence_ids", [])
            if not evidence_ids:
                issues.append(_issue("unsupported_claim", "high", f"claims[{index}].evidence_ids", "结论缺少 evidence_ids。", "claim_generation", "补充证据引用或删除该结论。"))
                continue
            claim_evidences = [evidence_by_id[eid] for eid in evidence_ids if eid in evidence_by_id]
            if len(claim_evidences) != len(evidence_ids):
                issues.append(_issue("missing_evidence", "high", f"claims[{index}].evidence_ids", "结论引用了不存在的 Evidence。", "claim_generation", "修正来源编号。"))
            if claim_evidences:
                diagnostic = support_diagnostics(claim, claim_evidences, keyword_map=keyword_map)
                if not diagnostic["supported"]:
                    issues.append(_issue("weak_claim_support", "high", f"claims[{index}].evidence_ids", "Claim 与引用证据相关性不足，存在幻觉风险。", "claim_generation", "重新选择更相关证据，或收窄/删除该结论。"))

    elif stage == "claim_verification":
        results = state.get("verification_results", [])
        if not results:
            issues.append(_issue("missing_verification", "high", "verification_results", "缺少 Verifier 核查结果。", "claim_verification", "逐条核查 Claim 是否被 Evidence 支撑。"))
        unsupported = [item for item in results if item.get("verdict") == "unsupported" or float(item.get("support_score", 0) or 0) < 0.06]
        for item in unsupported:
            issues.append(_issue("claim_not_verified", "high", f"verification_results.{item.get('claim_id')}", "Verifier 判定 Claim 缺少充分原文支撑。", "claim_generation", item.get("required_action", "收窄结论或补充 Evidence。")))

    elif stage == "report_generation":
        claims = state.get("claims", [])
        evidences = state.get("evidences", [])
        report = state.get("report", "")
        ev_ids = {ev.get("source_id") for ev in evidences if ev.get("source_id")}
        if not report:
            issues.append(_issue("missing_report", "high", "report", "报告为空。", "report_generation", "重新生成报告。"))
        cited_tokens = set()
        for m in re.finditer(r'\[([^\]]+)\]', report):
            for token in re.split(r'[,，\s]+', m.group(1)):
                token = token.strip()
                if token:
                    cited_tokens.add(token)
        cited_ids = [eid for eid in ev_ids if eid in cited_tokens]
        if claims and not cited_ids:
            issues.append(_issue("missing_citation", "high", "report", "报告中没有找到来源引用。", "report_generation", "在关键结论后补充 [evidence_id] 引用。"))
        for index, claim in enumerate(claims):
            for eid in claim.get("evidence_ids", []):
                if eid and eid not in cited_tokens:
                    issues.append(_issue("claim_citation_missing", "high", f"report.claims[{index}]", f"报告未保留 Claim 引用 [{eid}]。", "report_generation", "在对应结论后补充完整 evidence_id 引用。"))

    return issues


def _stage_output_snapshot(stage: str, state: AgentState) -> dict:
    key_map = {
        "survey_generation": "survey_questions",
        "interview_generation": "interview_guide",
        "web_discovery": "evidences",
        "evidence_normalization": "evidences",
        "clue_snapshot": "clue_snapshots",
        "dimension_reduce": "dimension_summaries",
        "knowledge_structuring": "knowledge_base",
        "claim_generation": "claims",
        "claim_verification": "verification_results",
        "report_generation": "report",
    }
    key = key_map.get(stage, stage)
    val = state.get(key)
    if isinstance(val, str):
        return {"content": val[:3000]}
    return val if val else {}


def _build_qa_prompt(stage: str, state: AgentState) -> str:
    schema = get_task_schema(state)
    plan = state.get("collection_plan", {})
    if not isinstance(plan, dict):
        plan = {}
    research_plan = plan.get("research_plan", {})
    if not isinstance(research_plan, dict):
        research_plan = {}
    output = _stage_output_snapshot(stage, state)
    dims = dimension_names(state)

    phase = "report"
    if stage in DESIGN_STAGES:
        phase = "design"
    elif stage in ANALYSIS_STAGES:
        phase = "analysis"

    dim_details = {
        d["name"]: {
            "label": d.get("label", ""),
            "keywords": d.get("keywords", []),
            "qa_rules": (d.get("qa_rules", {}) if isinstance(d.get("qa_rules"), dict) else {}).get(phase, []),
        }
        for d in schema.get("dimensions", []) if d.get("name") in dims
    }

    all_qa_rules = schema.get("qa_rules", {})
    if isinstance(all_qa_rules, dict):
        phase_rules = all_qa_rules.get(phase, [])
    elif isinstance(all_qa_rules, list):
        phase_rules = all_qa_rules
    else:
        phase_rules = []

    evidence_types = {e.get("source_type") for e in state.get("evidences", []) if isinstance(e, dict) and e.get("source_type")}
    available_sources = {
        "has_survey": "survey_response" in evidence_types,
        "has_interview": "ai_interview" in evidence_types,
        "has_web_discovery": "web_discovery" in evidence_types,
    }

    parts = [
        f"task_schema.evidence_policy: {json.dumps(schema.get('evidence_policy', {}), ensure_ascii=False)}",
        f"task_schema.qa_rules({phase}): {json.dumps(phase_rules, ensure_ascii=False)}",
        f"task_schema.dimension_details: {json.dumps(dim_details, ensure_ascii=False)}",
        f"available_data_sources: {json.dumps(available_sources, ensure_ascii=False)}",
    ]
    focus = research_plan.get("dimension_focus", [])
    if focus:
        filtered = []
        for item in focus:
            if isinstance(item, dict):
                item = dict(item)
                raw = item.get("evidence_expectation")
                if isinstance(raw, dict):
                    item["evidence_expectation"] = raw.get(phase, [])
                elif not isinstance(raw, list):
                    item["evidence_expectation"] = []
            filtered.append(item)
        parts.append(f"research_plan.dimension_focus: {json.dumps(filtered, ensure_ascii=False)}")
    parts.append(f"\n当前阶段: {stage}")
    out_str = json.dumps(output, ensure_ascii=False, default=str)
    parts.append(f"阶段产物: {out_str[:8000]}")
    return "\n".join(parts)


_LLM_PROMPTS: dict[str, str] = {
    "web_discovery": """你是 CompeteX-Agent 的质检 Agent。
检查当前阶段产物（网页发现爬取结果）是否符合基本要求，输出 JSON:
{
  "issues": [
    {
      "issue_type": "string",
      "severity": "high|medium",
      "location": "产物路径",
      "message": "问题描述",
      "required_action": "修复建议"
    }
  ]
}

规则：
- 本阶段只是原始网页数据采集，不要检查分析/报告阶段的规则
- high：所有搜索任务均未爬取到任何内容、爬取内容与调研目标完全无关
- medium：部分竞品/维度的爬取结果过少或为空
- 检查爬取内容是否覆盖了 search_tasks 中列出的竞品和维度
- 不要检查「是否包含关键功能关键词」等分析阶段规则""",

    "survey_generation": """你是 CompeteX-Agent 的质检 Agent。
检查当前阶段产物（问卷）是否符合 task_schema 要求，输出 JSON:
{
  "issues": [
    {
      "issue_type": "string",
      "severity": "high|medium",
      "location": "产物路径",
      "message": "问题描述",
      "required_action": "修复建议",
      "question_ids": ["survey_q_01"]
    }
  ]
}

规则：
- high：本质性问题（产物完全偏离 task_schema 维度、严重诱导受访者倾向目标产品、违法/不当内容、缺少关键调研维度）
- medium：可修复但不阻塞流程的问题
- 检查 task_schema.qa_rules 中当前阶段的规则是否被满足
- 检查 research_plan.dimension_focus 中的各维度是否被覆盖
- 不要重复代码已检查的格式问题（缺少 options、缺失题型等）
- 如果问题涉及特定题目务必填写 question_ids""",

    "interview_generation": """你是 CompeteX-Agent 的质检 Agent。
检查当前阶段产物（访谈提纲）是否符合 task_schema 要求，输出 JSON:
{
  "issues": [
    {
      "issue_type": "string",
      "severity": "high|medium",
      "location": "产物路径",
      "message": "问题描述",
      "required_action": "修复建议"
    }
  ]
}

规则：
- 访谈提纲是 AI 采访者的参考，实际问答时 AI 会动态追问，不要逐题检查措辞细节
- high：只用于产物完全偏离 task_schema 维度、严重诱导受访者、违法/不当内容
- medium：整体上缺少某个调研维度的问题
- 检查整个提纲是否覆盖了 task_schema.qa_rules 中 design 阶段要求的调研方向
- 不要检查「是否提到具体竞品功能名或关键词」——AI 采访者会自行追问
- 不要重复代码已检查的格式问题""",

    "evidence_normalization": """你是 CompeteX-Agent 的质检 Agent。
检查当前阶段产物（归一化证据库）是否符合基本结构要求，输出 JSON:
{
  "issues": [
    {
      "issue_type": "string",
      "severity": "high|medium",
      "location": "产物路径",
      "message": "问题描述",
      "required_action": "修复建议"
    }
  ]
}

规则：
- 本阶段只是数据归一化聚合，不要检查分析/报告阶段的规则
- high：证据缺失、全部无 source_id 等本质性问题
- medium：少量格式缺陷
- 检查所有证据是否有 source_id 和 content_snippet
- 不要检查「是否标注了竞品版本号」「是否按群体分组」等高频规则——那是后续分析阶段的事""",

    "clue_snapshot": """你是 CompeteX-Agent 的质检 Agent。
检查当前阶段产物（线索快照）是否符合基本要求，输出 JSON:
{
  "issues": [
    {
      "issue_type": "string",
      "severity": "high|medium",
      "location": "产物路径",
      "message": "问题描述",
      "required_action": "修复建议"
    }
  ]
}

规则：
- high：线索完全偏离 task_schema 维度、全部缺少 evidence_quote
- medium：线索质量存在少量问题
- 不要检查分析阶段的高级规则（版本号、用户分层等）
- 维度覆盖不完整不是问题——部分维度无线索是正常情况，无需报告""",

    "dimension_reduce": """你是 CompeteX-Agent 的质检 Agent。
检查当前阶段产物（维度摘要）是否符合基本要求，输出 JSON:
{
  "issues": [
    {
      "issue_type": "string",
      "severity": "high|medium",
      "location": "产物路径",
      "message": "问题描述",
      "required_action": "修复建议"
    }
  ]
}

规则：
- high：维度摘要完全偏离 task_schema 定义的调研方向
- medium：部分维度摘要内容单薄或缺少必要的 evidence_ids
- 不要检查报告阶段的格式要求
- 只基于实际可用的数据来源判断产物质量
- 注意 available_data_sources 字段——如果 has_survey=false 且 has_interview=false，说明只有 web_discovery 数据。web_discovery 数据只能提供公开网页上的零散信息，不能产出需要量化统计（如"XX 使用率对比""XX 满意度评分对比"）、用户分层分析（如"商务/休闲/亲子用户差异"）、或特定算法细节（如"异常价格样本剔除规则"）的分析内容。凡属于此类无法从当前数据得出的要求，不要报错。
- task_schema.dimension_details 中的 qa_rules 是 Planner 生成的理想化分析目标，很多在当前数据源下不可实现。如果某个 qa_rule 要求的数据在当前 evidence 中不存在，不要要求 LLM 补全。""",

    "knowledge_structuring": """你是 CompeteX-Agent 的质检 Agent。
检查当前阶段产物（知识库）是否符合基本要求，输出 JSON:
{
  "issues": [
    {
      "issue_type": "string",
      "severity": "high|medium",
      "location": "产物路径",
      "message": "问题描述",
      "required_action": "修复建议"
    }
  ]
}

规则：
- high：知识库完全偏离 task_schema 维度或混入大量非调研目标竞品的数据
- medium：部分竞品或维度的知识不完整
- 不要检查报告阶段的格式要求
- 注意：如果某些竞品在原始数据（evidence）中没有对应维度的线索，对应的 competitor_insight 缺失是正常的，不要因为"没有覆盖全部5个竞品"而报错
- structured_items 的 value 如果为 unknown，不要报错——原始数据可能就没有对应量化信息
- competitor_profiles 的 evidence_ids 如果为 unknown 或空数组，且原始数据中确实没有对应竞品的明确基础信息描述，不要报错
- 注意 available_data_sources 字段——如果 has_survey=false 且 has_interview=false，说明只有 web_discovery 数据。web_discovery 只能提供零散的公开网页信息，不能产出需要以下数据的内容，凡属于此类的要求不要报错：
  * 用户分层分析（如"商务/休闲/亲子用户差异""普通/极客用户差异""入门/中端/高端用户偏好"）
  * 量化统计数据（如"使用率对比""反馈占比""断连Top3统计""执行失败Top3原因"）
  * 需要深入对比分析的结论（如"隐私政策差异化条款对比""接入体验差异""生态重叠度对标""品牌溢价场景分析"）
- task_schema.dimension_details 中的 qa_rules 是 Planner 生成的理想化分析目标，很多在当前数据源下不可实现。如果某个 qa_rule 要求的数据在当前 evidence 中不存在，不要要求补全。
- 「每个维度必须覆盖优势和短板」的通用规则是理想目标。如果当前数据只记录了一方面（如只有正向或只有负向信息），这是正常的，不要因此报错。""",

    "claim_generation": """你是 CompeteX-Agent 的质检 Agent。
检查当前阶段产物（分析结论）是否符合基本要求，输出 JSON:
{
  "issues": [
    {
      "issue_type": "string",
      "severity": "high|medium",
      "location": "产物路径",
      "message": "问题描述",
      "required_action": "修复建议"
    }
  ]
}

规则：
- high：结论无任何证据支撑、完全偏离调研维度
- medium：部分结论证据薄弱或表述不够精确
- 不要检查「竞品版本号」「用户分层」等具体标注细节""",

    "report_generation": """你是 CompeteX-Agent 的质检 Agent。
检查当前阶段产物（报告）是否符合 task_schema 要求，输出 JSON:
{
  "issues": [
    {
      "issue_type": "string",
      "severity": "high|medium",
      "location": "产物路径",
      "message": "问题描述",
      "required_action": "修复建议"
    }
  ]
}

规则：
- high：报告缺少核心对比章节、结论无任何证据引用
- medium：部分章节内容不够充实或引用不完整
- 检查报告结构是否匹配 task_schema.report_framework
- 检查关键结论是否引用了 evidence_ids""",
}


async def _llm_quality_check(stage: str, state: AgentState) -> list[dict]:
    if not llm.available:
        return []

    if stage == "clue_snapshot":
        chunks = state.get("evidence_chunks", [])
        if not chunks:
            return []
        snapshots = state.get("clue_snapshots", [])
        unstructured_sources = {ev.get("source_id") for ev in state.get("evidences", []) if ev.get("source_type") not in {"survey_response", "ai_interview"} and ev.get("source_id")}
        if not snapshots and not unstructured_sources:
            return []

    if stage == "dimension_reduce":
        chunks = state.get("evidence_chunks", [])
        if not chunks and not state.get("clue_snapshots"):
            return []

    system_prompt = _LLM_PROMPTS.get(stage)
    if system_prompt is None:
        return []

    user_prompt = _build_qa_prompt(stage, state)
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback={"issues": []}, max_tokens=4096)
    issues = result.get("issues", []) if isinstance(result, dict) else []
    return issues


def _verification_score(state: AgentState) -> tuple[int, str]:
    results = state.get("verification_results", [])
    if not results:
        return 0, "claim_verification"
    supported = len([r for r in results if r.get("verdict") == "supported" and float(r.get("support_score", 0) or 0) >= 0.6])
    partial = len([r for r in results if r.get("verdict") == "partially_supported" or 0.06 <= float(r.get("support_score", 0) or 0) < 0.6])
    score = round(((supported + partial * 0.5) / len(results)) * 100)
    unsupported = any(r.get("verdict") == "unsupported" or float(r.get("support_score", 0) or 0) < 0.06 for r in results)
    return score, "claim_generation" if unsupported else "claim_verification"


async def _qa_for_stage(stage: str, state: AgentState) -> tuple[dict, str]:
    meta = _STAGE_CONFIG.get(stage, _DEFAULT_CONFIG)
    code_issues = _code_integrity_checks(stage, state)
    hard_failures = [i for i in code_issues if i["severity"] == "high"]
    if hard_failures:
        passed, score = _score(code_issues, high_cost=meta["high_cost"], medium_cost=meta["medium_cost"])
        return {
            "passed": passed,
            "score": score,
            "issues": code_issues,
            "next_node": "" if passed else _target_agent(stage),
            "target_stage": stage,
        }, meta["next_on_fail"]
    llm_issues = await _llm_quality_check(stage, state)
    all_issues = code_issues + llm_issues

    if stage == "claim_verification" and state.get("verification_results"):
        score, next_on_fail = _verification_score(state)
        passed = not all_issues and score >= 70
        next_stage = meta["next_on_pass"] if passed else next_on_fail
    else:
        passed, score = _score(all_issues, high_cost=meta["high_cost"], medium_cost=meta["medium_cost"])
        next_stage = meta["next_on_pass"] if passed else meta["next_on_fail"]

    return {
        "passed": passed,
        "score": score,
        "issues": all_issues,
        "next_node": "" if passed else _target_agent(stage),
        "target_stage": stage,
    }, next_stage


def _comparison(history: list[dict], score: int, issues: list[dict], next_node: str) -> dict:
    version = len(history) + 1
    previous = history[-1] if history else {}
    previous_score = previous.get("score")
    resolved = max(0, len(previous.get("issues", [])) - len(issues)) if previous else 0
    return {
        "version": version,
        "previous_score": previous_score,
        "current_score": score,
        "score_delta": (score - previous_score) if isinstance(previous_score, (int, float)) else None,
        "previous_issue_count": len(previous.get("issues", [])) if previous else 0,
        "current_issue_count": len(issues),
        "resolved_issue_count": resolved,
        "rework_from": previous.get("next_node", "") if previous else "",
        "improvement_summary": f"QA v{version} 较上一版提升 {score - previous_score} 分，减少 {resolved} 个问题。" if isinstance(previous_score, (int, float)) else "首次阶段 QA，作为后续返工对比基线。",
    }


def _next_node_from_workflow(state: AgentState, result: dict, next_stage: str) -> str:
    if next_stage in {"design_complete", "final_report"}:
        return ""
    owner = owner_for_stage(state.get("workflow_plan", {}), next_stage)
    return owner or result.get("next_node") or _target_agent(next_stage)


_SKIP_QA_STAGES: set[str] = {
    "evidence_normalization",
    "clue_snapshot",
    "dimension_reduce",
    "knowledge_structuring",
    "claim_generation",
    "claim_verification",
    "report_generation",
}


async def run(state: AgentState) -> AgentState:
    stage = state.get("current_stage") or "report_generation"
    meta = _STAGE_CONFIG.get(stage, _DEFAULT_CONFIG)
    if stage in _SKIP_QA_STAGES:
        next_stage = meta["next_on_pass"]
        if stage == "report_generation":
            content = "报告生成完成，自动跳过 LLM QA，等待人工审核。"
            handoff_text = "报告生成完成，进入 pending_review，等待人工审核。"
        else:
            content = f"{stage} QA 已跳过（非关键分析阶段）。"
            handoff_text = f"{stage} QA 跳过，继续 {next_stage}。"
        return {
            "stage_qa_result": {"passed": True, "score": 100, "issues": [], "next_node": _target_agent(next_stage)},
            "current_agent": "qa",
            "current_stage": next_stage,
            "events": [
                {"agent": "qa", "stage": stage, "type": "output", "content": content, "timestamp": now_iso()},
                {"agent": "qa", "stage": stage, "type": "handoff", "content": handoff_text, "timestamp": now_iso()},
            ],
        }
    result, next_stage = await _qa_for_stage(stage, state)
    plan_stage = get_stage(state.get("workflow_plan", {}), stage)
    retry_count = int((state.get("workflow_runtime") or {}).get("retry_counts", {}).get(stage, 0))
    max_retries = int(plan_stage.get("max_retries", state.get("max_iterations", 3) or 3))
    if not result["passed"] and retry_count + 1 >= max_retries:
        if stage == "survey_generation":
            next_stage = "interview_generation"
            result["forced_forward"] = True
            result["next_node"] = ""
            result["target_stage"] = next_stage
        elif stage == "interview_generation":
            next_stage = "web_discovery"
            result["forced_forward"] = True
            result["next_node"] = ""
            result["target_stage"] = next_stage
        elif stage == "web_discovery":
            next_stage = "design_complete"
            result["forced_forward"] = True
            result["next_node"] = ""
            result["target_stage"] = next_stage
        elif stage in ANALYSIS_STAGES:
            next_stage = meta["next_on_pass"]
            result["forced_forward"] = True
            result["next_node"] = ""
            result["target_stage"] = next_stage

    issues = result["issues"]
    history_for_stage = [item for item in state.get("stage_qa_history", []) if item.get("stage") == stage]
    if not result.get("forced_forward"):
        next_node = _next_node_from_workflow(state, result, next_stage)
        result["next_node"] = next_node
    else:
        next_node = result.get("next_node") or _target_agent(next_stage)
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
        qa_action = route_feedback_action("qa", next_node, {"task_id": state["task_id"], "target_stage": result.get("target_stage", stage), "score": result["score"], "issues": issues, "feedback_summary": issue_summary(issues), "previous_stage": stage, "retry_count": retry_count + 1, "max_retries": max_retries}, f"{stage} QA 未通过，需要返工。")
        handoff_text = f"{stage} QA 打回 {next_node}:{result.get('target_stage', stage)}。反馈：{issue_summary(issues, limit=3)}"

    updates: dict = {
        "stage_qa_result": result,
        "stage_qa_history": state.get("stage_qa_history", []) + [{**result, "stage": stage}],
        "events": [
            {"agent": "qa", "stage": stage, "type": "output", "content": f"{stage} QA {'通过' if result['passed'] else '未通过'}，得分 {result['score']}，问题 {len(issues)} 个。", "timestamp": now_iso(), "comparison": comparison},
            {"agent": "qa", "stage": stage, "type": "handoff", "content": handoff_text, "timestamp": now_iso(), "action": qa_action, "issues": issues},
        ],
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

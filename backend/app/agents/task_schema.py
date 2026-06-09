from __future__ import annotations

from typing import Any


CORE_FIELDS = ["competitor", "dimension", "sentiment", "keywords", "evidence_ids"]


PM_DIMENSIONS = [
    {
        "name": "offering_structure",
        "label": "产品/服务结构",
        "description": "核心功能、使用场景、交付方式和体验差异。",
        "question_goals": ["了解用户主要使用场景", "识别最常用和最不满意的能力"],
        "extraction_slots": ["feature_or_service", "scenario", "experience_feedback", "gap"],
        "qa_rules": {
            "design": ["问卷题目需围绕核心功能和使用场景，不得假设用户已使用特定 Feature"],
            "analysis": ["至少有一条功能或场景相关线索", "结论必须引用 Evidence"],
            "report": ["产品/服务对比必须有 Evidence 引用，不能仅凭印象"],
        },
        "report_section": "产品/服务结构对比",
        "keywords": ["功能", "能力", "场景", "体验", "服务", "feature", "workflow"],
    },
    {
        "name": "pricing",
        "label": "定价与付费",
        "description": "价格感知、套餐限制、付费意愿和成本敏感度。",
        "question_goals": ["了解用户对价格的接受度", "识别影响续费或购买的因素"],
        "extraction_slots": ["price_perception", "willingness_to_pay", "plan_limit", "budget"],
        "qa_rules": {
            "design": ["问卷题目不能暗示具体价格区间或引导用户选择某定价方案"],
            "analysis": ["至少覆盖价格或付费意愿", "不能虚构具体价格"],
            "report": ["定价结论必须有证据支撑，不能主观推测"],
        },
        "report_section": "定价与付费对比",
        "keywords": ["价格", "套餐", "付费", "预算", "订阅", "pricing", "billing"],
    },
    {
        "name": "target_users",
        "label": "目标用户",
        "description": "角色、团队规模、使用频率、购买/采用决策因素。",
        "question_goals": ["识别受访者角色", "识别典型用户画像和使用频率"],
        "extraction_slots": ["role", "team_type", "usage_frequency", "decision_factor"],
        "qa_rules": {
            "design": ["用户角色题需覆盖目标产品实际用户类型，不预设用户身份"],
            "analysis": ["至少有角色或使用行为信息"],
            "report": ["用户画像必须有数据支撑，不能基于假设"],
        },
        "report_section": "用户画像与使用场景",
        "keywords": ["用户", "角色", "画像", "团队", "频率", "persona", "segment"],
    },
    {
        "name": "user_voices",
        "label": "用户反馈",
        "description": "满意点、痛点、抱怨、改进建议和切换原因。",
        "question_goals": ["收集正负反馈", "识别切换或放弃原因"],
        "extraction_slots": ["positive_feedback", "pain_point", "switching_reason", "suggestion"],
        "qa_rules": {
            "design": ["痛点题需保持中立，不能要求用户必须提供开放反馈"],
            "analysis": ["至少包含一个开放反馈或痛点问题"],
            "report": ["用户反馈结论必须有原文引用"],
        },
        "report_section": "用户评价与痛点分析",
        "keywords": ["反馈", "痛点", "满意", "抱怨", "建议", "切换", "feedback", "pain"],
    },
    {
        "name": "roadmap",
        "label": "路线图建议",
        "description": "优先级、下一阶段改进方向和产品迭代建议。",
        "question_goals": ["识别用户希望优先改进的方向"],
        "extraction_slots": ["priority", "roadmap_item", "expected_value"],
        "qa_rules": {
            "design": ["路线图问卷题不能预设功能优先级或暗示竞品方向"],
            "analysis": ["建议必须来自用户反馈或证据摘要"],
            "report": ["路线图建议必须有证据支撑，不能凭空想象"],
        },
        "report_section": "需求优先级与路线图建议",
        "keywords": ["优先级", "路线图", "迭代", "改进", "priority", "roadmap"],
    },
]


FOUNDER_DIMENSIONS = [
    {
        "name": "market_landscape",
        "label": "市场格局",
        "description": "用户如何看待现有替代方案、市场成熟度和竞争密度。",
        "question_goals": ["识别现有替代方案", "判断用户是否有明确需求"],
        "extraction_slots": ["current_solution", "alternative", "market_signal"],
        "qa_rules": {
            "design": ["替代方案题需保持中立，不能暗示竞品是唯一或最优方案"],
            "analysis": ["至少覆盖现有解决方式或替代方案"],
            "report": ["市场格局结论必须有证据支撑"],
        },
        "report_section": "市场背景与竞品格局",
        "keywords": ["市场", "替代", "方案", "竞争", "需求", "market", "alternative"],
    },
    {
        "name": "competitive_positioning",
        "label": "竞品定位",
        "description": "用户眼中各方案的差异化、可信度和适用边界。",
        "question_goals": ["理解竞品被选择的原因", "识别差异化切入点"],
        "extraction_slots": ["positioning", "differentiation", "trust_factor"],
        "qa_rules": {
            "design": ["竞品对比题不能有引导性，不能暗示某方案更优"],
            "analysis": ["至少有竞品或替代方案对比线索"],
            "report": ["竞品定位必须有证据支撑"],
        },
        "report_section": "定位矩阵",
        "keywords": ["定位", "差异", "竞品", "选择", "信任", "positioning"],
    },
    {
        "name": "business_model",
        "label": "商业模式",
        "description": "付费方式、购买意愿、预算、采购门槛和可持续收入模型。",
        "question_goals": ["判断付费意愿", "识别可接受的商业模式"],
        "extraction_slots": ["payment_mode", "willingness_to_pay", "budget", "purchase_barrier"],
        "qa_rules": {
            "design": ["付费意愿题需保持中立，不能暗示合理价格范围或支付方式"],
            "analysis": ["至少覆盖付费意愿或采购门槛"],
            "report": ["商业模式结论必须有证据支撑"],
        },
        "report_section": "商业模式与定价对比",
        "keywords": ["商业模式", "收入", "付费", "订阅", "预算", "business", "revenue"],
    },
    {
        "name": "target_segments",
        "label": "目标细分用户",
        "description": "早期用户、强需求人群、使用场景和决策角色。",
        "question_goals": ["识别最可能采用的细分用户", "确认用户角色和强需求场景"],
        "extraction_slots": ["segment", "role", "urgent_need", "scenario"],
        "qa_rules": {
            "design": ["目标用户题需覆盖可能的分群，不能假设单一用户类型"],
            "analysis": ["至少有用户角色或强需求场景"],
            "report": ["用户细分必须有数据支撑"],
        },
        "report_section": "目标用户细分",
        "keywords": ["用户", "细分", "角色", "场景", "需求", "segment", "persona"],
    },
    {
        "name": "mvp",
        "label": "MVP 建议",
        "description": "最小可行产品应优先验证的功能、信任条件和交付方式。",
        "question_goals": ["识别 MVP 必须包含的能力", "判断用户愿意试用的条件"],
        "extraction_slots": ["mvp_feature", "must_have", "trust_condition", "adoption_trigger"],
        "qa_rules": {
            "design": ["MVP 功能题不能预设具体功能或暗示用户偏好"],
            "analysis": ["MVP 建议必须来自需求或痛点证据"],
            "report": ["MVP 建议必须有证据支撑"],
        },
        "report_section": "MVP 产品建议",
        "keywords": ["MVP", "最小可行", "优先", "试用", "验证", "must have"],
    },
]


def fallback_dimensions(mode: str) -> list[dict[str, Any]]:
    return PM_DIMENSIONS if mode == "product_manager" else FOUNDER_DIMENSIONS


def _merge_qa_rules(item_rules: dict, fallback_rules: dict) -> dict:
    merged = {}
    for phase in ("design", "analysis", "report"):
        item_list = item_rules.get(phase) if isinstance(item_rules.get(phase), list) else None
        fb_list = fallback_rules.get(phase) if isinstance(fallback_rules.get(phase), list) else []
        merged[phase] = item_list if item_list else fb_list
    return merged


def _clean_dimension(item: Any, fallback: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(item, dict):
        item = {}
    name = str(item.get("name") or fallback["name"]).strip()
    label = str(item.get("label") or fallback.get("label") or name).strip()
    item_qa = item.get("qa_rules") if isinstance(item.get("qa_rules"), dict) else {}
    fb_qa = fallback.get("qa_rules") if isinstance(fallback.get("qa_rules"), dict) else {}
    return {
        "name": name,
        "label": label,
        "description": str(item.get("description") or fallback.get("description", "")).strip(),
        "question_goals": item.get("question_goals") if isinstance(item.get("question_goals"), list) else fallback.get("question_goals", []),
        "extraction_slots": item.get("extraction_slots") if isinstance(item.get("extraction_slots"), list) else fallback.get("extraction_slots", []),
        "qa_rules": _merge_qa_rules(item_qa, fb_qa),
        "report_section": str(item.get("report_section") or fallback.get("report_section") or label).strip(),
        "keywords": item.get("keywords") if isinstance(item.get("keywords"), list) else fallback.get("keywords", []),
    }


def normalize_task_schema(raw: dict[str, Any] | None, state: dict[str, Any]) -> dict[str, Any]:
    mode = state.get("analysis_mode", "product_manager")
    fallback = fallback_dimensions(mode)
    raw = raw if isinstance(raw, dict) else {}
    raw_dimensions = raw.get("dimensions")
    if not isinstance(raw_dimensions, list) or not raw_dimensions:
        raw_dimensions = fallback
    fallback_by_name = {item["name"]: item for item in fallback}
    dimensions = []
    seen = set()
    for index, item in enumerate(raw_dimensions):
        candidate_name = item.get("name") if isinstance(item, dict) else ""
        fallback_item = fallback_by_name.get(candidate_name) or fallback[min(index, len(fallback) - 1)]
        cleaned = _clean_dimension(item, fallback_item)
        if cleaned["name"] in seen:
            continue
        seen.add(cleaned["name"])
        dimensions.append(cleaned)
    if not dimensions:
        dimensions = fallback
    products = [state.get("target_product", ""), *state.get("competitors", [])]
    products = [item for item in products if item]
    report_sections = raw.get("report_framework", {}).get("sections") if isinstance(raw.get("report_framework"), dict) else None
    if not isinstance(report_sections, list) or not report_sections:
        report_sections = ["执行摘要", *[dim["report_section"] for dim in dimensions], "SWOT 分析", "竞品对比矩阵", "关键结论与建议", "风险与限制", "来源列表"]
    return {
        "schema_name": raw.get("schema_name") or f"{state.get('industry', '通用行业')}竞品调研任务 Schema",
        "core_fields": raw.get("core_fields") if isinstance(raw.get("core_fields"), list) else CORE_FIELDS,
        "dimensions": dimensions,
        "competitors": raw.get("competitors") if isinstance(raw.get("competitors"), list) and raw.get("competitors") else products,
        "report_framework": {
            "structure": raw.get("report_framework", {}).get("structure", "dynamic_competitive_research_report") if isinstance(raw.get("report_framework"), dict) else "dynamic_competitive_research_report",
            "sections": report_sections,
        },
        "evidence_policy": raw.get("evidence_policy") if isinstance(raw.get("evidence_policy"), dict) else {
            "require_evidence_ids": True,
            "require_quote_for_clue": True,
            "unsupported_claim_action": "revise_or_delete",
        },
        "qa_rules": raw.get("qa_rules") if isinstance(raw.get("qa_rules"), dict) else {
            "design": ["问卷题目不能诱导用户倾向某产品"],
            "analysis": ["维度摘要必须提炼核心发现，不能只堆数据"],
            "report": ["报告结论必须有证据支撑，不能凭空断言"],
        },
    }


def get_task_schema(state: dict[str, Any]) -> dict[str, Any]:
    plan = state.get("collection_plan") if isinstance(state.get("collection_plan"), dict) else {}
    raw = plan.get("task_schema") or plan.get("extraction_schema") or {}
    return normalize_task_schema(raw, state)


def dimensions(state: dict[str, Any]) -> list[dict[str, Any]]:
    return get_task_schema(state).get("dimensions", [])


def dimension_names(state: dict[str, Any]) -> list[str]:
    return [item["name"] for item in dimensions(state)]


def default_dimension(state: dict[str, Any]) -> str:
    names = dimension_names(state)
    return names[0] if names else "general"


def dimension_label(state: dict[str, Any], name: str) -> str:
    for item in dimensions(state):
        if item["name"] == name:
            return item.get("label", name)
    return name or "综合"


def dimension_keywords(state: dict[str, Any]) -> dict[str, set[str]]:
    mapping: dict[str, set[str]] = {}
    for item in dimensions(state):
        terms = set(str(value).lower() for value in item.get("keywords", []) if str(value).strip())
        terms.update(str(value).lower() for value in item.get("question_goals", []) if str(value).strip())
        terms.update(str(value).lower() for value in item.get("extraction_slots", []) if str(value).strip())
        mapping[item["name"]] = terms
    return mapping


def dimension_prompt_enum(state: dict[str, Any]) -> str:
    names = dimension_names(state)
    return "/".join(names) if names else "general"


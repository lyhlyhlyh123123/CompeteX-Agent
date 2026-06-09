from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from app.agents.state import AgentState
from app.agents.task_schema import default_dimension, dimensions, dimension_label
from app.tools.context_tools import group_clues_by_dimension, tokenize


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


POSITIVE = {"是", "yes", "非常满意", "满意", "非常重要", "比较重要", "非常合理", "基本合理", "愿意"}
NEGATIVE = {"否", "no", "不满意", "不重要", "太贵了", "偏贵", "几乎不用", "不愿意"}


def _answer_key(answer: Any) -> str:
    if isinstance(answer, list):
        return " / ".join(str(a).strip() for a in answer if str(a).strip())
    return str(answer).strip()


def _derive_sentiment(answer: Any) -> str:
    if isinstance(answer, list):
        text = " ".join(map(str, answer))
    else:
        text = str(answer).strip()
    if text in POSITIVE:
        return "positive"
    if text in NEGATIVE:
        return "negative"
    if text.isdigit():
        value = int(text)
        if value >= 4:
            return "positive"
        if value <= 2:
            return "negative"
    return "neutral"


def _survey_direct_stats(evidences: list[dict], state: AgentState) -> dict[str, dict]:
    all_responses: dict[str, list[dict]] = {}
    for ev in evidences:
        try:
            answers = json.loads(ev.get("raw_text", "[]"))
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(answers, list):
            continue
        source_id = ev.get("source_id", "")
        for item in answers:
            dim = str(item.get("dimension") or default_dimension(state))
            if dim not in all_responses:
                all_responses[dim] = []
            answer = item.get("answer", "")
            all_responses[dim].append({
                "source_id": source_id,
                "question": str(item.get("question", "")),
                "dimension": dim,
                "answer": answer,
                "answer_key": _answer_key(answer),
                "sentiment": _derive_sentiment(answer),
            })

    result: dict[str, dict] = {}
    for dim, responses in all_responses.items():
        distribution: Counter[str] = Counter()
        sentiment_dist: Counter[str] = Counter()
        evidence_set: set[str] = set()
        for r in responses:
            distribution[r["answer_key"]] += 1
            sentiment_dist[r["sentiment"]] += 1
            evidence_set.add(r["source_id"])
        label = dimension_label(state, dim)
        total = sum(distribution.values())
        dist_str = "、".join(f"{k}={v}" for k, v in distribution.most_common(5)) or "暂无"
        sentiment_str = "、".join(f"{k}={v}" for k, v in sentiment_dist.most_common()) or "暂无"
        key_findings: list[dict] = []
        for option, count in distribution.most_common(3):
            matching = [r["source_id"] for r in responses if r["answer_key"] == option]
            key_findings.append({
                "finding": f"{count}/{total} 被调查者选择「{option}」",
                "evidence_ids": list(set(matching))[:5],
            })
        result[dim] = {
            "dimension": dim,
            "label": label,
            "source_type": "survey",
            "summary": f"「{label}」问卷维度共 {total} 条回答。选项分布：{dist_str}；情感分布：{sentiment_str}。",
            "survey_stats": {
                "distribution": dict(distribution.most_common()),
                "total_responses": total,
                "sentiment_distribution": dict(sentiment_dist.most_common()),
            },
            "key_findings": key_findings,
            "evidence_ids": sorted(evidence_set),
            "source_count": len(evidence_set),
            "total_responses": total,
            "limitations": "" if total > 0 else "该维度暂无问卷数据。",
        }
    return result


def _interview_direct_insights(evidences: list[dict], state: AgentState) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for ev in evidences:
        try:
            payload = json.loads(ev.get("raw_text", "{}"))
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(payload, dict):
            continue
        structured = payload.get("structured", {})
        if not isinstance(structured, dict):
            continue
        source_id = ev.get("source_id", "")
        raw_clues = structured.get("dimension_clues", [])
        if not isinstance(raw_clues, list):
            continue
        profile = structured.get("participant_profile", {}) if isinstance(structured.get("participant_profile"), dict) else {}
        for item in raw_clues:
            if not isinstance(item, dict):
                continue
            dim = str(item.get("dimension") or default_dimension(state))
            if dim not in result:
                result[dim] = {
                    "dimension": dim,
                    "label": dimension_label(state, dim),
                    "source_type": "interview",
                    "interview_insights": [],
                    "evidence_ids": [],
                    "total_interviews": 0,
                }
            result[dim]["interview_insights"].append({
                "finding": str(item.get("summary", "")),
                "quote": str(item.get("evidence_quote", "")),
                "sentiment": item.get("sentiment") if item.get("sentiment") in {"positive", "negative", "neutral"} else "neutral",
                "competitor": item.get("competitor") or "all_products",
                "participant_role": profile.get("role", "unknown"),
                "evidence_ids": [source_id],
            })
            result[dim]["evidence_ids"].append(source_id)
            result[dim]["total_interviews"] += 1
    for dim, data in result.items():
        if data["evidence_ids"]:
            data["evidence_ids"] = sorted(set(data["evidence_ids"]))
        data["source_count"] = len(data["evidence_ids"])
    return result


def _aggregate_dimension(state: AgentState, dimension: str, clues: list[dict]) -> dict:
    competitor_counts: Counter[str] = Counter()
    sentiment_counts: Counter[str] = Counter()
    keywords: list[str] = []
    findings: list[str] = []
    evidence_ids: set[str] = set()
    for clue in clues:
        evidence_ids.update(eid for eid in clue.get("evidence_ids", []) if eid)
        competitor_counts[clue.get("competitor") or "unknown"] += 1
        sentiment_counts[clue.get("sentiment", "neutral")] += 1
        summary = clue.get("summary", "")
        if summary:
            findings.append(summary[:220])
            keywords.extend(tokenize(summary))
        keywords.extend(str(item) for item in clue.get("keywords", []) if str(item))
    label = dimension_label(state, dimension)
    comp_str = "、".join(f"{k}={v}" for k, v in competitor_counts.most_common(5)) or "暂无"
    sentiment_str = "、".join(f"{k}={v}" for k, v in sentiment_counts.most_common()) or "暂无"
    total = len(clues)
    return {
        "source_type": "document",
        "summary": f"「{label}」维度共聚合 {total} 条线索。竞品分布：{comp_str}；情感分布：{sentiment_str}。",
        "clue_aggregation": {
            "total_clues": total,
            "competitor_distribution": dict(competitor_counts.most_common()),
            "sentiment_distribution": dict(sentiment_counts.most_common()),
            "keyword_frequencies": Counter(keywords).most_common(30),
        },
        "key_findings": [{"finding": f} for f in findings[:5]] if findings else [],
        "evidence_ids": sorted(evidence_ids),
        "source_count": len(evidence_ids),
        "limitations": "" if total > 0 else "当前维度暂无线索。",
    }


async def run(state: AgentState) -> AgentState:
    all_evidences = state.get("evidences", [])
    survey_evidences = [ev for ev in all_evidences if ev.get("source_type") == "survey_response"]
    interview_evidences = [ev for ev in all_evidences if ev.get("source_type") == "ai_interview"]

    all_dim_names = [dim["name"] for dim in dimensions(state)]
    summaries: dict[str, dict] = {name: {"dimension": name, "label": dimension_label(state, name), "key_findings": [], "evidence_ids": [], "source_count": 0, "limitations": "该维度暂无数据。"} for name in all_dim_names}

    if survey_evidences:
        survey_stats = _survey_direct_stats(survey_evidences, state)
        for dim, data in survey_stats.items():
            summaries[dim] = _merge_dim_summaries(summaries.get(dim, {}), data)

    if interview_evidences:
        interview_insights = _interview_direct_insights(interview_evidences, state)
        for dim, data in interview_insights.items():
            summaries[dim] = _merge_dim_summaries(summaries.get(dim, {}), data)

    snapshots = state.get("clue_snapshots", [])
    if snapshots:
        clues = [clue for snapshot in snapshots for clue in snapshot.get("clues", [])]
        grouped = group_clues_by_dimension(clues, default_dimension(state))
        for dim_name in all_dim_names:
            dim_clues = grouped.get(dim_name, [])
            if dim_clues:
                doc_data = _aggregate_dimension(state, dim_name, dim_clues)
                summaries[dim_name] = _merge_dim_summaries(summaries.get(dim_name, {}), doc_data)

    total_sources = len(survey_evidences) + len(interview_evidences) + sum(len(s.get("clues", [])) for s in snapshots)
    return {
        "dimension_summaries": summaries,
        "events": [
            {"agent": "analysis_integration", "type": "thought", "content": f"Reduce 阶段：三流合并（{len(survey_evidences)} 份问卷直聚 + {len(interview_evidences)} 份访谈直聚 + {len(snapshots)} 份文档 Clue）。", "timestamp": _ts()},
            {"agent": "analysis_integration", "type": "output", "content": f"聚合完成，共 {len(summaries)} 个维度摘要。", "timestamp": _ts()},
            {"agent": "analysis_integration", "type": "handoff", "content": "dimension_reduce 阶段完成，交给统一 QA Agent 检查维度聚合。", "timestamp": _ts()},
        ],
        "current_agent": "analysis_integration",
    }


def _merge_dim_summaries(existing: dict, incoming: dict) -> dict:
    merged = dict(existing)
    if incoming.get("source_type") == "survey":
        merged["survey_stats"] = incoming.get("survey_stats", {})
        merged["total_responses"] = incoming.get("total_responses", 0)
    elif incoming.get("source_type") == "interview":
        merged["interview_insights"] = merged.get("interview_insights", []) + incoming.get("interview_insights", [])
        merged["total_interviews"] = merged.get("total_interviews", 0) + incoming.get("total_interviews", 0)
    elif incoming.get("source_type") == "document":
        merged["clue_aggregation"] = incoming.get("clue_aggregation", {})
    merged["summary"] = incoming.get("summary", existing.get("summary", ""))
    merged["limitations"] = incoming.get("limitations", existing.get("limitations", ""))
    merged["key_findings"] = existing.get("key_findings", []) + incoming.get("key_findings", [])
    merged["evidence_ids"] = sorted(set(existing.get("evidence_ids", []) + incoming.get("evidence_ids", [])))
    merged["source_count"] = len(merged["evidence_ids"])
    return merged


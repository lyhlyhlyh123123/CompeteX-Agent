from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from typing import Any

from app.config import settings


DIMENSION_KEYWORDS: dict[str, set[str]] = {
    "offering_structure": {"功能", "能力", "服务", "场景", "集成", "feature", "workflow", "product", "service"},
    "pricing": {"价格", "套餐", "付费", "预算", "订阅", "费用", "pricing", "price", "plan", "billing"},
    "target_users": {"用户", "画像", "角色", "人群", "需求", "persona", "user", "segment"},
    "user_voices": {"反馈", "痛点", "满意", "抱怨", "建议", "voice", "review", "pain", "feedback"},
    "market_opportunity": {"市场", "机会", "需求", "增长", "替代", "market", "opportunity", "demand"},
    "positioning_matrix": {"定位", "差异化", "竞品", "替代", "positioning", "competitor", "differentiation"},
    "business_model": {"商业模式", "收入", "付费", "订阅", "business", "revenue", "monetization"},
    "mvp_suggestions": {"mvp", "最小可行", "优先级", "路线图", "roadmap", "priority"},
    "roadmap_suggestions": {"路线图", "迭代", "优先级", "改进", "roadmap", "iteration", "priority"},
}


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def tokenize(text: str) -> list[str]:
    lowered = (text or "").lower()
    ascii_tokens = re.findall(r"[a-z0-9_+-]{2,}", lowered)
    cjk = re.findall(r"[\u4e00-\u9fff]{2,}", lowered)
    cjk_tokens: list[str] = []
    for token in cjk:
        if len(token) <= 4:
            cjk_tokens.append(token)
        else:
            cjk_tokens.extend(token[index:index + 2] for index in range(len(token) - 1))
    return ascii_tokens + cjk_tokens


def chunk_evidences(evidences: list[dict]) -> tuple[list[dict], dict]:
    started = time.time()
    chunk_size = max(settings.EVIDENCE_CHUNK_SIZE, 300)
    overlap = min(max(settings.EVIDENCE_CHUNK_OVERLAP, 0), chunk_size // 3)
    chunks: list[dict] = []
    for evidence in evidences:
        source_id = evidence.get("source_id", "")
        text = "\n".join([
            evidence.get("title", ""),
            evidence.get("content_snippet", ""),
            evidence.get("raw_text", ""),
        ]).strip()
        if not text:
            continue
        start = 0
        index = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            chunk_text = text[start:end].strip()
            if chunk_text:
                chunks.append({
                    "chunk_id": f"{source_id}_chunk_{index:04d}",
                    "source_id": source_id,
                    "chunk_index": index,
                    "competitor": evidence.get("competitor", ""),
                    "dimension": evidence.get("dimension", ""),
                    "source_type": evidence.get("source_type", ""),
                    "text": chunk_text,
                })
            if end >= len(text):
                break
            start = end - overlap
            index += 1
    trace = {
        "tool_name": "chunk_processor.split_evidence",
        "status": "success",
        "latency_ms": (time.time() - started) * 1000,
        "error": "",
        "input_json": {"evidence_count": len(evidences), "chunk_size": chunk_size, "overlap": overlap},
        "output_json": {"chunk_count": len(chunks)},
    }
    return chunks, trace


def context_from_chunks(chunks: list[dict], max_chars_per_item: int = 900) -> str:
    return "\n".join(
        f"[{item.get('chunk_id')}] source={item.get('source_id')} competitor={item.get('competitor')} "
        f"dimension={item.get('dimension')}\n{_text(item.get('text'))[:max_chars_per_item]}"
        for item in chunks
    )


def _clue_search_text(clue: dict) -> str:
    return " ".join(
        _text(clue.get(key))
        for key in ["dimension", "summary", "evidence_quote", "competitor", "source_id"]
    )


def select_clues(
    clues: list[dict],
    *,
    dimension: str = "",
    query: str = "",
    top_k: int = 20,
) -> tuple[list[dict], dict]:
    started = time.time()
    terms = set(tokenize(query)) | DIMENSION_KEYWORDS.get(dimension, set())
    scored: list[tuple[float, dict]] = []
    for clue in clues:
        text = _clue_search_text(clue)
        tokens = Counter(tokenize(text))
        score = 0.0
        if clue.get("dimension") == dimension:
            score += 5.0
        for term in terms:
            if term.lower() in tokens or term.lower() in text.lower():
                score += 1.0 + min(tokens.get(term.lower(), 0), 3) * 0.2
        if score > 0 or not terms:
            scored.append((score or 0.1, clue))
    scored.sort(key=lambda item: item[0], reverse=True)
    selected = [item[1] for item in scored[:top_k]]
    trace = {
        "tool_name": "context.select_clues",
        "status": "success",
        "latency_ms": (time.time() - started) * 1000,
        "error": "",
        "input_json": {"dimension": dimension, "query": query, "clue_count": len(clues), "top_k": top_k},
        "output_json": {"selected_count": len(selected)},
    }
    return selected, trace


def group_clues_by_dimension(clues: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for clue in clues:
        grouped[clue.get("dimension") or "user_voices"].append(clue)
    return dict(grouped)


def clue_context(clues: list[dict], max_chars_per_item: int = 700) -> str:
    return "\n".join(
        f"- source={clue.get('source_id')} dimension={clue.get('dimension')} competitor={clue.get('competitor')}\n"
        f"  summary={_text(clue.get('summary'))[:max_chars_per_item]}\n"
        f"  quote={_text(clue.get('evidence_quote'))[:max_chars_per_item]}"
        for clue in clues
    )


def support_diagnostics(claim: dict, evidences: list[dict]) -> dict:
    claim_terms = set(tokenize(" ".join(_text(claim.get(key)) for key in ["dimension", "claim", "reasoning"])))
    claim_terms |= DIMENSION_KEYWORDS.get(_text(claim.get("dimension")), set())
    evidence_terms: set[str] = set()
    evidence_ids = []
    quote_hits = []
    for evidence in evidences:
        evidence_ids.append(evidence.get("source_id", ""))
        text = " ".join(_text(evidence.get(key)) for key in ["dimension", "title", "content_snippet", "raw_text"])
        evidence_terms.update(tokenize(text))
        if evidence.get("content_snippet"):
            quote_hits.append(evidence.get("content_snippet", "")[:160])
    matched_terms = sorted(term for term in claim_terms if term in evidence_terms)
    score = len(matched_terms) / max(len(claim_terms), 1)
    if claim.get("dimension") and any(evidence.get("dimension") == claim.get("dimension") for evidence in evidences):
        score += 0.25
    return {
        "claim_id": claim.get("claim_id"),
        "evidence_ids": evidence_ids,
        "support_score": round(score, 3),
        "supported": score >= 0.06,
        "matched_terms": matched_terms[:12],
        "supporting_quotes": quote_hits[:3],
    }

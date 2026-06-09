from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from typing import Any

from app.config import settings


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


_JUNK_CHUNK_MIN_LENGTH = 100
_JUNK_CHUNK_PATTERNS: list[re.Pattern] = [
    re.compile(r"登录|注册|忘记密码|验证码"),
    re.compile(r"copyright|©|all rights reserved", re.I),
    re.compile(r"首页|上一页|下一页|末页|第\d+页"),
    re.compile(r"footer|sidebar|menu|navbar|breadcrumb", re.I),
    re.compile(r"热门推荐|相关文章|推荐文章|猜你喜欢"),
    re.compile(r"分享到|微信|微博|QQ空间|复制链接"),
    re.compile(r"广告|推广|赞助|软文"),
    re.compile(r"sign\s*(?:in|up)|log\s*(?:in|out)|register|subscribe", re.I),
    re.compile(r"get\s+started|learn\s+more|read\s+more|view\s+all", re.I),
    re.compile(r"products?|solutions?|resources|pricing|enterprise", re.I),
    re.compile(r"features?|blog|support|docs?(?:umentation)?", re.I),
]


def _is_junk_chunk(text: str) -> bool:
    stripped = re.sub(r"\s+", "", text)
    if len(stripped) < _JUNK_CHUNK_MIN_LENGTH:
        return True
    nav_count = sum(1 for p in _JUNK_CHUNK_PATTERNS if p.search(text))
    return nav_count >= 3


def chunk_evidences(evidences: list[dict]) -> tuple[list[dict], dict]:
    started = time.time()
    chunk_size = max(settings.EVIDENCE_CHUNK_SIZE, 300)
    chunks: list[dict] = []
    junk_count = 0
    total_chunks = 0
    for evidence in evidences:
        source_id = evidence.get("source_id", "")
        text = "\n".join([
            evidence.get("title", ""),
            evidence.get("raw_text", ""),
        ]).strip()
        if not text:
            continue
        start = 0
        index = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            chunk_text = text[start:end].strip()
            total_chunks += 1
            if chunk_text and not _is_junk_chunk(chunk_text):
                chunks.append({
                    "chunk_id": f"{source_id}_chunk_{index:04d}",
                    "source_id": source_id,
                    "chunk_index": index,
                    "competitor": evidence.get("competitor", ""),
                    "dimension": evidence.get("dimension", ""),
                    "source_type": evidence.get("source_type", ""),
                    "text": chunk_text,
                })
                index += 1
            else:
                junk_count += 1
            if end >= len(text):
                break
            start = end
    trace = {
        "tool_name": "chunk_processor.split_evidence",
        "status": "success",
        "latency_ms": (time.time() - started) * 1000,
        "error": "",
        "input_json": {"evidence_count": len(evidences), "chunk_size": chunk_size, "overlap": 0},
        "output_json": {"chunk_count": len(chunks), "junk_filtered": junk_count, "total_chunks": total_chunks},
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
    keyword_map: dict[str, set[str]] | None = None,
) -> tuple[list[dict], dict]:
    started = time.time()
    dimension_terms = (keyword_map or {}).get(dimension, set())
    terms = set(tokenize(query)) | set(str(term).lower() for term in dimension_terms)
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


def group_clues_by_dimension(clues: list[dict], default_dimension: str = "general") -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for clue in clues:
        grouped[clue.get("dimension") or default_dimension].append(clue)
    return dict(grouped)


def clue_context(clues: list[dict], max_chars_per_item: int = 700) -> str:
    return "\n".join(
        f"- source={clue.get('source_id')} dimension={clue.get('dimension')} competitor={clue.get('competitor')}\n"
        f"  summary={_text(clue.get('summary'))[:max_chars_per_item]}\n"
        f"  quote={_text(clue.get('evidence_quote'))[:max_chars_per_item]}"
        for clue in clues
    )


def support_diagnostics(claim: dict, evidences: list[dict], keyword_map: dict[str, set[str]] | None = None) -> dict:
    dimension = _text(claim.get("dimension"))
    claim_terms = set(tokenize(" ".join(_text(claim.get(key)) for key in ["dimension", "claim", "reasoning"])))
    claim_terms |= set((keyword_map or {}).get(dimension, set()))
    evidence_terms: set[str] = set()
    evidence_ids = []
    quote_hits = []
    for evidence in evidences:
        evidence_ids.append(evidence.get("source_id", ""))
        text = " ".join(_text(evidence.get(key)) for key in ["dimension", "title", "content_snippet", "raw_text"])
        evidence_terms.update(tokenize(text))
        if evidence.get("content_snippet"):
            quote_hits.append(evidence.get("content_snippet", "") or evidence.get("raw_text", ""))
    matched_terms = sorted(term for term in claim_terms if term in evidence_terms)
    score = len(matched_terms) / max(len(claim_terms), 1)
    if dimension and any(evidence.get("dimension") == dimension for evidence in evidences):
        score += 0.25
    score = min(score, 1.0)
    return {
        "claim_id": claim.get("claim_id"),
        "evidence_ids": evidence_ids,
        "support_score": round(score, 3),
        "supported": score >= 0.06,
        "matched_terms": matched_terms[:12],
        "supporting_quotes": quote_hits[:3],
    }


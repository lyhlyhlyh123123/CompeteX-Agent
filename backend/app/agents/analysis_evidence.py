import re
from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.tools.context_tools import chunk_evidences


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


async def run(state: AgentState) -> AgentState:
    seen = set()
    normalized = []
    structured_types = {"survey_response", "ai_interview"}
    structured_evidences: list[dict] = []
    unstructured_evidences: list[dict] = []
    for index, evidence in enumerate(state.get("evidences", []), start=1):
        key = evidence.get("source_id") or evidence.get("url") or f"evidence_{index}"
        if key in seen:
            continue
        seen.add(key)
        evidence = dict(evidence)
        evidence.setdefault("source_id", f"src_{index:03d}")
        evidence.setdefault("task_id", state["task_id"])
        evidence.setdefault("access_time", _ts())
        evidence.setdefault("credibility", "B")
        if not evidence.get("content_snippet"):
            evidence["content_snippet"] = str(evidence.get("raw_text") or "")
        evidence.setdefault("collection_method", evidence.get("source_type", "unknown"))
        snippet = evidence.get("content_snippet", "") or ""
        if len(re.sub(r"\s+", "", snippet)) < 30:
            evidence["credibility"] = "C"
        normalized.append(evidence)
        if evidence.get("source_type") in structured_types:
            structured_evidences.append(evidence)
        else:
            unstructured_evidences.append(evidence)

    unstructured_evidences = [ev for ev in unstructured_evidences if ev.get("credibility") != "C"]
    chunks, chunk_trace = chunk_evidences(unstructured_evidences)
    chunk_events = []
    if chunks:
        chunk_events = [
            {
                "agent": "analysis_integration",
                "type": "tool_call",
                "content": f"Chunk Processor 已按非结构化资料切出 {len(chunks)} 个文本块，供后续 Map 阶段抽取线索。",
                "timestamp": _ts(),
                "tool_trace": chunk_trace,
            },
        ]

    return {
        "events": [
            {
                "agent": "analysis_integration",
                "type": "output",
                "content": f"已汇聚并去重 {len(normalized)} 条 Evidence（{len(structured_evidences)} 条结构化直聚，{len(unstructured_evidences)} 条非结构化走 LLM）。",
                "timestamp": _ts(),
            },
            *chunk_events,
            {
                "agent": "analysis_integration",
                "type": "handoff",
                "content": "evidence_normalization 阶段完成，交给统一 QA Agent 检查证据库。",
                "timestamp": _ts(),
            },
        ],
        "current_agent": "analysis_integration",
        "evidences": normalized,
        "evidence_chunks": chunks,
    }

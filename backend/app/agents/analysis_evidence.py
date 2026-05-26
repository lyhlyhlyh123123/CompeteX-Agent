from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.tools.context_tools import chunk_evidences


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


async def run(state: AgentState) -> AgentState:
    seen = set()
    normalized = []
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
        evidence.setdefault("content_snippet", evidence.get("raw_text", "")[:1000])
        evidence.setdefault("collection_method", evidence.get("source_type", "unknown"))
        normalized.append(evidence)

    chunks, chunk_trace = chunk_evidences(normalized)

    return {
        "events": [
            {
                "agent": "analysis_integration",
                "type": "output",
                "content": f"已汇聚并去重 {len(normalized)} 条 Evidence，形成统一 Evidence Store。",
                "timestamp": _ts(),
            },
            {
                "agent": "analysis_integration",
                "type": "tool_call",
                "content": f"Chunk Processor 已按资料切出 {len(chunks)} 个文本块，供后续 Map 阶段抽取线索。",
                "timestamp": _ts(),
                "tool_trace": chunk_trace,
            },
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

from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState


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
        evidence.setdefault("source_id", f"src_{index:03d}")
        evidence.setdefault("task_id", state["task_id"])
        evidence.setdefault("access_time", _ts())
        evidence.setdefault("credibility", "B")
        normalized.append(evidence)

    return {
        "events": [
            {
                "agent": "evidence_builder",
                "type": "output",
                "content": f"已汇聚并去重 {len(normalized)} 条 Evidence，形成统一 Evidence Store。",
                "timestamp": _ts(),
            },
            {
                "agent": "evidence_builder",
                "type": "handoff",
                "content": "证据库构建完成，交给 Structurer 进行知识结构化。",
                "timestamp": _ts(),
            },
        ],
        "current_agent": "evidence_builder",
    }

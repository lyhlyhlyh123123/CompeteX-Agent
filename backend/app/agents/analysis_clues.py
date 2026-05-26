from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.services.llm_service import LLMService
from app.tools.context_tools import context_from_chunks


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _fallback_snapshot(source_id: str, chunks: list[dict]) -> dict:
    clues = []
    for index, chunk in enumerate(chunks[:8], start=1):
        dimension = chunk.get("dimension") or "user_voices"
        text = chunk.get("text", "")
        clues.append({
            "clue_id": f"clue_{source_id}_{index:02d}",
            "dimension": dimension,
            "competitor": chunk.get("competitor", ""),
            "summary": text[:220] or "该资料包含可用于后续分析的用户反馈线索。",
            "evidence_quote": text[:180],
            "sentiment": "neutral",
            "confidence": 0.55,
            "evidence_ids": [source_id],
        })
    return {
        "snapshot_id": f"snapshot_{source_id}",
        "source_id": source_id,
        "source_type": chunks[0].get("source_type", "") if chunks else "",
        "participant_role": "unknown",
        "mentioned_products": sorted({chunk.get("competitor", "") for chunk in chunks if chunk.get("competitor")}),
        "clues": clues,
    }


async def run(state: AgentState) -> AgentState:
    chunks = state.get("evidence_chunks", [])
    grouped: dict[str, list[dict]] = defaultdict(list)
    for chunk in chunks:
        grouped[chunk.get("source_id", "unknown")].append(chunk)

    snapshots: list[dict] = []
    llm_traces = []
    for source_id, items in grouped.items():
        fallback = _fallback_snapshot(source_id, items)
        context = context_from_chunks(items[:12], max_chars_per_item=900)
        system_prompt = """你是 CompeteX-Agent 的 Analysis Integration Agent，当前执行 clue_snapshot Map 阶段。
你的任务是从单份资料中抽取局部线索快照，不写报告、不做跨资料结论。
只能输出 JSON：
{
  "snapshot_id": "",
  "source_id": "",
  "source_type": "",
  "participant_role": "unknown",
  "mentioned_products": [],
  "clues": [
    {
      "clue_id": "",
      "dimension": "offering_structure/pricing/target_users/user_voices/market_opportunity/positioning_matrix/business_model/mvp_suggestions/roadmap_suggestions",
      "competitor": "",
      "summary": "只基于原文的线索摘要",
      "evidence_quote": "能支撑该线索的原文短句",
      "sentiment": "positive/negative/neutral",
      "confidence": 0.0,
      "evidence_ids": []
    }
  ]
}
规则：
1. 每条 clue 必须有 evidence_quote 和 evidence_ids。
2. 只抽取原文出现的信息；没有提到就不要编造。
3. 每份资料最多输出 8 条高价值线索。"""
        user_prompt = f"""任务：{state['target_product']} vs {', '.join(state['competitors'])}
行业：{state['industry']}
source_id：{source_id}
资料分块：
{context}"""
        result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=4096)
        snapshot = result if isinstance(result, dict) else fallback
        snapshot.setdefault("source_id", source_id)
        snapshot.setdefault("snapshot_id", f"snapshot_{source_id}")
        snapshot.setdefault("clues", [])
        fixed_clues = []
        for index, clue in enumerate(snapshot.get("clues", []), start=1):
            if not isinstance(clue, dict):
                continue
            clue.setdefault("clue_id", f"clue_{source_id}_{index:02d}")
            clue.setdefault("dimension", "user_voices")
            clue.setdefault("competitor", items[0].get("competitor", "") if items else "")
            clue.setdefault("summary", "")
            clue.setdefault("evidence_quote", clue.get("summary", "")[:180])
            clue.setdefault("sentiment", "neutral")
            clue.setdefault("confidence", 0.5)
            clue["evidence_ids"] = [eid for eid in clue.get("evidence_ids", [source_id]) if eid == source_id] or [source_id]
            fixed_clues.append(clue)
        snapshot["clues"] = fixed_clues
        snapshots.append(snapshot)
        llm_traces.append(trace)

    flat_clues = [clue for snapshot in snapshots for clue in snapshot.get("clues", [])]
    events = [
        {
            "agent": "analysis_integration",
            "type": "thought",
            "content": f"Map 阶段开始：按 source_id 将 {len(chunks)} 个 chunk 聚合为 {len(grouped)} 份资料。",
            "timestamp": _ts(),
        },
        *[
            {
                "agent": "analysis_integration",
                "type": "tool_call",
                "content": f"clue_snapshot 抽取 source={snapshot.get('source_id')}，得到 {len(snapshot.get('clues', []))} 条线索。",
                "timestamp": _ts(),
                "tool_trace": trace,
            }
            for snapshot, trace in zip(snapshots, llm_traces)
        ],
        {
            "agent": "analysis_integration",
            "type": "output",
            "content": f"已生成 {len(snapshots)} 份局部线索快照，共 {len(flat_clues)} 条 clue。",
            "timestamp": _ts(),
        },
        {
            "agent": "analysis_integration",
            "type": "handoff",
            "content": "clue_snapshot 阶段完成，交给统一 QA Agent 检查线索引用和原文摘录。",
            "timestamp": _ts(),
        },
    ]
    return {
        "clue_snapshots": snapshots,
        "events": events,
        "current_agent": "analysis_integration",
    }

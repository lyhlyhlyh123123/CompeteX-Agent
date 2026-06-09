from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.agents.task_schema import default_dimension, dimension_prompt_enum, get_task_schema
from app.services.llm_service import LLMService
from app.tools.context_tools import context_from_chunks


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _fallback_snapshot(source_id: str, chunks: list[dict], state: AgentState) -> dict:
    fallback_dimension = default_dimension(state)
    clues = []
    for index, chunk in enumerate(chunks[:8], start=1):
        text = chunk.get("text", "")
        clues.append({
            "clue_id": f"clue_{source_id}_{index:02d}",
            "dimension": chunk.get("dimension") or fallback_dimension,
            "competitor": chunk.get("competitor") or state["target_product"],
            "summary": text[:220] or "该资料包含可用于后续分析的线索。",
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
    schema = get_task_schema(state)
    chunks = state.get("evidence_chunks", [])
    if not chunks:
        return {
            "clue_snapshots": [],
            "events": [
                {"agent": "analysis_integration", "type": "output", "content": "clue_snapshot 阶段无可 chunk 的 evidence，跳过。", "timestamp": _ts()},
                {"agent": "analysis_integration", "type": "handoff", "content": "clue_snapshot 阶段完成（空）。", "timestamp": _ts()},
            ],
            "current_agent": "analysis_integration",
        }

    grouped: dict[str, list[dict]] = defaultdict(list)
    for chunk in chunks:
        grouped[chunk.get("source_id", "unknown")].append(chunk)

    items_list = list(grouped.items())

    sem = asyncio.Semaphore(5)

    async def _process_one(source_id: str, items: list[dict]) -> tuple[dict, dict]:
        async with sem:
            fallback = _fallback_snapshot(source_id, items, state)
            context = context_from_chunks(items[:12], max_chars_per_item=900)
            system_prompt = f"""你是 CompeteX-Agent 的 Analysis Integration Agent，当前执行 clue_snapshot Map 阶段。
请按 task_schema 从单份资料中抽取局部线索快照，不写报告，不做跨资料结论。

只能输出 JSON：
{{
  "snapshot_id": "",
  "source_id": "",
  "source_type": "",
  "participant_role": "unknown",
  "mentioned_products": [],
  "clues": [
    {{
      "clue_id": "",
      "dimension": "{dimension_prompt_enum(state)}",
      "competitor": "",
      "summary": "只基于原文的线索摘要",
      "evidence_quote": "能支撑该线索的原文短句",
      "sentiment": "positive/negative/neutral",
      "confidence": 0.0,
      "evidence_ids": []
    }}
  ]
}}

规则：
1. dimension 必须来自 task_schema.dimensions。
2. 每条 clue 必须有 evidence_quote 和 evidence_ids。
3. 只抽取原文出现的信息，没有提到就不要编造。
4. 每份资料最多输出 8 条高价值线索。"""
            user_prompt = f"""任务：{state['target_product']} vs {', '.join(state['competitors'])}
行业：{state['industry']}
source_id：{source_id}
task_schema：{schema}
资料分块：
{context}"""
            return await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=4096)

    tasks = [_process_one(sid, items) for sid, items in items_list]
    results = await asyncio.gather(*tasks)

    snapshots: list[dict] = []
    llm_traces = []
    for (source_id, items), (result, trace) in zip(items_list, results):
        snapshot = result if isinstance(result, dict) else _fallback_snapshot(source_id, items, state)
        snapshot.setdefault("source_id", source_id)
        snapshot.setdefault("snapshot_id", f"snapshot_{source_id}")
        fixed_clues = []
        for index, clue in enumerate(snapshot.get("clues", []), start=1):
            if not isinstance(clue, dict):
                continue
            clue.setdefault("clue_id", f"clue_{source_id}_{index:02d}")
            clue.setdefault("dimension", default_dimension(state))
            clue.setdefault("competitor", items[0].get("competitor", state["target_product"]) if items else state["target_product"])
            clue.setdefault("summary", "")
            clue.setdefault("evidence_quote", clue.get("summary", "")[:180])
            clue.setdefault("sentiment", "neutral")
            clue.setdefault("confidence", 0.5)
            clue["evidence_ids"] = [eid for eid in clue.get("evidence_ids", [source_id]) if eid == source_id] or [source_id]
            if not clue.get("summary") or not clue.get("evidence_quote"):
                continue
            fixed_clues.append(clue)
        snapshot["clues"] = fixed_clues
        snapshots.append(snapshot)
        llm_traces.append(trace)

    flat_clues = [clue for snapshot in snapshots for clue in snapshot.get("clues", [])]
    events = [
        {"agent": "analysis_integration", "type": "thought", "content": f"Map 阶段：按 source_id 将 {len(chunks)} 个 chunk 聚合为 {len(grouped)} 份资料。", "timestamp": _ts()},
        *[
            {"agent": "analysis_integration", "type": "tool_call", "content": f"clue_snapshot 抽取 source={snapshot.get('source_id')}，得到 {len(snapshot.get('clues', []))} 条线索。", "timestamp": _ts(), "tool_trace": trace}
            for snapshot, trace in zip(snapshots[-len(llm_traces):], llm_traces)
        ],
        {"agent": "analysis_integration", "type": "output", "content": f"已生成 {len(snapshots)} 份局部线索快照，共 {len(flat_clues)} 条 clue。", "timestamp": _ts()},
        {"agent": "analysis_integration", "type": "handoff", "content": "clue_snapshot 阶段完成，交给统一 QA Agent 检查线索引用和原文摘录。", "timestamp": _ts()},
    ]
    return {"clue_snapshots": snapshots, "events": events, "current_agent": "analysis_integration"}

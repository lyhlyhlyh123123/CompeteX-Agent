from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.agents.task_schema import get_task_schema
from app.services.llm_service import LLMService
from app.tools.context_tools import support_diagnostics


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


async def run(state: AgentState) -> AgentState:
    evidence_by_id = {ev.get("source_id"): ev for ev in state.get("evidences", []) if ev.get("source_id")}
    keyword_map = {dim["name"]: set(dim.get("keywords", [])) for dim in get_task_schema(state).get("dimensions", [])}
    fallback_results = []
    for claim in state.get("claims", []):
        evidences = [evidence_by_id[eid] for eid in claim.get("evidence_ids", []) if eid in evidence_by_id]
        diagnostic = support_diagnostics(claim, evidences, keyword_map=keyword_map)
        fallback_results.append({
            "claim_id": claim.get("claim_id"),
            "verdict": "supported" if diagnostic["supported"] else "unsupported",
            "support_score": diagnostic["support_score"],
            "supporting_quotes": diagnostic.get("supporting_quotes", []),
            "unsupported_parts": [] if diagnostic["supported"] else [claim.get("claim", "")],
            "required_action": "" if diagnostic["supported"] else "收窄结论或补充能直接支撑该结论的 Evidence。",
        })
    fallback = {"verification_results": fallback_results}
    claim_context = [
        {
            "claim_id": claim.get("claim_id"),
            "claim": claim.get("claim"),
            "reasoning": claim.get("reasoning"),
            "evidence_ids": claim.get("evidence_ids", []),
            "evidence_quotes": [
                (evidence_by_id[eid].get("raw_text") or evidence_by_id[eid].get("content_snippet", ""))
                for eid in claim.get("evidence_ids", [])
                if eid in evidence_by_id
            ],
        }
        for claim in state.get("claims", [])
    ]
    system_prompt = """你是 CompeteX-Agent 的 Verifier Agent，负责红队事实核查。
你只判断 Claim 是否被引用 Evidence 支撑，不写新结论。
只能输出 JSON：
{
  "verification_results": [
    {
      "claim_id": "",
      "verdict": "supported/partially_supported/unsupported",
      "support_score": 0.0,
      "supporting_quotes": [],
      "unsupported_parts": [],
      "required_action": ""
    }
  ]
}
规则：
1. 找不到原文支撑就判 unsupported。
2. 只有部分支撑就判 partially_supported，并列出 unsupported_parts。
3. supporting_quotes 必须来自输入 evidence_quotes。"""
    user_prompt = f"""请核查以下 Claim：
{claim_context}"""
    result, trace = await llm.json_chat(system_prompt, user_prompt, fallback=fallback, max_tokens=4096)
    verification_results = result.get("verification_results", fallback_results) if isinstance(result, dict) else fallback_results
    verified_by_id = {item.get("claim_id"): item for item in verification_results if isinstance(item, dict)}
    updated_claims = []
    for claim in state.get("claims", []):
        item = verified_by_id.get(claim.get("claim_id"), {})
        updated = dict(claim)
        verdict = item.get("verdict", "unsupported")
        if verdict == "unsupported":
            updated["confidence"] = min(float(updated.get("confidence", 0.5)), 0.45)
            updated["limitations"] = (updated.get("limitations", "") + " Verifier 未找到充分原文支撑，需人工复核或补充资料。").strip()
        elif verdict == "partially_supported":
            updated["confidence"] = min(float(updated.get("confidence", 0.5)), 0.65)
            updated["limitations"] = (updated.get("limitations", "") + " Verifier 判定为部分支撑，结论需收窄。").strip()
        updated_claims.append(updated)
    events = [
        {
            "agent": "analysis_integration",
            "type": "thought",
            "content": f"Verifier 阶段开始：逐条检查 {len(state.get('claims', []))} 条 Claim 是否被原始 Evidence 支撑。",
            "timestamp": _ts(),
        },
        {
            "agent": "analysis_integration",
            "type": "output",
            "content": f"Verifier 已生成 {len(verification_results)} 条核查结果。LLM={'启用' if trace.get('used_llm') else '降级'}",
            "timestamp": _ts(),
            "tool_trace": trace,
        },
        {
            "agent": "analysis_integration",
            "type": "handoff",
            "content": "claim_verification 阶段完成，交给统一 QA Agent 检查核查结果。",
            "timestamp": _ts(),
        },
    ]
    return {
        "claims": updated_claims,
        "verification_results": verification_results,
        "events": events,
        "current_agent": "analysis_integration",
    }

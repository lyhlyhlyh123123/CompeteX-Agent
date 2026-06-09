from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.agents.task_schema import dimension_prompt_enum, get_task_schema
from app.services.llm_service import LLMService


llm = LLMService()


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _dimension_names(state: AgentState) -> list[str]:
    return [d["name"] for d in get_task_schema(state).get("dimensions", []) if d.get("name")]


def _product_list(state: AgentState) -> list[str]:
    return [state["target_product"], *state.get("competitors", [])]


def _available_dimensions_text(state: AgentState) -> str:
    dims = _dimension_names(state)
    all_schema = get_task_schema(state)
    lines = []
    for d in all_schema.get("dimensions", []):
        name = d.get("name", "")
        if name not in dims:
            continue
        label = d.get("label", name)
        desc = d.get("description", "")
        keywords = ", ".join(d.get("keywords", []))
        lines.append(f"- {name}（{label}）: {desc}  关键词: {keywords}")
    return "\n".join(lines)


_SURVEY_SYSTEM_PROMPT = """你是市场调研数据模拟器。根据给定的产品调研任务，生成逼真的模拟问卷回答数据。

你需要理解调研的任务背景（目标产品、竞品、行业、维度），然后以「模拟的被调查者」身份回答问题。

每个被调查者应有一个隐含的角色身份（如 PM、开发者、运营专员、高管、普通用户等），其回答应与角色一致。

输出 JSON 格式，不要多余文本：
{
  "responses": [
    [
      {"question_id": "q_001", "dimension": "维度名", "question": "问题文本", "answer": "答案文本或答案数组"},
      ...
    ]
  ]
}

要求：
- 每条 `responses` 内层数组 = 一个被调查者的全部回答（5-8 条覆盖不同维度）
- answer 可以是字符串（单选）或字符串数组（多选）
- 同一个调查者的所有回答在逻辑上前后一致（角色、使用习惯、态度等）
- 覆盖各个维度，每个被调查者的回答分布在不同维度上
- 答案不要全正面或全负面，要有真实多样性
- 被调查者是否使用过目标产品或竞品，以及使用偏好，应在回答中体现
- 目标产品和竞品的名称直接使用调研任务中给出的真实名称"""


_INTERVIEW_SYSTEM_PROMPT = """你是市场调研数据模拟器。根据给定的产品调研任务，生成逼真的模拟深度访谈记录。

输出 JSON 格式，不要多余文本：
{
  "interviews": [
    {
      "structured": {
        "summary": "访谈摘要（300字以内）",
        "participant_profile": {
          "role": "受访者角色",
          "current_solution": "目前使用的方案",
          "mentioned_products": ["提到的竞品列表"]
        },
        "dimension_clues": [
          {
            "dimension": "维度名",
            "summary": "该维度的核心发现",
            "evidence_quote": "用户原话引用",
            "sentiment": "positive|negative|neutral",
            "competitor": "all_products",
            "keywords": ["关键词1", "关键词2"]
          }
        ],
        "limitations": "样本局限性说明"
      },
      "transcript": "assistant: 欢迎参加本次访谈...\\nuser: 我觉得...\\nassistant: ...\\nuser: ..."
    }
  ]
}

要求：
- 每位受访者的 dimension_clues 应覆盖 3-5 个维度
- sentiment 必须在 positive/negative/neutral 中选择
- evidence_quote 应是口语化的原话引用
- transcript 应模拟真实对话，包含助理的提问和用户的回答（10-20 轮对话）
- 受访者的角色和使用场景在 structured 和 transcript 中应保持一致
- 目标产品和竞品的名称直接使用调研任务中给出的真实名称"""


async def _generate_survey_batch(
    state: AgentState,
    batch_size: int,
    batch_index: int,
    existing_text: str = "",
) -> list[list[dict]]:
    dims_text = _available_dimensions_text(state)
    products = _product_list(state)
    user_prompt = f"""调研任务：
- 目标产品：{state['target_product']}
- 竞品：{', '.join(state.get('competitors', []))}
- 行业：{state['industry']}
- 分析目标：{state['analysis_goal']}
- 分析模式：{state['analysis_mode']}
- 调研维度：{dims_text}

请生成第 {batch_index + 1} 批，共 {batch_size} 个模拟被调查者的问卷回答。
每个被调查者回答 5-8 题。

{existing_text}"""

    data, meta = await llm.json_chat(
        system_prompt=_SURVEY_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.85,
        max_tokens=8192,
        max_retries=2,
    )
    responses = data.get("responses", [])
    if not isinstance(responses, list):
        return []
    valid = []
    for entry in responses:
        if isinstance(entry, list) and len(entry) >= 3:
            valid.append(entry)
    return valid


async def _generate_interviews(state: AgentState, count: int) -> list[dict]:
    dims_text = _available_dimensions_text(state)
    products = _product_list(state)
    user_prompt = f"""调研任务：
- 目标产品：{state['target_product']}
- 竞品：{', '.join(state.get('competitors', []))}
- 行业：{state['industry']}
- 分析目标：{state['analysis_goal']}
- 分析模式：{state['analysis_mode']}
- 调研维度：{dims_text}

请生成 {count} 个模拟深度访谈记录。"""

    data, meta = await llm.json_chat(
        system_prompt=_INTERVIEW_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.85,
        max_tokens=8192,
        max_retries=2,
    )
    interviews = data.get("interviews", [])
    if not isinstance(interviews, list):
        return []
    return interviews[:count]


async def generate_survey_evidences(state: AgentState, count: int = 50) -> list[dict]:
    dims = _dimension_names(state)
    if not dims:
        return []

    all_responses: list[list[dict]] = []
    batch_size = 10
    tasks = []
    for i in range(0, count, batch_size):
        actual = min(batch_size, count - i)
        if actual <= 0:
            break
        tasks.append(_generate_survey_batch(state, actual, i // batch_size))

    results = await asyncio.gather(*tasks, return_exceptions=True)
    for r in results:
        if isinstance(r, list):
            all_responses.extend(r)

    evs: list[dict] = []
    for idx, respondent in enumerate(all_responses):
        respondent_id = f"sr_{idx + 1:03d}"
        raw_text = json.dumps(respondent, ensure_ascii=False)
        snippet_parts = []
        covered_dims = set()
        for item in respondent:
            if isinstance(item, dict):
                dim = str(item.get("dimension", ""))
                q = str(item.get("question", ""))
                a = str(item.get("answer", ""))
                snippet_parts.append(f"{q}：{a}")
                if dim:
                    covered_dims.add(dim)
        snippet = "；".join(snippet_parts)
        evs.append({
            "source_id": respondent_id,
            "source_type": "survey_response",
            "competitor": "all_products",
            "dimension": "、".join(covered_dims) if covered_dims else dims[0],
            "title": f"模拟问卷答卷：受访者{idx + 1:03d}",
            "publisher": "online_survey",
            "access_time": _ts(),
            "content_snippet": snippet if len(snippet) <= 500 else snippet[:500] + "...",
            "raw_text": raw_text,
            "credibility": "A",
            "collection_method": "online_survey",
            "url": "",
        })
    return evs


async def generate_interview_evidences(state: AgentState, count: int = 3) -> list[dict]:
    dims = _dimension_names(state)
    if not dims:
        return []

    raw_interviews = await _generate_interviews(state, count)
    evs: list[dict] = []
    roles = ["产品经理", "技术负责人", "运营总监", "创始人", "资深用户"]
    for idx, interview in enumerate(raw_interviews):
        if not isinstance(interview, dict):
            continue
        structured = interview.get("structured", {})
        if not isinstance(structured, dict):
            continue
        raw_text = json.dumps(interview, ensure_ascii=False)
        summary = structured.get("summary", "")
        dimension_clues = structured.get("dimension_clues", [])
        covered_dims = set()
        if isinstance(dimension_clues, list):
            for c in dimension_clues:
                if isinstance(c, dict) and c.get("dimension"):
                    covered_dims.add(c["dimension"])
        profile = structured.get("participant_profile", {}) if isinstance(structured.get("participant_profile"), dict) else {}
        role = profile.get("role") or (roles[idx] if idx < len(roles) else "用户")
        evs.append({
            "source_id": f"iv_{idx + 1:03d}",
            "source_type": "ai_interview",
            "competitor": "all_products",
            "dimension": "、".join(covered_dims) if covered_dims else dims[0],
            "title": f"AI 模拟访谈：{role}",
            "publisher": "ai_interview_agent",
            "access_time": _ts(),
            "content_snippet": summary[:300] if summary else f"AI 模拟访谈记录 #{idx + 1}",
            "raw_text": raw_text,
            "credibility": "A",
            "collection_method": "online_ai_interview",
            "url": "",
        })
    return evs


async def augment(state: AgentState) -> list[dict]:
    if not llm.available:
        return []

    existing = state.get("evidences", [])
    has_survey = any(e.get("source_type") == "survey_response" for e in existing)
    has_interview = any(e.get("source_type") == "ai_interview" for e in existing)

    if has_survey and has_interview:
        return []

    new_evs: list[dict] = []

    if not has_survey:
        try:
            survey_evs = await generate_survey_evidences(state, count=50)
            new_evs.extend(survey_evs)
        except Exception:
            pass

    if not has_interview:
        try:
            interview_evs = await generate_interview_evidences(state, count=3)
            new_evs.extend(interview_evs)
        except Exception:
            pass

    return new_evs

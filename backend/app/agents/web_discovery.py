from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone

from app.agents.state import AgentState
from app.config import settings


_BLACKLISTED_DOMAINS: set[str] = {
    "ctripcom.cn",
    "travels.okinawa",
    "proxy.feizhu.com",
    "service.alitrip.com",
    "tongchengir.com",
}

_LOW_QUALITY_KEYWORDS: list[str] = [
    "官网", "官方", "首页", "home", "login", "sign in", "sign up",
    "register", "下载", "download", "app",
]

_PREFERRED_DOMAINS: list[str] = [
    "zhihu.com", "douban.com", "bilibili.com", "baijiahao.baidu.com",
    "toutiao.com", "sohu.com", "sina.com.cn", "163.com", "qq.com",
    "36kr.com", "huxiu.com", "jiemian.com", "thepaper.cn",
    "yicai.com", "caijing.com.cn", "iyiou.com", "geekpark.net",
    "lagou.com", "zhaopin.com", "liepin.com",
    "medium.com", "reddit.com", "news.ycombinator.com",
    "stackoverflow.com", "producthunt.com", "indiehackers.com",
]

_OFFICIAL_DOMAIN_SUFFIXES: set[str] = {
    "github.com", "microsoft.com", "openai.com", "google.com",
    "anthropic.com", "meta.com", "meta.ai", "apple.com",
    "amazon.com", "aws.amazon.com", "alibaba.com", "tencent.com",
    "bytedance.com", "baidu.com", "feishu.cn", "lark.com",
    "notion.com", "notion.so", "cursor.com", "codeium.com",
    "tabnine.com", "replit.com", "gitpod.io", "codesandbox.io",
    "jetbrains.com", "code.visualstudio.com", "slack.com",
    "discord.com", "trello.com", "asana.com", "jira.com",
    "atlassian.com", "figma.com", "canva.com", "zoom.us",
    "teams.microsoft.com", "chatgpt.com", "copilot.microsoft.com",
    "claude.ai", "perplexity.ai", "grok.com",
}


def _ts() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def _has_chinese(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def _tavily_search_sync(query: str, max_results: int) -> list[dict]:
    from tavily import TavilyClient
    if not settings.TAVILY_API_KEY:
        return []
    client = TavilyClient(api_key=settings.TAVILY_API_KEY)
    response = client.search(
        query=query,
        search_depth="advanced",
        max_results=max_results,
        include_raw_content=True,
    )
    results = response.get("results", [])
    return results if isinstance(results, list) else []


async def _search(query: str, max_results: int = 5) -> list[dict]:
    try:
        results = await asyncio.to_thread(_tavily_search_sync, query, max_results)
        return results
    except Exception:
        return []


def _is_low_quality_url(url: str, title: str) -> bool:
    for domain in _BLACKLISTED_DOMAINS:
        if domain in url.lower():
            return True
    for kw in _LOW_QUALITY_KEYWORDS:
        if kw in title.lower():
            return True
    return False


def _is_preferred_url(url: str) -> bool:
    for domain in _PREFERRED_DOMAINS:
        if domain in url.lower():
            return True
    return False


def _score_url_priority(url: str, title: str) -> int:
    url_lower = url.lower()
    title_lower = title.lower()
    score = 0
    for domain in _PREFERRED_DOMAINS:
        if domain in url_lower:
            score += 3
            break
    for suffix in _OFFICIAL_DOMAIN_SUFFIXES:
        if f"://{suffix}" in url_lower or f"://www.{suffix}" in url_lower:
            score -= 2
            break
        if suffix.startswith("code.") or suffix.startswith("teams."):
            if suffix in url_lower:
                score -= 2
                break
    for kw in _LOW_QUALITY_KEYWORDS:
        if kw in title_lower:
            score -= 2
            break
    path_parts = url_lower.rstrip("/").split("/")
    if len(path_parts) >= 4:
        score += 1
    return score


def _is_low_quality_content(text: str) -> bool:
    stripped = re.sub(r"\s+", "", text)
    if len(stripped) < 300:
        return True
    body = text.lower()
    nav_indicators = ["登录", "注册", "搜索", "首页", "热门", "菜单", "footer", "copyright"]
    nav_count = sum(body.count(x) for x in nav_indicators)
    if nav_count > 20 and len(stripped) < 2000:
        return True

    total_chars = len(stripped)
    if total_chars > 0:
        link_chars = len("".join(re.findall(r"\[.*?\]\(.*?\)", text)))
        if link_chars / total_chars > 0.3:
            return True

        chinese_sentence_chars = len("".join(re.findall(r"[^。！？\n]*[。！？]", text)))
        if chinese_sentence_chars / total_chars < 0.1:
            return True

    return False


async def run(state: AgentState) -> AgentState:
    plan = state.get("collection_plan", {})
    if not isinstance(plan, dict):
        plan = {}
    search_tasks = plan.get("search_tasks", [])
    if not isinstance(search_tasks, list) or not search_tasks:
        return {
            "events": [
                {
                    "agent": "information_collection",
                    "type": "skipped",
                    "content": "web_discovery: 没有搜索任务，跳过。",
                    "timestamp": _ts(),
                }
            ],
            "current_agent": "information_collection",
        }

    discovered: list[dict] = []
    for task in search_tasks:
        query = task.get("query", "")
        if not query:
            continue
        results = await _search(query, max_results=4)
        for r in results:
            url = r.get("url", "")
            if not url:
                continue
            title = r.get("title", "")
            snippet = r.get("content", "")
            if not _has_chinese(title) and not _has_chinese(snippet):
                continue
            discovered.append({
                "url": url,
                "title": title,
                "snippet": snippet,
                "raw_content": r.get("raw_content") or "",
                "competitor": task.get("competitor", ""),
                "dimension": task.get("dimension", ""),
            })

    seen: set[str] = set()
    unique: list[dict] = []
    filtered_count = 0
    for item in discovered:
        url = item["url"].rstrip("/")
        if url not in seen:
            seen.add(url)
            if _is_low_quality_url(url, item.get("title", "")):
                filtered_count += 1
                continue
            unique.append(item)

    unique.sort(key=lambda x: _score_url_priority(x["url"], x.get("title", "")), reverse=True)

    if not unique:
        reason = "全部被低质量过滤" if filtered_count > 0 else "无搜索结果"
        return {
            "events": [
                {
                    "agent": "information_collection",
                    "type": "output",
                    "content": f"web_discovery: 未找到有效结果（{reason})，跳过。",
                    "timestamp": _ts(),
                }
            ],
            "current_agent": "information_collection",
        }

    new_evidences: list[dict] = []
    events: list[dict] = []
    success_count = 0
    quality_skipped_count = 0

    for index, item in enumerate(unique):
        url = item["url"]
        raw_content = item.get("raw_content", "")
        markdown = raw_content.strip()
        if not markdown or _is_low_quality_content(markdown):
            quality_skipped_count += 1
            events.append({
                "agent": "information_collection",
                "type": "output",
                "content": f"web_discovery: 跳过无内容或低质量 {url}",
                "timestamp": _ts(),
            })
            continue
        success_count += 1
        source_id = f"wd_{index + 1:03d}"
        new_evidences.append({
            "source_id": source_id,
            "source_type": "web_discovery",
            "competitor": item["competitor"],
            "url": url,
            "title": item["title"],
            "raw_text": markdown,
            "content_snippet": markdown or item["snippet"],
            "dimension": item["dimension"],
            "credibility": "B",
            "collection_method": "web_discovery",
        })
        events.append({
            "agent": "information_collection",
            "type": "tool_call",
            "content": f"web_discovery: 已获取 {url}（{len(markdown)} 字符）",
            "timestamp": _ts(),
            "tool_trace": {
                "tool_name": "tavily",
                "tool": "tavily",
                "url": url,
                "status": "success",
                "char_count": len(markdown),
            },
        })

    if not new_evidences and quality_skipped_count > 0:
        fallback_count = 0
        for item in unique:
            if fallback_count >= 2:
                break
            raw_content = item.get("raw_content", "")
            markdown = raw_content.strip()
            if len(markdown) > 200:
                fallback_count += 1
                source_id = f"wd_{fallback_count:03d}"
                new_evidences.append({
                    "source_id": source_id,
                    "source_type": "web_discovery",
                    "competitor": item["competitor"],
                    "url": item["url"],
                    "title": item["title"],
                    "raw_text": markdown,
                    "content_snippet": markdown or item["snippet"],
                    "dimension": item["dimension"],
                    "credibility": "B",
                    "collection_method": "web_discovery",
                })
                events.append({
                    "agent": "information_collection",
                    "type": "tool_call",
                    "content": f"web_discovery: 保底保留 {item['url']}（{len(markdown)} 字符）",
                    "timestamp": _ts(),
                    "tool_trace": {
                        "tool_name": "tavily",
                        "tool": "tavily",
                        "url": item["url"],
                        "status": "fallback",
                        "char_count": len(markdown),
                    },
                })

    existing = state.get("evidences", [])
    return {
        "evidences": existing + new_evidences,
        "events": [
            {
                "agent": "information_collection",
                "type": "output",
                "content": f"web_discovery: 共搜索 {len(search_tasks)} 组查询，发现 {len(unique)} 个 URL，成功获取 {success_count} 个。",
                "timestamp": _ts(),
            },
            *events,
            {
                "agent": "information_collection",
                "type": "handoff",
                "content": "web_discovery 结果合并到 evidence 池，交给统一 QA Agent 检查。",
                "timestamp": _ts(),
            },
        ],
        "current_agent": "information_collection",
    }

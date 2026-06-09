import json
import re
import time
import asyncio
from typing import Optional

from openai import AsyncOpenAI
from pydantic import BaseModel
from loguru import logger
from app.config import settings


class LLMService:
    def __init__(self):
        self._client: Optional[AsyncOpenAI] = None
        self._default_model: str = settings.ARK_ENDPOINT_ID

    @property
    def client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=settings.ARK_API_KEY,
                base_url=settings.ARK_BASE_URL,
            )
        return self._client

    @property
    def available(self) -> bool:
        return bool(settings.ARK_API_KEY and settings.ARK_ENDPOINT_ID and settings.ARK_BASE_URL)

    async def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        json_mode: bool = False,
    ) -> tuple[str, int, int, float]:
        start = time.time()
        if not self.available:
            raise RuntimeError("LLM is not configured. Set ARK_API_KEY and ARK_ENDPOINT_ID.")
        try:
            request = {
                "model": self._default_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if json_mode:
                request["response_format"] = {"type": "json_object"}
            try:
                response = await self.client.chat.completions.create(**request)
            except Exception:
                if not json_mode:
                    raise
                request.pop("response_format", None)
                response = await self.client.chat.completions.create(**request)
            latency = (time.time() - start) * 1000
            content = response.choices[0].message.content or ""
            usage = response.usage
            token_input = getattr(usage, 'input_tokens', None) or getattr(usage, 'prompt_tokens', 0) if usage else 0
            token_output = getattr(usage, 'output_tokens', None) or getattr(usage, 'completion_tokens', 0) if usage else 0
            logger.debug(f"LLM call: {token_input} in / {token_output} out / {latency:.0f}ms")
            return content, token_input, token_output, latency
        except Exception as e:
            latency = (time.time() - start) * 1000
            logger.error(f"LLM call failed after {latency:.0f}ms: {type(e).__name__}: {e}")
            raise

    async def structured_chat(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: type[BaseModel],
        temperature: float = 0.2,
        max_retries: int = 2,
    ) -> BaseModel:
        for attempt in range(max_retries + 1):
            try:
                content, *_ = await self.chat(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=temperature,
                    json_mode=True,
                )
                parsed = self._safe_json_loads(content)
                return schema.model_validate(parsed)
            except Exception as e:
                logger.warning(f"structured_chat attempt {attempt + 1} failed: {e}")
                if attempt < max_retries:
                    user_prompt += f"\n\n注意：上次输出 JSON 格式错误: {e}，请严格按要求的 JSON 格式输出。"
                else:
                    raise

    def _safe_json_loads(self, text: str) -> dict:
        text = text.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", text, flags=re.S)
            if match:
                return json.loads(match.group(0))
            raise

    async def json_chat(
        self,
        system_prompt: str,
        user_prompt: str,
        fallback: dict | None = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        max_retries: int = 1,
    ) -> tuple[dict, dict]:
        """Call the model and parse JSON. When fallback is None, exceptions propagate."""
        if not self.available:
            if fallback is not None:
                return fallback, {
                    "used_llm": False,
                    "token_input": 0,
                    "token_output": 0,
                    "latency_ms": 0,
                    "error": "LLM not configured",
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                    "raw_output": json.dumps(fallback, ensure_ascii=False),
                }
            raise RuntimeError("LLM not available and no fallback provided")
        attempts = []
        retry_prompt = user_prompt
        for attempt in range(max_retries + 1):
            try:
                content, token_input, token_output, latency_ms = await asyncio.wait_for(
                    self.chat(
                        system_prompt=system_prompt,
                        user_prompt=retry_prompt,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        json_mode=True,
                    ),
                    timeout=settings.LLM_TIMEOUT_SECONDS,
                )
                parsed = self._safe_json_loads(content)
                return parsed, {
                    "used_llm": True,
                    "token_input": token_input,
                    "token_output": token_output,
                    "latency_ms": latency_ms,
                    "error": "",
                    "retry_count": attempt,
                    "attempts": attempts,
                    "system_prompt": system_prompt,
                    "user_prompt": retry_prompt,
                    "raw_output": content,
                }
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
                attempts.append({"attempt": attempt + 1, "error": error})
                logger.warning(f"json_chat attempt {attempt + 1} failed: {error}")
                retry_prompt = (
                    user_prompt
                    + "\n\n上一次调用失败。请只输出合法 JSON，不要 Markdown，不要解释，不要多余文本。"
                )
        error = attempts[-1]["error"] if attempts else "unknown"
        if fallback is None:
            raise RuntimeError(f"json_chat failed after {len(attempts)} attempts: {error}")
        logger.warning(f"json_chat failed after {len(attempts)} attempts, using fallback: {error}")
        return fallback, {
            "used_llm": False,
            "token_input": 0,
            "token_output": 0,
            "latency_ms": 0,
            "error": error,
            "retry_count": max(0, len(attempts) - 1),
            "attempts": attempts,
            "system_prompt": system_prompt,
            "user_prompt": retry_prompt,
            "raw_output": json.dumps(fallback, ensure_ascii=False),
        }

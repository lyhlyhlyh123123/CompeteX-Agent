import json
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from sqlalchemy.orm import Session

from app.db import crud


ToolHandler = Callable[..., Awaitable[dict] | dict]


@dataclass
class ToolSpec:
    name: str
    description: str
    handler: ToolHandler


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolSpec] = {}

    def register(self, name: str, description: str, handler: ToolHandler) -> None:
        self._tools[name] = ToolSpec(name=name, description=description, handler=handler)

    def list_tools(self) -> list[dict]:
        return [{"name": tool.name, "description": tool.description} for tool in self._tools.values()]

    async def call(
        self,
        db: Session,
        *,
        project_id: str,
        task_id: str,
        agent_name: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict:
        if tool_name not in self._tools:
            raise ValueError(f"Tool not registered: {tool_name}")
        started = time.time()
        status = "success"
        output: dict[str, Any] = {}
        error = ""
        try:
            result = self._tools[tool_name].handler(**arguments)
            if hasattr(result, "__await__"):
                result = await result
            output = result if isinstance(result, dict) else {"result": result}
            return output
        except Exception as exc:
            status = "failed"
            error = str(exc)
            output = {"error": error}
            raise
        finally:
            crud.create_tool_call(db, {
                "project_id": project_id,
                "task_id": task_id,
                "agent_name": agent_name,
                "tool_name": tool_name,
                "input_json": json.dumps(arguments, ensure_ascii=False, default=str),
                "output_json": json.dumps(output, ensure_ascii=False, default=str),
                "status": status,
                "latency_ms": (time.time() - started) * 1000,
                "error_message": error,
            })


registry = ToolRegistry()

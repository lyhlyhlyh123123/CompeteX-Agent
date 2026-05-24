from pydantic import BaseModel, Field


class AgentRunSchema(BaseModel):
    id: str = ""
    task_id: str
    agent_name: str
    analysis_mode: str = ""
    input_json: str = ""
    output_json: str = ""
    prompt: str = ""
    status: str = "pending"
    token_input: int = 0
    token_output: int = 0
    latency_ms: float = 0.0
    retry_count: int = 0
    error_message: str = ""
    created_at: str = ""

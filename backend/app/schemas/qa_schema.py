from pydantic import BaseModel, Field


class QAIssue(BaseModel):
    issue_type: str = Field(..., description="unsupported_claim/missing_evidence/schema_incomplete/format_error")
    severity: str = Field(default="medium", description="high/medium/low")
    location: str = ""
    message: str = ""
    target_agent: str = ""
    required_action: str = ""


class QAResult(BaseModel):
    passed: bool = False
    score: float = 0.0
    issues: list[QAIssue] = []
    next_node: str = ""

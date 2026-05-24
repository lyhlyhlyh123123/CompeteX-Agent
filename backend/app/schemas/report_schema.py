from pydantic import BaseModel, Field


class ReportSchema(BaseModel):
    id: str = ""
    task_id: str
    analysis_mode: str
    version: int = 1
    markdown_content: str = ""
    qa_score: float = 0.0
    status: str = "draft"
    created_at: str = ""

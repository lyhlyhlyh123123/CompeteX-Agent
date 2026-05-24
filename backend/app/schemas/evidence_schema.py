from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class SourceRef(BaseModel):
    source_id: str = Field(..., description="证据唯一 ID")
    url: Optional[str] = None
    title: str = ""
    snippet: str = ""
    source_type: str = Field(default="public_web", description="official_website/survey_result/user_interview/uploaded_document")
    credibility: str = Field(default="B", description="S/A/B/C")
    access_time: str = Field(default_factory=lambda: datetime.now().isoformat())
    agent: str = ""
    file_name: Optional[str] = None


class EvidenceSchema(BaseModel):
    source_id: str
    task_id: str
    competitor: str
    dimension: str
    source_type: str
    url: Optional[str] = None
    file_name: Optional[str] = None
    title: str
    publisher: str = ""
    access_time: str = ""
    content_snippet: str
    raw_text_hash: str = ""
    credibility: str = "B"
    collection_method: str = "public_web"
    robots_allowed: bool = True
    requires_login: bool = False

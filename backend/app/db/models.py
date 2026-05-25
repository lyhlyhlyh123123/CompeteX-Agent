import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import Column, String, Text, Integer, Float, Boolean
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def _now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


class ProjectModel(Base):
    __tablename__ = "projects"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    description = Column(Text, default="")
    owner = Column(String, default="Admin User")
    status = Column(String, default="active")
    created_at = Column(String, default=_now)
    updated_at = Column(String, default=_now)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "owner": self.owner,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class TaskModel(Base):
    __tablename__ = "tasks"

    id = Column(String, primary_key=True)
    project_id = Column(String, default="default_project", index=True)
    target_product = Column(String, nullable=False)
    competitors = Column(Text, default="[]")
    industry = Column(String, default="")
    analysis_mode = Column(String, nullable=False)
    analysis_goal = Column(Text, default="")
    analysis_dimensions = Column(Text, default="[]")
    need_survey = Column(Boolean, default=False)
    need_interview = Column(Boolean, default=False)
    language = Column(String, default="zh-CN")
    status = Column(String, default="pending")
    created_at = Column(String, default=_now)
    updated_at = Column(String, default=_now)

    def to_dict(self):
        return {
            "id": self.id,
            "project_id": self.project_id or "default_project",
            "target_product": self.target_product,
            "competitors": json.loads(self.competitors) if self.competitors else [],
            "industry": self.industry,
            "analysis_mode": self.analysis_mode,
            "analysis_goal": self.analysis_goal,
            "analysis_dimensions": json.loads(self.analysis_dimensions) if self.analysis_dimensions else [],
            "need_survey": self.need_survey,
            "need_interview": self.need_interview,
            "language": self.language,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class AgentRunModel(Base):
    __tablename__ = "agent_runs"

    id = Column(String, primary_key=True)
    task_id = Column(String, nullable=False, index=True)
    agent_name = Column(String, nullable=False)
    analysis_mode = Column(String, default="")
    input_json = Column(Text, default="")
    output_json = Column(Text, default="")
    prompt = Column(Text, default="")
    status = Column(String, default="pending")
    token_input = Column(Integer, default=0)
    token_output = Column(Integer, default=0)
    latency_ms = Column(Float, default=0.0)
    retry_count = Column(Integer, default=0)
    error_message = Column(Text, default="")
    created_at = Column(String, default=_now)


class EvidenceModel(Base):
    __tablename__ = "evidences"

    id = Column(String, primary_key=True)
    task_id = Column(String, nullable=False, index=True)
    source_id = Column(String, nullable=False)
    competitor = Column(String, default="")
    dimension = Column(String, default="")
    source_type = Column(String, default="public_web")
    url = Column(Text, default="")
    file_name = Column(String, default="")
    title = Column(String, default="")
    publisher = Column(String, default="")
    access_time = Column(String, default="")
    content_snippet = Column(Text, default="")
    raw_text = Column(Text, default="")
    raw_text_hash = Column(String, default="")
    credibility = Column(String, default="B")
    collection_method = Column(String, default="public_web")
    robots_allowed = Column(Boolean, default=True)
    requires_login = Column(Boolean, default=False)
    created_at = Column(String, default=_now)


class KnowledgeItemModel(Base):
    __tablename__ = "knowledge_items"

    id = Column(String, primary_key=True)
    task_id = Column(String, nullable=False, index=True)
    competitor = Column(String, default="")
    knowledge_type = Column(String, nullable=False)
    content_json = Column(Text, default="{}")
    evidence_ids = Column(Text, default="[]")
    created_at = Column(String, default=_now)


class ClaimModel(Base):
    __tablename__ = "claims"

    id = Column(String, primary_key=True)
    task_id = Column(String, nullable=False, index=True)
    claim_id = Column(String, nullable=False)
    dimension = Column(String, default="")
    claim = Column(Text, default="")
    reasoning = Column(Text, default="")
    competitors_involved = Column(Text, default="[]")
    evidence_ids = Column(Text, default="[]")
    confidence = Column(Float, default=0.0)
    limitations = Column(Text, default="")
    created_at = Column(String, default=_now)


class ReportModel(Base):
    __tablename__ = "reports"

    id = Column(String, primary_key=True)
    task_id = Column(String, nullable=False, index=True)
    analysis_mode = Column(String, default="")
    version = Column(Integer, default=1)
    markdown_content = Column(Text, default="")
    qa_score = Column(Float, default=0.0)
    status = Column(String, default="draft")
    created_at = Column(String, default=_now)


class QAResultModel(Base):
    __tablename__ = "qa_results"

    id = Column(String, primary_key=True)
    task_id = Column(String, nullable=False, index=True)
    report_id = Column(String, default="")
    passed = Column(Boolean, default=False)
    score = Column(Float, default=0.0)
    issues_json = Column(Text, default="[]")
    next_node = Column(String, default="")
    created_at = Column(String, default=_now)


class SurveyResponseModel(Base):
    __tablename__ = "survey_responses"

    id = Column(String, primary_key=True)
    task_id = Column(String, nullable=False, index=True)
    respondent_name = Column(String, default="匿名用户")
    respondent_contact = Column(String, default="")
    answers_json = Column(Text, default="{}")
    source_id = Column(String, default="")
    created_at = Column(String, default=_now)


class InterviewSessionModel(Base):
    __tablename__ = "interview_sessions"

    id = Column(String, primary_key=True)
    task_id = Column(String, nullable=False, index=True)
    interviewee_name = Column(String, default="匿名受访者")
    interviewee_contact = Column(String, default="")
    status = Column(String, default="active")
    source_id = Column(String, default="")
    created_at = Column(String, default=_now)
    updated_at = Column(String, default=_now)


class InterviewMessageModel(Base):
    __tablename__ = "interview_messages"

    id = Column(String, primary_key=True)
    session_id = Column(String, nullable=False, index=True)
    task_id = Column(String, nullable=False, index=True)
    role = Column(String, nullable=False)
    content = Column(Text, default="")
    created_at = Column(String, default=_now)


class ToolCallModel(Base):
    __tablename__ = "tool_calls"

    id = Column(String, primary_key=True)
    project_id = Column(String, default="default_project", index=True)
    task_id = Column(String, nullable=False, index=True)
    agent_name = Column(String, default="")
    tool_name = Column(String, nullable=False)
    input_json = Column(Text, default="{}")
    output_json = Column(Text, default="{}")
    status = Column(String, default="success")
    latency_ms = Column(Float, default=0.0)
    error_message = Column(Text, default="")
    created_at = Column(String, default=_now)


class AgentMessageModel(Base):
    __tablename__ = "agent_messages"

    id = Column(String, primary_key=True)
    project_id = Column(String, default="default_project", index=True)
    task_id = Column(String, nullable=False, index=True)
    from_agent = Column(String, nullable=False)
    to_agent = Column(String, default="")
    message_type = Column(String, default="handoff")
    payload_json = Column(Text, default="{}")
    created_at = Column(String, default=_now)

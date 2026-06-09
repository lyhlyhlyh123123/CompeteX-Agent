import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, desc, delete
from sqlalchemy.orm import Session

from app.db.models import (
    ProjectModel,
    TaskModel,
    AgentRunModel,
    EvidenceModel,
    KnowledgeItemModel,
    ClaimModel,
    ReportModel,
    QAResultModel,
    SurveyResponseModel,
    InterviewSessionModel,
    InterviewMessageModel,
    ToolCallModel,
    AgentMessageModel,
)


def _uid():
    return uuid.uuid4().hex[:12]


def _now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def create_project(db: Session, data: dict) -> ProjectModel:
    project = ProjectModel(
        id=data.get("id", _uid()),
        name=data["name"],
        description=data.get("description", ""),
        owner=data.get("owner", "Admin User"),
        status=data.get("status", "active"),
        created_at=_now(),
        updated_at=_now(),
    )
    db.add(project)
    db.flush()
    return project


def get_project(db: Session, project_id: str) -> ProjectModel | None:
    return db.get(ProjectModel, project_id)


def get_or_create_default_project(db: Session) -> ProjectModel:
    project = get_project(db, "default_project")
    if project:
        return project
    return create_project(db, {
        "id": "default_project",
        "name": "默认竞品分析项目",
        "description": "系统自动创建的默认项目，用于兼容历史分析任务。",
    })


def list_projects(db: Session) -> list[ProjectModel]:
    return list(db.execute(select(ProjectModel).order_by(desc(ProjectModel.created_at))).scalars().all())


def create_task(db: Session, data: dict) -> TaskModel:
    project_id = data.get("project_id") or "default_project"
    if not get_project(db, project_id):
        get_or_create_default_project(db)
        project_id = "default_project"
    task = TaskModel(
        id=data["id"],
        project_id=project_id,
        target_product=data["target_product"],
        competitors=json.dumps(data.get("competitors", []), ensure_ascii=False),
        industry=data.get("industry", ""),
        analysis_mode=data["analysis_mode"],
        analysis_goal=data.get("analysis_goal", ""),
        analysis_dimensions=json.dumps(data.get("analysis_dimensions", []), ensure_ascii=False),
        need_survey=data.get("need_survey", False),
        need_interview=data.get("need_interview", False),
        language=data.get("language", "zh-CN"),
        status="pending",
        created_at=_now(),
        updated_at=_now(),
    )
    db.add(task)
    db.flush()
    return task


def get_task(db: Session, task_id: str) -> TaskModel | None:
    return db.get(TaskModel, task_id)


def list_tasks(db: Session) -> list[TaskModel]:
    return list(db.execute(select(TaskModel).order_by(desc(TaskModel.created_at))).scalars().all())


def list_project_tasks(db: Session, project_id: str) -> list[TaskModel]:
    return list(
        db.execute(
            select(TaskModel).where(TaskModel.project_id == project_id).order_by(desc(TaskModel.created_at))
        ).scalars().all()
    )


def update_task_status(db: Session, task_id: str, status: str) -> None:
    task = get_task(db, task_id)
    if task:
        task.status = status
        task.updated_at = _now()
        db.flush()


def create_agent_run(db: Session, data: dict) -> AgentRunModel:
    run = AgentRunModel(
        id=_uid(),
        task_id=data["task_id"],
        agent_name=data["agent_name"],
        analysis_mode=data.get("analysis_mode", ""),
        input_json=data.get("input_json", ""),
        output_json=data.get("output_json", ""),
        prompt=data.get("prompt", ""),
        status=data.get("status", "pending"),
        token_input=data.get("token_input", 0),
        token_output=data.get("token_output", 0),
        latency_ms=data.get("latency_ms", 0.0),
        retry_count=data.get("retry_count", 0),
        error_message=data.get("error_message", ""),
    )
    db.add(run)
    db.flush()
    return run


def create_tool_call(db: Session, data: dict) -> ToolCallModel:
    call = ToolCallModel(
        id=_uid(),
        project_id=data.get("project_id", "default_project"),
        task_id=data["task_id"],
        agent_name=data.get("agent_name", ""),
        tool_name=data["tool_name"],
        input_json=data.get("input_json", "{}"),
        output_json=data.get("output_json", "{}"),
        status=data.get("status", "success"),
        latency_ms=data.get("latency_ms", 0.0),
        error_message=data.get("error_message", ""),
    )
    db.add(call)
    db.flush()
    return call


def list_tool_calls(db: Session, task_id: str) -> list[ToolCallModel]:
    return list(
        db.execute(
            select(ToolCallModel).where(ToolCallModel.task_id == task_id).order_by(ToolCallModel.created_at)
        ).scalars().all()
    )


def create_agent_message(db: Session, data: dict) -> AgentMessageModel:
    message = AgentMessageModel(
        id=_uid(),
        project_id=data.get("project_id", "default_project"),
        task_id=data["task_id"],
        from_agent=data["from_agent"],
        to_agent=data.get("to_agent", ""),
        message_type=data.get("message_type", "handoff"),
        payload_json=json.dumps(data.get("payload", {}), ensure_ascii=False),
    )
    db.add(message)
    db.flush()
    return message


def list_agent_messages(db: Session, task_id: str) -> list[AgentMessageModel]:
    return list(
        db.execute(
            select(AgentMessageModel).where(AgentMessageModel.task_id == task_id).order_by(AgentMessageModel.created_at)
        ).scalars().all()
    )


def list_agent_runs(db: Session, task_id: str) -> list[AgentRunModel]:
    return list(
        db.execute(
            select(AgentRunModel).where(AgentRunModel.task_id == task_id).order_by(AgentRunModel.id)
        ).scalars().all()
    )


def create_evidence(db: Session, data: dict) -> EvidenceModel:
    ev = EvidenceModel(
        id=_uid(),
        task_id=data["task_id"],
        source_id=data.get("source_id", _uid()),
        competitor=data.get("competitor", ""),
        dimension=data.get("dimension", ""),
        source_type=data.get("source_type", "public_web"),
        url=data.get("url", ""),
        file_name=data.get("file_name", ""),
        title=data.get("title", ""),
        publisher=data.get("publisher", ""),
        access_time=data.get("access_time", _now()),
        content_snippet=data.get("content_snippet", "").replace("\x00", ""),
        raw_text=(data.get("raw_text", "") or "").replace("\x00", ""),
        raw_text_hash=data.get("raw_text_hash", ""),
        credibility=data.get("credibility", "B"),
        collection_method=data.get("collection_method", "public_web"),
        robots_allowed=data.get("robots_allowed", True),
        requires_login=data.get("requires_login", False),
    )
    db.add(ev)
    db.flush()
    return ev


def list_evidences(db: Session, task_id: str) -> list[EvidenceModel]:
    return list(
        db.execute(
            select(EvidenceModel).where(EvidenceModel.task_id == task_id).order_by(EvidenceModel.created_at)
        ).scalars().all()
    )


def create_knowledge_item(db: Session, data: dict) -> KnowledgeItemModel:
    item = KnowledgeItemModel(
        id=_uid(),
        task_id=data["task_id"],
        competitor=data.get("competitor", ""),
        knowledge_type=data["knowledge_type"],
        content_json=json.dumps(data.get("content", {}), ensure_ascii=False),
        evidence_ids=json.dumps(data.get("evidence_ids", []), ensure_ascii=False),
    )
    db.add(item)
    db.flush()
    return item


def list_knowledge_items(db: Session, task_id: str) -> list[KnowledgeItemModel]:
    return list(
        db.execute(
            select(KnowledgeItemModel).where(KnowledgeItemModel.task_id == task_id).order_by(KnowledgeItemModel.created_at)
        ).scalars().all()
    )


def create_claim(db: Session, data: dict) -> ClaimModel:
    claim = ClaimModel(
        id=_uid(),
        task_id=data["task_id"],
        claim_id=data.get("claim_id", _uid()),
        dimension=data.get("dimension", ""),
        claim=data.get("claim", ""),
        reasoning=data.get("reasoning", ""),
        competitors_involved=json.dumps(data.get("competitors_involved", []), ensure_ascii=False),
        evidence_ids=json.dumps(data.get("evidence_ids", []), ensure_ascii=False),
        confidence=data.get("confidence", 0.0),
        limitations=data.get("limitations", ""),
    )
    db.add(claim)
    db.flush()
    return claim


def list_claims(db: Session, task_id: str) -> list[ClaimModel]:
    return list(
        db.execute(
            select(ClaimModel).where(ClaimModel.task_id == task_id).order_by(ClaimModel.created_at)
        ).scalars().all()
    )


def create_report(db: Session, data: dict) -> ReportModel:
    report = ReportModel(
        id=_uid(),
        task_id=data["task_id"],
        analysis_mode=data.get("analysis_mode", ""),
        version=data.get("version", 1),
        markdown_content=data.get("markdown_content", ""),
        qa_score=data.get("qa_score", 0.0),
        status=data.get("status", "draft"),
    )
    db.add(report)
    db.flush()
    return report


def get_latest_report(db: Session, task_id: str) -> ReportModel | None:
    return db.execute(
        select(ReportModel).where(ReportModel.task_id == task_id).order_by(desc(ReportModel.version)).limit(1)
    ).scalar_one_or_none()


def update_report_status(db: Session, task_id: str, status: str) -> None:
    report = get_latest_report(db, task_id)
    if report:
        report.status = status

def next_report_version(db: Session, task_id: str) -> int:
    latest = get_latest_report(db, task_id)
    return (latest.version + 1) if latest else 1


def create_qa_result(db: Session, data: dict) -> QAResultModel:
    comparison = data.get("comparison", {})
    if not isinstance(comparison, dict):
        comparison = {}
    if data.get("stage"):
        comparison = {
            **comparison,
            "stage": data.get("stage", ""),
            "target_stage": data.get("target_stage", ""),
        }
    issues_payload = {
        "issues": data.get("issues", []),
        "comparison": comparison,
    }
    qa = QAResultModel(
        id=_uid(),
        task_id=data["task_id"],
        report_id=data.get("report_id", ""),
        passed=data.get("passed", False),
        score=data.get("score", 0.0),
        issues_json=json.dumps(issues_payload, ensure_ascii=False),
        next_node=data.get("next_node", ""),
    )
    db.add(qa)
    db.flush()
    return qa


def get_latest_qa_result(db: Session, task_id: str) -> QAResultModel | None:
    return db.execute(
        select(QAResultModel).where(QAResultModel.task_id == task_id).order_by(desc(QAResultModel.created_at)).limit(1)
    ).scalar_one_or_none()


def list_qa_results(db: Session, task_id: str) -> list[QAResultModel]:
    return list(
        db.execute(
            select(QAResultModel).where(QAResultModel.task_id == task_id).order_by(QAResultModel.created_at)
        ).scalars().all()
    )


def create_survey_response(db: Session, data: dict) -> SurveyResponseModel:
    response = SurveyResponseModel(
        id=data.get("id", _uid()),
        task_id=data["task_id"],
        respondent_name=data.get("respondent_name", "匿名用户") or "匿名用户",
        respondent_contact=data.get("respondent_contact", ""),
        answers_json=json.dumps(data.get("answers", {}), ensure_ascii=False),
        source_id=data.get("source_id", ""),
    )
    db.add(response)
    db.flush()
    return response


def list_survey_responses(db: Session, task_id: str) -> list[SurveyResponseModel]:
    return list(
        db.execute(
            select(SurveyResponseModel).where(SurveyResponseModel.task_id == task_id).order_by(SurveyResponseModel.created_at)
        ).scalars().all()
    )


def create_interview_session(db: Session, data: dict) -> InterviewSessionModel:
    session = InterviewSessionModel(
        id=data.get("id", _uid()),
        task_id=data["task_id"],
        interviewee_name=data.get("interviewee_name", "匿名受访者") or "匿名受访者",
        interviewee_contact=data.get("interviewee_contact", ""),
        status=data.get("status", "active"),
        source_id=data.get("source_id", ""),
        updated_at=_now(),
    )
    db.add(session)
    db.flush()
    return session


def get_interview_session(db: Session, session_id: str) -> InterviewSessionModel | None:
    return db.get(InterviewSessionModel, session_id)


def list_interview_sessions(db: Session, task_id: str) -> list[InterviewSessionModel]:
    return list(
        db.execute(
            select(InterviewSessionModel).where(InterviewSessionModel.task_id == task_id).order_by(InterviewSessionModel.created_at)
        ).scalars().all()
    )


def update_interview_session(db: Session, session_id: str, **values) -> None:
    session = get_interview_session(db, session_id)
    if session:
        for key, value in values.items():
            setattr(session, key, value)
        session.updated_at = _now()
        db.flush()


def create_interview_message(db: Session, data: dict) -> InterviewMessageModel:
    message = InterviewMessageModel(
        id=data.get("id", _uid()),
        session_id=data["session_id"],
        task_id=data["task_id"],
        role=data["role"],
        content=data.get("content", ""),
    )
    db.add(message)
    db.flush()
    return message


def list_interview_messages(db: Session, session_id: str) -> list[InterviewMessageModel]:
    return list(
        db.execute(
            select(InterviewMessageModel).where(InterviewMessageModel.session_id == session_id).order_by(InterviewMessageModel.created_at)
        ).scalars().all()
    )


def mark_sources_updated(db: Session, task_id: str) -> None:
    """Keep historical outputs, but mark that new evidence is waiting for user-confirmed analysis."""
    update_task_status(db, task_id, "waiting_upload")


def delete_task(db: Session, task_id: str) -> bool:
    task = get_task(db, task_id)
    if not task:
        return False
    for model in [AgentRunModel, EvidenceModel, KnowledgeItemModel, ClaimModel, ReportModel, QAResultModel, SurveyResponseModel, InterviewSessionModel, InterviewMessageModel, ToolCallModel, AgentMessageModel]:
        db.execute(delete(model).where(model.task_id == task_id))
    db.delete(task)
    db.flush()
    return True


def delete_project(db: Session, project_id: str) -> bool:
    project = get_project(db, project_id)
    if not project or project_id == "default_project":
        return False
    tasks = list_project_tasks(db, project_id)
    for task in tasks:
        delete_task(db, task.id)
    db.delete(project)
    db.flush()
    return True

import operator
from typing import Annotated, TypedDict


class AgentState(TypedDict):
    task_id: str
    analysis_mode: str  # product_manager / founder

    target_product: str
    competitors: list[str]
    industry: str
    analysis_goal: str
    need_survey: bool
    need_interview: bool
    input_mode: str
    source_urls: list[str]
    manual_urls: list[dict]

    collection_plan: dict
    survey_questions: list[dict]
    interview_guide: list[dict]
    survey_qa_result: dict
    interview_qa_result: dict
    uploaded_documents: list[dict]
    evidences: list[dict]
    knowledge_base: dict
    claims: list[dict]
    report: str
    qa_result: dict
    qa_history: list[dict]
    schema_issues: list[dict]

    current_agent: str
    iterations: int
    max_iterations: int
    survey_iterations: int
    interview_iterations: int
    events: Annotated[list[dict], operator.add]
    status: str
    error: str

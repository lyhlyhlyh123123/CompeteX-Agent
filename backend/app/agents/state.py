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
    uploaded_documents: list[dict]
    evidences: list[dict]
    evidence_chunks: list[dict]
    clue_snapshots: list[dict]
    dimension_summaries: dict
    knowledge_base: dict
    claims: list[dict]
    swot: dict | None
    comparison_matrix: dict | None
    verification_results: list[dict]
    report: str
    qa_result: dict
    qa_history: list[dict]
    stage_qa_result: dict
    stage_qa_history: list[dict]
    qa_target: str
    current_stage: str
    workflow_plan: dict
    workflow_runtime: dict
    schema_issues: list[dict]

    current_agent: str
    iterations: int
    max_iterations: int
    survey_iterations: int
    interview_iterations: int
    events: Annotated[list[dict], operator.add]
    status: str
    error: str

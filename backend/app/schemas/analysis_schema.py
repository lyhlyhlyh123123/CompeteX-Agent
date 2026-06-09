from typing import Optional
from pydantic import BaseModel


class Claim(BaseModel):
    claim_id: str
    dimension: str = ""
    claim: str
    reasoning: str = ""
    competitors_involved: list[str] = []
    evidence_ids: list[str] = []
    confidence: float = 0.0
    limitations: str = ""


class SWOTItem(BaseModel):
    point: str
    evidence_ids: list[str] = []


class SWOT(BaseModel):
    strengths: list[SWOTItem] = []
    weaknesses: list[SWOTItem] = []
    opportunities: list[SWOTItem] = []
    threats: list[SWOTItem] = []


class ComparisonMatrixRow(BaseModel):
    dimension: str
    values: dict = {}
    evidence_ids: list[str] = []


class ComparisonMatrix(BaseModel):
    matrix_type: str = "dynamic_comparison_matrix"
    dimensions: list[str] = []
    rows: list[ComparisonMatrixRow] = []


class Recommendation(BaseModel):
    recommendation_id: str
    title: str
    description: str = ""
    related_dimension: str = ""
    priority: str = "medium"
    expected_value: str = ""
    supporting_claim_ids: list[str] = []
    evidence_ids: list[str] = []


class DynamicAnalysisOutput(BaseModel):
    claims: list[Claim] = []
    comparison_matrix: Optional[ComparisonMatrix] = None
    recommendations: list[Recommendation] = []
    swot: Optional[SWOT] = None


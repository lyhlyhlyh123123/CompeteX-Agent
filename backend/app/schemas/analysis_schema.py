from typing import Optional
from pydantic import BaseModel, Field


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
    matrix_type: str = "feature_gap_matrix"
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


class ProductManagerOutput(BaseModel):
    feature_gap_matrix: Optional[ComparisonMatrix] = None
    pricing_comparison: list[Claim] = []
    user_pain_points: list[Claim] = []
    priority_suggestions: list[Recommendation] = []
    roadmap_suggestions: list[str] = []
    swot: Optional[SWOT] = None


class FounderOutput(BaseModel):
    market_opportunity: list[Claim] = []
    positioning_matrix: Optional[ComparisonMatrix] = None
    business_model_comparison: list[Claim] = []
    target_segment: list[Claim] = []
    go_to_market_suggestions: list[str] = []
    mvp_suggestions: list[str] = []
    swot: Optional[SWOT] = None

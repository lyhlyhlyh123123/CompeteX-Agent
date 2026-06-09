from pydantic import BaseModel


class CompetitorProfile(BaseModel):
    competitor: str
    positioning: str = ""
    core_value_proposition: str = ""
    target_market: str = ""
    evidence_ids: list[str] = []


class DimensionStructuredItem(BaseModel):
    slot: str
    value: str | list | dict = "unknown"
    evidence_ids: list[str] = []


class DimensionCompetitorInsight(BaseModel):
    competitor: str
    insight: str = ""
    evidence_ids: list[str] = []


class DimensionKnowledge(BaseModel):
    dimension: str
    label: str = ""
    description: str = ""
    summary: str = ""
    competitor_insights: list[DimensionCompetitorInsight] = []
    structured_items: list[DimensionStructuredItem] = []
    evidence_ids: list[str] = []
    limitations: str = ""


class KnowledgeBase(BaseModel):
    adaptive_schema: dict = {}
    competitor_profiles: list[CompetitorProfile] = []
    dimension_knowledge: list[DimensionKnowledge] = []


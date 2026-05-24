from typing import Optional
from pydantic import BaseModel, Field


class CompetitorProfile(BaseModel):
    competitor: str
    company: str = ""
    positioning: str = ""
    core_value_proposition: str = ""
    main_scenarios: list[str] = []
    target_market: str = ""
    evidence_ids: list[str] = []


class OfferingItem(BaseModel):
    name: str
    description: str = ""
    attributes: dict = {}
    evidence_ids: list[str] = []


class OfferingCategory(BaseModel):
    category: str
    items: list[OfferingItem] = []


class OfferingStructure(BaseModel):
    competitor: str
    offering_structure: list[OfferingCategory] = []


class PricingTier(BaseModel):
    plan_or_product: str
    price: str = "unknown"
    currency: str = "USD"
    billing_or_unit: str = "monthly"
    target_user: str = ""
    included_value: list[str] = []
    limitations: list[str] = []
    evidence_ids: list[str] = []
    access_time: str = ""


class PricingModel(BaseModel):
    competitor: str
    pricing_model: list[PricingTier] = []


class TargetUserPersona(BaseModel):
    persona_name: str
    demographic_or_role: str = ""
    needs: list[str] = []
    pain_points: list[str] = []
    usage_scenarios: list[str] = []
    decision_factors: list[str] = []
    evidence_ids: list[str] = []


class TargetUser(BaseModel):
    competitor: str
    target_users: list[TargetUserPersona] = []


class ChannelItem(BaseModel):
    channel_type: str
    channel_name: str
    role: str = ""
    strengths: list[str] = []
    weaknesses: list[str] = []
    evidence_ids: list[str] = []


class Channel(BaseModel):
    competitor: str
    channels: list[ChannelItem] = []


class UserVoiceItem(BaseModel):
    voice_id: str
    sentiment: str = "neutral"
    topic: str = ""
    summary: str = ""
    frequency: str = "medium"
    source_type: str = ""
    evidence_ids: list[str] = []


class UserVoice(BaseModel):
    competitor: str
    user_voices: list[UserVoiceItem] = []


class KnowledgeBase(BaseModel):
    competitor_profiles: list[CompetitorProfile] = []
    offering_structures: list[OfferingStructure] = []
    pricing_models: list[PricingModel] = []
    target_users: list[TargetUser] = []
    channels: list[Channel] = []
    user_voices: list[UserVoice] = []

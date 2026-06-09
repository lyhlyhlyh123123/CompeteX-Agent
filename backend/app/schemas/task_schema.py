from enum import Enum

from pydantic import BaseModel, Field


class AnalysisMode(str, Enum):
    product_manager = "product_manager"
    founder = "founder"


class TaskStatus(str, Enum):
    pending = "pending"
    running = "running"
    waiting_upload = "waiting_upload"
    analyzing = "analyzing"
    completed = "completed"
    failed = "failed"
    warning = "warning"
    pending_review = "pending_review"
    rejected = "rejected"


class InputMode(str, Enum):
    name_only = "name_only"
    name_with_urls = "name_with_urls"
    url_only = "url_only"


class ManualSource(BaseModel):
    competitor: str = ""
    source_type: str = "uploaded_reference"
    url: str
    note: str = ""


class TaskCreate(BaseModel):
    project_id: str = "default_project"
    target_product: str = Field(..., description="目标产品或项目名称")
    competitors: list[str] = Field(..., description="竞品或替代方案列表")
    industry: str = Field(..., description="行业")
    analysis_mode: AnalysisMode = Field(..., description="分析模式")
    analysis_goal: str = Field("", description="调研需求和分析目标")
    need_survey: bool = True
    need_interview: bool = True
    language: str = "zh-CN"
    input_mode: InputMode = InputMode.name_only
    source_urls: list[str] = Field(default_factory=list, description="预留字段：公开资料 URL")
    manual_urls: list[ManualSource] = Field(default_factory=list, description="预留字段：手动来源")


class TaskSchema(BaseModel):
    id: str
    project_id: str = "default_project"
    target_product: str
    competitors: list[str]
    industry: str
    analysis_mode: AnalysisMode
    analysis_goal: str
    analysis_dimensions: list[str] = []
    need_survey: bool = True
    need_interview: bool = True
    language: str = "zh-CN"
    status: TaskStatus = TaskStatus.pending
    created_at: str = ""
    updated_at: str = ""


class TaskResponse(BaseModel):
    id: str
    project_id: str = "default_project"
    target_product: str
    competitors: list[str]
    industry: str
    analysis_mode: AnalysisMode
    status: TaskStatus
    created_at: str

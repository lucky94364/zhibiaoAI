"""S08 requests keep scope explicit; partial recheck is reserved for S09."""
from pydantic import Field, model_validator
from app.schemas.core import StrictModel

class VerifyRequest(StrictModel):
    requirement_ids: list[str] = Field(min_length=1)
    expected_input_revision: int = Field(ge=1)
    recheck_requirement_ids: list[str] | None = None

    @model_validator(mode='after')
    def scope_unique(self):
        if any(not x for x in self.requirement_ids):raise ValueError('要求ID不能为空')
        if 'recheck_requirement_ids' in self.model_fields_set and self.recheck_requirement_ids is None:raise ValueError('省略未使用的重检范围，不允许显式null')
        if len(set(self.requirement_ids))!=len(self.requirement_ids):raise ValueError('重复要求')
        if self.recheck_requirement_ids is not None and (not set(self.recheck_requirement_ids)<=set(self.requirement_ids) or len(set(self.recheck_requirement_ids))!=len(self.recheck_requirement_ids)):raise ValueError('重检范围须为不重复的报告子集')
        return self


class CheckMatrix(StrictModel):
    project_id: str
    input_revision: int
    verification_job_id: str | None
    snapshot_id: str | None
    items: list[dict]
    coverage: dict
    has_stale: bool
    is_simulated: bool

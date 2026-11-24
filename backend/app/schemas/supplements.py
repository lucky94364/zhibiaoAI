"""S09 file references, never upload bytes or human certification claims."""
from pydantic import Field,model_validator
from typing import Literal
from app.schemas.core import StrictModel

class SupplementRequest(StrictModel):
    operation: Literal['add','replace']
    new_file_ids:list[str]=Field(min_length=1)
    target_file_id:str|None=None
    expected_input_revision:int=Field(ge=1)
    reason:str=Field(min_length=1)

    @model_validator(mode='after')
    def valid_target(self):
        if len(set(self.new_file_ids))!=len(self.new_file_ids):raise ValueError('新文件不能重复')
        if self.operation=='replace' and (not self.target_file_id or len(self.new_file_ids)!=1):raise ValueError('替换一个逻辑文件须有一个目标和一个新版本；混合补材使用独立操作')
        if self.operation=='add' and self.target_file_id is not None:raise ValueError('新增操作没有替换目标')
        return self

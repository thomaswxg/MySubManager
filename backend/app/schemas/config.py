from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class ConvertRequest(BaseModel):
    target_format: str = Field(..., pattern=r"^(clash|singbox|uri)$")
    node_ids: Optional[List[int]] = None
    group_id: Optional[int] = None
    subscription_id: Optional[int] = None
    include_disabled: bool = False
    group_name: str = Field(default="Proxy", min_length=1, max_length=64)


class ConvertResponse(BaseModel):
    target_format: str
    filename: str
    content_type: str
    node_count: int
    content: str
    warnings: List[str] = Field(default_factory=list)


class FormatInfo(BaseModel):
    id: str
    name: str
    extension: str
    content_type: str
    supported_protocols: List[str]
    description: str

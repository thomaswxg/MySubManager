from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class NodeOut(BaseModel):
    id: int
    subscription_id: int
    subscription_name: Optional[str] = None
    user_id: int
    name: str
    server: str
    port: int
    protocol: str
    region: str
    enabled: bool
    latency: Optional[float] = None
    status: str
    last_error: Optional[str] = None
    last_tested_at: Optional[datetime] = None
    group_ids: List[int] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class NodeDetailOut(NodeOut):
    params: Dict[str, Any] = Field(default_factory=dict)
    credentials_masked: Dict[str, str] = Field(default_factory=dict)


class NodeUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    region: Optional[str] = Field(default=None, min_length=1, max_length=64)
    enabled: Optional[bool] = None


class NodeBatchAction(BaseModel):
    node_ids: List[int] = Field(..., min_length=1, max_length=500)
    action: str = Field(..., pattern=r"^(enable|disable|delete|add_to_group)$")
    group_id: Optional[int] = None


class NodeTestRequest(BaseModel):
    mode: str = Field(default="tcp", pattern=r"^(tcp|proxy|auto)$")
    target_url: Optional[str] = Field(default=None, max_length=512)
    timeout: Optional[float] = Field(default=None, ge=0.5, le=30.0)


class NodeBatchTestRequest(BaseModel):
    node_ids: List[int] = Field(..., min_length=1, max_length=100)
    mode: str = Field(default="tcp", pattern=r"^(tcp|proxy|auto)$")
    target_url: Optional[str] = Field(default=None, max_length=512)
    timeout: Optional[float] = Field(default=None, ge=0.5, le=30.0)
    concurrency: Optional[int] = Field(default=None, ge=1, le=20)


class NodeTestOut(BaseModel):
    id: int
    node_id: int
    test_type: str
    target_url: Optional[str] = None
    latency: Optional[float] = None
    status: str
    error_message: Optional[str] = None
    tested_at: datetime

    model_config = {"from_attributes": True}

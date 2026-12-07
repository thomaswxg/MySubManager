from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class SubscriptionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    url: str = Field(..., min_length=8, max_length=2048)
    update_interval: int = Field(default=1440, ge=0, le=43200)
    auto_update: bool = True
    enabled: bool = True


class SubscriptionUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    url: Optional[str] = Field(default=None, min_length=8, max_length=2048)
    update_interval: Optional[int] = Field(default=None, ge=0, le=43200)
    auto_update: Optional[bool] = None
    enabled: Optional[bool] = None


class SubscriptionUsageOut(BaseModel):
    id: Optional[int] = None
    subscription_id: int
    upload_bytes: Optional[int] = None
    download_bytes: Optional[int] = None
    total_bytes: Optional[int] = None
    remaining_bytes: Optional[int] = None
    expire_at: Optional[datetime] = None
    source: str = "none"
    has_data: bool = False
    display_text: str = "暂无数据"
    recorded_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class UpdateTaskOut(BaseModel):
    id: int
    subscription_id: int
    subscription_name: Optional[str] = None
    trigger_type: str
    status: str
    detected_format: Optional[str] = None
    nodes_total: int
    nodes_added: int
    nodes_updated: int
    error_message: Optional[str] = None
    started_at: datetime
    finished_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class SubscriptionOut(BaseModel):
    id: int
    user_id: int
    name: str
    url_masked: str
    status: str
    update_interval: int
    auto_update: bool
    enabled: bool
    node_count: int
    last_error: Optional[str] = None
    last_updated_at: Optional[datetime] = None
    next_update_at: Optional[datetime] = None
    retry_count: int
    created_at: datetime
    updated_at: datetime
    usage: Optional[SubscriptionUsageOut] = None

    model_config = {"from_attributes": True}


class SubscriptionRefreshResponse(BaseModel):
    subscription: SubscriptionOut
    task: UpdateTaskOut
    warnings: List[str] = Field(default_factory=list)

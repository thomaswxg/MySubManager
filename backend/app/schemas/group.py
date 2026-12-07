from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from app.schemas.node import NodeOut


class GroupCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=512)


class GroupUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=512)


class GroupNodesAssign(BaseModel):
    node_ids: Optional[List[int]] = None
    node_id: Optional[int] = None

    def resolved_node_ids(self) -> List[int]:
        ids: List[int] = []
        if self.node_ids:
            ids.extend(self.node_ids)
        if self.node_id is not None:
            ids.append(self.node_id)
        # Preserve order while deduplicating
        return list(dict.fromkeys(ids))


class GroupOut(BaseModel):
    id: int
    user_id: int
    name: str
    description: Optional[str] = None
    node_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class GroupDetailOut(GroupOut):
    nodes: List[NodeOut] = Field(default_factory=list)

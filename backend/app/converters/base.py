from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Set

from app.parsers.base import UnifiedNode


@dataclass
class ConvertResult:
    target_format: str
    filename: str
    content_type: str
    content: str
    node_count: int
    warnings: List[str] = field(default_factory=list)


def unique_node_name(raw_name: str, seen: Set[str]) -> str:
    """Ensure unique proxy/outbound names across exported configs."""
    base = (raw_name or "node").strip() or "node"
    if base not in seen:
        seen.add(base)
        return base
    idx = 2
    while f"{base} ({idx})" in seen:
        idx += 1
    candidate = f"{base} ({idx})"
    seen.add(candidate)
    return candidate


class BaseConverter(ABC):
    target_format: str = ""
    filename: str = ""
    content_type: str = "text/plain"

    @abstractmethod
    def convert(self, nodes: List[UnifiedNode], group_name: str = "Proxy") -> ConvertResult:
        """Convert unified nodes into the target configuration format and validate syntax."""

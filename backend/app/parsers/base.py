from __future__ import annotations

import hashlib
import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

SUPPORTED_PROTOCOLS = {"vmess", "vless", "trojan", "ss", "socks5"}

_REGION_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("HK", re.compile(r"(🇭🇰|香港|\bHK\b|Hong\s*Kong)", re.IGNORECASE)),
    ("TW", re.compile(r"(🇹🇼|台湾|台北|\bTW\b|Taiwan|Taipei)", re.IGNORECASE)),
    ("JP", re.compile(r"(🇯🇵|日本|东京|大阪|\bJP\b|Japan|Tokyo|Osaka)", re.IGNORECASE)),
    ("SG", re.compile(r"(🇸🇬|新加坡|狮城|\bSG\b|Singapore)", re.IGNORECASE)),
    ("KR", re.compile(r"(🇰🇷|韩国|首尔|\bKR\b|Korea|Seoul)", re.IGNORECASE)),
    ("US", re.compile(r"(🇺🇸|美国|洛杉矶|硅谷|西雅图|纽约|\bUS\b|USA|United\s*States|America)", re.IGNORECASE)),
    ("UK", re.compile(r"(🇬🇧|英国|伦敦|\bUK\b|\bGB\b|United\s*Kingdom|London|Britain)", re.IGNORECASE)),
    ("DE", re.compile(r"(🇩🇪|德国|法兰克福|\bDE\b|Germany|Frankfurt)", re.IGNORECASE)),
    ("FR", re.compile(r"(🇫🇷|法国|巴黎|\bFR\b|France|Paris)", re.IGNORECASE)),
    ("NL", re.compile(r"(🇳🇱|荷兰|阿姆斯特丹|\bNL\b|Netherlands|Amsterdam)", re.IGNORECASE)),
    ("CA", re.compile(r"(🇨🇦|加拿大|多伦多|温哥华|\bCA\b|Canada|Toronto|Vancouver)", re.IGNORECASE)),
    ("AU", re.compile(r"(🇦🇺|澳大利亚|悉尼|\bAU\b|Australia|Sydney)", re.IGNORECASE)),
    ("IN", re.compile(r"(🇮🇳|印度|孟买|\bIN\b|India|Mumbai)", re.IGNORECASE)),
    ("RU", re.compile(r"(🇷🇺|俄罗斯|莫斯科|\bRU\b|Russia|Moscow)", re.IGNORECASE)),
]


def infer_region(name: str) -> str:
    """Infer region code from a node's display name."""
    if not name:
        return "Unknown"
    for code, pattern in _REGION_PATTERNS:
        if pattern.search(name):
            return code
    return "Unknown"


@dataclass
class UnifiedNode:
    name: str
    server: str
    port: int
    protocol: str
    region: str = "Unknown"
    credentials: Dict[str, Any] = field(default_factory=dict)
    params: Dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if not self.name or not str(self.name).strip():
            self.name = f"{self.protocol}-{self.server}:{self.port}"
        self.name = str(self.name).strip()[:255]
        self.server = str(self.server).strip()
        if not self.server:
            raise ValueError("Node server address is empty")
        try:
            self.port = int(self.port)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid port for node {self.name}") from exc
        if not (1 <= self.port <= 65535):
            raise ValueError(f"Port out of range (1-65535) for node {self.name}")
        self.protocol = str(self.protocol).strip().lower()
        if self.protocol == "shadowsocks":
            self.protocol = "ss"
        elif self.protocol == "socks":
            self.protocol = "socks5"
        if self.protocol not in SUPPORTED_PROTOCOLS:
            raise ValueError(f"Unsupported protocol: {self.protocol}")
        if not self.region or self.region == "Unknown":
            self.region = infer_region(self.name)

    def fingerprint(self) -> str:
        """Compute a deterministic fingerprint for deduplicating and updating nodes."""
        payload = {
            "protocol": self.protocol,
            "server": self.server.lower(),
            "port": self.port,
            "credentials": self.credentials,
            "transport": self.params.get("transport", "tcp"),
            "ws_path": self.params.get("ws_path", ""),
            "grpc_service_name": self.params.get("grpc_service_name", ""),
        }
        serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@dataclass
class ParseResult:
    format_name: str
    nodes: List[UnifiedNode] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class BaseParser(ABC):
    format_name: str = "unknown"

    @abstractmethod
    def can_parse(self, content: str) -> bool:
        """Return True if this parser handles the given subscription content."""

    @abstractmethod
    def parse(self, content: str) -> ParseResult:
        """Parse subscription content into UnifiedNode objects."""

from __future__ import annotations

import json
from typing import Any, Dict, List

from app.core.security import CryptoManager
from app.database.models import Node
from app.parsers.base import BaseParser, ParseResult, UnifiedNode
from app.parsers.clash_parser import ClashParser
from app.parsers.singbox_parser import SingboxParser
from app.parsers.v2ray_parser import V2RayParser


class ParserService:
    def __init__(self) -> None:
        self._parsers: List[BaseParser] = [
            ClashParser(),
            SingboxParser(),
            V2RayParser(),
        ]

    def detect_and_parse(self, content: str) -> ParseResult:
        text = (content or "").strip()
        if not text:
            raise ValueError("Subscription content is empty")

        for parser in self._parsers:
            if parser.can_parse(text):
                return parser.parse(text)

        raise ValueError("Unrecognized subscription format (supported: Clash YAML, sing-box JSON, V2Ray Base64/links)")

    @staticmethod
    def node_to_unified(node: Node, crypto: CryptoManager) -> UnifiedNode:
        credentials: Dict[str, Any] = {}
        if node.credentials_encrypted:
            raw = crypto.decrypt(node.credentials_encrypted)
            credentials = json.loads(raw) if raw else {}
        params: Dict[str, Any] = {}
        if node.params_json:
            params = json.loads(node.params_json)
        return UnifiedNode(
            name=node.name,
            server=node.server,
            port=node.port,
            protocol=node.protocol,
            region=node.region,
            credentials=credentials,
            params=params,
        )

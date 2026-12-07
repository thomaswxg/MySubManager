from __future__ import annotations

from typing import List, Optional

from sqlalchemy.orm import Session

from app.converters.base import ConvertResult
from app.converters.clash_converter import ClashConverter
from app.converters.singbox_converter import SingboxConverter
from app.converters.uri_converter import UriConverter
from app.core.security import CryptoManager
from app.database.models import Node, NodeGroup, NodeGroupItem, Subscription, User
from app.schemas.config import ConvertRequest, FormatInfo
from app.services.parser_service import ParserService


class ConvertService:
    def __init__(self, crypto: Optional[CryptoManager] = None) -> None:
        self.crypto = crypto or CryptoManager()
        self._converters = {
            "clash": ClashConverter(),
            "singbox": SingboxConverter(),
            "uri": UriConverter(),
        }

    def list_formats(self) -> List[FormatInfo]:
        return [
            FormatInfo(
                id="clash",
                name="Clash / Clash.Meta YAML",
                extension=".yaml",
                content_type="application/x-yaml",
                supported_protocols=["ss", "vmess", "vless", "trojan", "socks5"],
                description="生成标准 Clash / Mihomo YAML 配置文件，包含策略组与自动测速组。",
            ),
            FormatInfo(
                id="singbox",
                name="sing-box JSON",
                extension=".json",
                content_type="application/json",
                supported_protocols=["ss", "vmess", "vless", "trojan", "socks5"],
                description="生成 sing-box 标准 JSON 配置文件，包含 selector 与 urltest 出站组。",
            ),
            FormatInfo(
                id="uri",
                name="V2Ray Base64 / Share Links",
                extension=".txt",
                content_type="text/plain; charset=utf-8",
                supported_protocols=["ss", "vmess", "vless", "trojan", "socks5"],
                description="生成标准 Base64 编码的节点分享链接集合（兼容 v2rayN / Shadowrocket）。",
            ),
        ]

    def convert(self, db: Session, user: User, req: ConvertRequest) -> ConvertResult:
        converter = self._converters.get(req.target_format)
        if converter is None:
            raise ValueError(f"Unsupported target format: {req.target_format}")

        q = db.query(Node)
        if user.role != "admin":
            q = q.filter(Node.user_id == user.id)

        if req.group_id is not None:
            group = db.query(NodeGroup).filter(NodeGroup.id == req.group_id).first()
            if not group or (user.role != "admin" and group.user_id != user.id):
                raise PermissionError("Node group not found or access denied")
            q = q.join(NodeGroupItem, NodeGroupItem.node_id == Node.id).filter(NodeGroupItem.group_id == group.id)

        if req.subscription_id is not None:
            sub = db.query(Subscription).filter(Subscription.id == req.subscription_id).first()
            if not sub or (user.role != "admin" and sub.user_id != user.id):
                raise PermissionError("Subscription not found or access denied")
            q = q.filter(Node.subscription_id == sub.id)

        if req.node_ids:
            q = q.filter(Node.id.in_(req.node_ids))

        if not req.include_disabled:
            q = q.filter(Node.enabled.is_(True))

        db_nodes = q.order_by(Node.id.asc()).all()
        if not db_nodes:
            raise ValueError("No matching enabled nodes found for conversion")

        unified_nodes = [ParserService.node_to_unified(n, self.crypto) for n in db_nodes]
        return converter.convert(unified_nodes, group_name=req.group_name)

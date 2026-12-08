from __future__ import annotations

import base64
import json
from typing import List, Optional, Set
from urllib.parse import quote, urlencode

from app.converters.base import BaseConverter, ConvertResult, unique_node_name
from app.parsers.base import UnifiedNode


class UriConverter(BaseConverter):
    """Export UnifiedNodes as a Base64-encoded V2Ray/Shadowrocket share-link bundle."""

    target_format = "uri"
    filename = "mysub-uri.txt"
    content_type = "text/plain; charset=utf-8"

    def node_to_uri(self, node: UnifiedNode, name: Optional[str] = None) -> str:
        """Render a single share link without wrapping it in Base64."""
        return self._node_to_uri(node, name or node.name)

    def convert(self, nodes: List[UnifiedNode], group_name: str = "Proxy") -> ConvertResult:
        if not nodes:
            raise ValueError("No nodes available for URI subscription generation")

        lines: List[str] = []
        seen_names: Set[str] = set()
        warnings: List[str] = []

        for node in nodes:
            name = unique_node_name(node.name, seen_names)
            try:
                lines.append(self._node_to_uri(node, name))
            except ValueError as exc:
                warnings.append(f"Skipped node '{node.name}': {exc}")

        if not lines:
            raise ValueError("No convertible nodes for URI subscription")

        raw_bundle = "\n".join(lines)
        encoded = base64.b64encode(raw_bundle.encode("utf-8")).decode("ascii")

        return ConvertResult(
            target_format=self.target_format,
            filename=self.filename,
            content_type=self.content_type,
            content=encoded,
            node_count=len(lines),
            warnings=warnings,
        )

    def _node_to_uri(self, node: UnifiedNode, name: str) -> str:
        p = node.params or {}
        c = node.credentials or {}
        frag = quote(name, safe="")
        host = f"[{node.server}]" if ":" in node.server and not node.server.startswith("[") else node.server

        if node.protocol == "vmess":
            payload = {
                "v": "2",
                "ps": name,
                "add": node.server,
                "port": str(node.port),
                "id": c.get("uuid", ""),
                "aid": str(c.get("alter_id", 0)),
                "scy": c.get("cipher", "auto"),
                "net": p.get("transport", "tcp"),
                "type": "none",
                "host": p.get("ws_host", ""),
                "path": p.get("grpc_service_name") if p.get("transport") == "grpc" else p.get("ws_path", "/"),
                "tls": "tls" if p.get("tls") else "",
                "sni": p.get("sni", ""),
                "fp": p.get("fingerprint", ""),
            }
            if p.get("alpn"):
                payload["alpn"] = ",".join(p["alpn"])
            raw_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            return "vmess://" + base64.b64encode(raw_json.encode("utf-8")).decode("ascii")

        if node.protocol == "vless":
            query: dict[str, str] = {
                "encryption": p.get("encryption", "none"),
                "type": p.get("transport", "tcp"),
            }
            if p.get("reality"):
                query["security"] = "reality"
                query["pbk"] = p["reality"].get("public_key", "")
                if p["reality"].get("short_id"):
                    query["sid"] = p["reality"]["short_id"]
            elif p.get("tls"):
                query["security"] = "tls"
            else:
                query["security"] = "none"

            if p.get("sni"):
                query["sni"] = p["sni"]
            if p.get("fingerprint"):
                query["fp"] = p["fingerprint"]
            if p.get("flow"):
                query["flow"] = p["flow"]
            if p.get("alpn"):
                query["alpn"] = ",".join(p["alpn"])
            if p.get("insecure"):
                query["allowInsecure"] = "1"
            if query["type"] == "ws":
                query["path"] = p.get("ws_path", "/")
                if p.get("ws_host"):
                    query["host"] = p["ws_host"]
            elif query["type"] == "grpc" and p.get("grpc_service_name"):
                query["serviceName"] = p["grpc_service_name"]

            uuid_val = quote(str(c.get("uuid", "")), safe="")
            return f"vless://{uuid_val}@{host}:{node.port}?{urlencode(query)}#{frag}"

        if node.protocol == "trojan":
            query = {"type": p.get("transport", "tcp")}
            if p.get("sni"):
                query["sni"] = p["sni"]
            if p.get("fingerprint"):
                query["fp"] = p["fingerprint"]
            if p.get("alpn"):
                query["alpn"] = ",".join(p["alpn"])
            if p.get("insecure"):
                query["allowInsecure"] = "1"
            if query["type"] == "ws":
                query["path"] = p.get("ws_path", "/")
                if p.get("ws_host"):
                    query["host"] = p["ws_host"]
            elif query["type"] == "grpc" and p.get("grpc_service_name"):
                query["serviceName"] = p["grpc_service_name"]
            pwd = quote(str(c.get("password", "")), safe="")
            return f"trojan://{pwd}@{host}:{node.port}?{urlencode(query)}#{frag}"

        if node.protocol == "ss":
            userinfo = f"{c.get('method', 'aes-256-gcm')}:{c.get('password', '')}"
            b64_user = base64.urlsafe_b64encode(userinfo.encode("utf-8")).decode("ascii").rstrip("=")
            return f"ss://{b64_user}@{host}:{node.port}#{frag}"

        if node.protocol == "socks5":
            user = c.get("username", "")
            pwd = c.get("password", "")
            auth = f"{quote(user, safe='')}:{quote(pwd, safe='')}@" if (user or pwd) else ""
            return f"socks5://{auth}{host}:{node.port}#{frag}"

        raise ValueError(f"Unsupported protocol '{node.protocol}'")

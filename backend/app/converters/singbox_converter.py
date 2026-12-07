from __future__ import annotations

import json
from typing import Any, Dict, List, Set

from app.converters.base import BaseConverter, ConvertResult, unique_node_name
from app.parsers.base import UnifiedNode


class SingboxConverter(BaseConverter):
    target_format = "singbox"
    filename = "mysub-singbox.json"
    content_type = "application/json"

    def convert(self, nodes: List[UnifiedNode], group_name: str = "Proxy") -> ConvertResult:
        if not nodes:
            raise ValueError("No nodes available for sing-box configuration generation")

        node_outbounds: List[Dict[str, Any]] = []
        tags: List[str] = []
        seen_names: Set[str] = {"direct", "block", "dns-out", group_name, "auto"}
        warnings: List[str] = []

        for node in nodes:
            tag = unique_node_name(node.name, seen_names)
            try:
                outbound, node_warnings = self._node_to_singbox(node, tag)
                node_outbounds.append(outbound)
                tags.append(tag)
                warnings.extend(node_warnings)
            except ValueError as exc:
                warnings.append(f"Skipped node '{node.name}': {exc}")

        if not node_outbounds:
            raise ValueError("No convertible nodes for sing-box configuration")

        outbounds: List[Dict[str, Any]] = [
            {
                "type": "selector",
                "tag": group_name,
                "outbounds": ["auto", *tags, "direct"],
                "default": "auto",
            },
            {
                "type": "urltest",
                "tag": "auto",
                "outbounds": tags,
                "url": "https://www.gstatic.com/generate_204",
                "interval": "5m",
                "tolerance": 50,
            },
            *node_outbounds,
            {"type": "direct", "tag": "direct"},
            {"type": "block", "tag": "block"},
        ]

        config: Dict[str, Any] = {
            "log": {"level": "info", "timestamp": True},
            "inbounds": [
                {
                    "type": "mixed",
                    "tag": "mixed-in",
                    "listen": "127.0.0.1",
                    "listen_port": 7890,
                }
            ],
            "outbounds": outbounds,
            "route": {
                "final": group_name,
            },
        }

        rendered = json.dumps(config, indent=2, ensure_ascii=False)
        self._validate_json(rendered)

        return ConvertResult(
            target_format=self.target_format,
            filename=self.filename,
            content_type=self.content_type,
            content=rendered,
            node_count=len(node_outbounds),
            warnings=warnings,
        )

    def _node_to_singbox(self, node: UnifiedNode, tag: str) -> tuple[Dict[str, Any], List[str]]:
        warnings: List[str] = []
        p = node.params or {}
        c = node.credentials or {}

        outbound: Dict[str, Any] = {
            "tag": tag,
            "server": node.server,
            "server_port": int(node.port),
        }

        if node.protocol == "ss":
            outbound["type"] = "shadowsocks"
            outbound["method"] = c.get("method", "aes-256-gcm")
            outbound["password"] = c.get("password", "")
            if p.get("plugin"):
                outbound["plugin"] = p["plugin"]
                if isinstance(p.get("plugin_opts"), str):
                    outbound["plugin_opts"] = p["plugin_opts"]
                elif p.get("plugin_opts"):
                    warnings.append(f"Node '{tag}': dict plugin_opts converted to string may need verification")
                    outbound["plugin_opts"] = ";".join(f"{k}={v}" for k, v in p["plugin_opts"].items())
        elif node.protocol == "vmess":
            outbound["type"] = "vmess"
            outbound["uuid"] = c.get("uuid", "")
            outbound["alter_id"] = int(c.get("alter_id", 0) or 0)
            outbound["security"] = c.get("cipher", "auto")
        elif node.protocol == "vless":
            outbound["type"] = "vless"
            outbound["uuid"] = c.get("uuid", "")
            if p.get("flow"):
                outbound["flow"] = p["flow"]
        elif node.protocol == "trojan":
            outbound["type"] = "trojan"
            outbound["password"] = c.get("password", "")
        elif node.protocol == "socks5":
            outbound["type"] = "socks"
            outbound["version"] = "5"
            if c.get("username"):
                outbound["username"] = c["username"]
            if c.get("password"):
                outbound["password"] = c["password"]
        else:
            raise ValueError(f"Unsupported protocol '{node.protocol}'")

        if p.get("tls") or node.protocol == "trojan":
            tls_obj: Dict[str, Any] = {
                "enabled": True,
                "insecure": bool(p.get("insecure", False)),
            }
            if p.get("sni"):
                tls_obj["server_name"] = p["sni"]
            if p.get("alpn"):
                tls_obj["alpn"] = p["alpn"]
            if p.get("fingerprint"):
                tls_obj["utls"] = {"enabled": True, "fingerprint": p["fingerprint"]}
            if p.get("reality"):
                reality = p["reality"]
                tls_obj["reality"] = {
                    "enabled": True,
                    "public_key": reality.get("public_key", ""),
                    "short_id": reality.get("short_id", ""),
                }
            outbound["tls"] = tls_obj

        transport = str(p.get("transport") or "tcp").lower()
        if transport and transport != "tcp":
            if transport == "ws":
                ws_obj: Dict[str, Any] = {
                    "type": "ws",
                    "path": p.get("ws_path") or "/",
                }
                if p.get("ws_host"):
                    ws_obj["headers"] = {"Host": p["ws_host"]}
                outbound["transport"] = ws_obj
            elif transport == "grpc":
                outbound["transport"] = {
                    "type": "grpc",
                    "service_name": p.get("grpc_service_name") or "",
                }
            elif transport in {"http", "h2"}:
                outbound["transport"] = {
                    "type": "http",
                    "path": p.get("h2_path") or "/",
                    "host": p.get("h2_host") or ([] if not p.get("ws_host") else [p["ws_host"]]),
                }
            else:
                warnings.append(f"Node '{tag}': unsupported transport '{transport}' omitted")

        return outbound, warnings

    @staticmethod
    def _validate_json(rendered: str) -> None:
        parsed = json.loads(rendered)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("outbounds"), list):
            raise ValueError("Generated sing-box JSON missing valid outbounds list")

from __future__ import annotations

import json
from typing import Any, Dict, List

from app.parsers.base import BaseParser, ParseResult, UnifiedNode

_META_TYPES = {"direct", "block", "dns", "selector", "urltest"}


class SingboxParser(BaseParser):
    format_name = "singbox_json"

    def can_parse(self, content: str) -> bool:
        stripped = (content or "").lstrip()
        if not stripped.startswith("{"):
            return False
        try:
            data = json.loads(content)
            return isinstance(data, dict) and isinstance(data.get("outbounds"), list)
        except Exception:
            return False

    def parse(self, content: str) -> ParseResult:
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ValueError("Invalid sing-box JSON syntax") from exc

        if not isinstance(data, dict) or not isinstance(data.get("outbounds"), list):
            raise ValueError("sing-box JSON does not contain a valid 'outbounds' list")

        nodes: List[UnifiedNode] = []
        warnings: List[str] = []

        for idx, ob in enumerate(data["outbounds"], start=1):
            if not isinstance(ob, dict):
                continue
            ob_type = str(ob.get("type") or "").strip().lower()
            if ob_type in _META_TYPES or not ob_type:
                continue

            name = str(ob.get("tag") or f"singbox-node-{idx}").strip()
            try:
                node = self._convert_outbound(ob_type, name, ob)
                node.validate()
                nodes.append(node)
            except ValueError as exc:
                warnings.append(f"Skipped outbound '{name}': {exc}")

        if not nodes:
            raise ValueError("No valid proxy outbounds found in sing-box JSON")

        return ParseResult(format_name=self.format_name, nodes=nodes, warnings=warnings)

    def _convert_outbound(self, ob_type: str, name: str, ob: Dict[str, Any]) -> UnifiedNode:
        server = ob.get("server") or ""
        port = ob.get("server_port")
        tls_cfg = ob.get("tls") if isinstance(ob.get("tls"), dict) else {}
        transport_cfg = ob.get("transport") if isinstance(ob.get("transport"), dict) else {}

        params: Dict[str, Any] = {
            "tls": bool(tls_cfg.get("enabled", False)),
            "sni": tls_cfg.get("server_name") or "",
            "insecure": bool(tls_cfg.get("insecure", False)),
            "alpn": tls_cfg.get("alpn") or [],
            "udp": ob.get("network") != "tcp",
            "transport": str(transport_cfg.get("type") or "tcp").lower(),
        }
        utls = tls_cfg.get("utls")
        if isinstance(utls, dict) and utls.get("enabled"):
            params["fingerprint"] = utls.get("fingerprint", "")
        reality = tls_cfg.get("reality")
        if isinstance(reality, dict) and reality.get("enabled"):
            params["reality"] = {
                "public_key": reality.get("public_key", ""),
                "short_id": reality.get("short_id", ""),
            }

        if params["transport"] == "ws":
            params["ws_path"] = transport_cfg.get("path", "/")
            headers = transport_cfg.get("headers") or {}
            if isinstance(headers, dict):
                params["ws_host"] = headers.get("Host") or headers.get("host") or ""
        elif params["transport"] == "grpc":
            params["grpc_service_name"] = transport_cfg.get("service_name", "")

        credentials: Dict[str, Any] = {}
        protocol = ob_type
        if ob_type == "shadowsocks":
            protocol = "ss"
            if not ob.get("method") or not ob.get("password"):
                raise ValueError("Missing shadowsocks method or password")
            credentials = {"method": str(ob["method"]), "password": str(ob["password"])}
            if ob.get("plugin"):
                params["plugin"] = ob.get("plugin")
                params["plugin_opts"] = ob.get("plugin_opts") or ""
        elif ob_type == "vmess":
            if not ob.get("uuid"):
                raise ValueError("Missing vmess uuid")
            credentials = {
                "uuid": str(ob["uuid"]),
                "alter_id": int(ob.get("alter_id", 0) or 0),
                "cipher": str(ob.get("security") or "auto"),
            }
        elif ob_type == "vless":
            if not ob.get("uuid"):
                raise ValueError("Missing vless uuid")
            credentials = {"uuid": str(ob["uuid"])}
            if ob.get("flow"):
                params["flow"] = str(ob["flow"])
        elif ob_type == "trojan":
            if not ob.get("password"):
                raise ValueError("Missing trojan password")
            credentials = {"password": str(ob["password"])}
            params["tls"] = True
        elif ob_type == "socks":
            protocol = "socks5"
            if ob.get("username"):
                credentials["username"] = str(ob["username"])
            if ob.get("password"):
                credentials["password"] = str(ob["password"])
        else:
            raise ValueError(f"Unsupported sing-box outbound type: {ob_type}")

        return UnifiedNode(
            name=name,
            server=str(server),
            port=port,
            protocol=protocol,
            credentials=credentials,
            params=params,
        )

from __future__ import annotations

from typing import Any, Dict, List

import yaml

from app.parsers.base import BaseParser, ParseResult, UnifiedNode


class ClashParser(BaseParser):
    format_name = "clash_yaml"

    def can_parse(self, content: str) -> bool:
        stripped = (content or "").lstrip()
        if not stripped or stripped.startswith("{"):
            return False
        if "proxies:" not in content:
            return False
        try:
            data = yaml.safe_load(content)
            return isinstance(data, dict) and isinstance(data.get("proxies"), list)
        except Exception:
            return False

    def parse(self, content: str) -> ParseResult:
        try:
            data = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            raise ValueError("Invalid Clash YAML syntax") from exc

        if not isinstance(data, dict) or not isinstance(data.get("proxies"), list):
            raise ValueError("Clash YAML does not contain a valid 'proxies' list")

        nodes: List[UnifiedNode] = []
        warnings: List[str] = []

        for idx, raw_proxy in enumerate(data["proxies"], start=1):
            if not isinstance(raw_proxy, dict):
                warnings.append(f"Skipped non-object proxy entry #{idx}")
                continue
            proxy_type = str(raw_proxy.get("type", "")).strip().lower()
            name = str(raw_proxy.get("name") or f"clash-node-{idx}").strip()
            server = raw_proxy.get("server")
            port = raw_proxy.get("port")

            try:
                node = self._convert_proxy(proxy_type, name, server, port, raw_proxy)
                node.validate()
                nodes.append(node)
            except ValueError as exc:
                warnings.append(f"Skipped proxy '{name}': {exc}")

        if not nodes:
            raise ValueError("No valid proxy nodes found in Clash YAML")

        return ParseResult(format_name=self.format_name, nodes=nodes, warnings=warnings)

    def _convert_proxy(
        self,
        proxy_type: str,
        name: str,
        server: Any,
        port: Any,
        raw: Dict[str, Any],
    ) -> UnifiedNode:
        credentials: Dict[str, Any] = {}
        params: Dict[str, Any] = {
            "udp": bool(raw.get("udp", True)),
            "tls": bool(raw.get("tls", False)),
            "insecure": bool(raw.get("skip-cert-verify", False)),
            "sni": raw.get("sni") or raw.get("servername") or "",
            "alpn": raw.get("alpn") or [],
            "fingerprint": raw.get("client-fingerprint") or raw.get("fingerprint") or "",
            "transport": str(raw.get("network") or "tcp").lower(),
        }

        if raw.get("ws-opts") and isinstance(raw["ws-opts"], dict):
            ws_opts = raw["ws-opts"]
            params["ws_path"] = ws_opts.get("path", "/")
            headers = ws_opts.get("headers") or {}
            if isinstance(headers, dict):
                params["ws_host"] = headers.get("Host") or headers.get("host") or ""
        if raw.get("grpc-opts") and isinstance(raw["grpc-opts"], dict):
            params["grpc_service_name"] = raw["grpc-opts"].get("grpc-service-name", "")
        if raw.get("h2-opts") and isinstance(raw["h2-opts"], dict):
            params["h2_path"] = raw["h2-opts"].get("path", "/")
            params["h2_host"] = raw["h2-opts"].get("host", [])
        if raw.get("reality-opts") and isinstance(raw["reality-opts"], dict):
            params["reality"] = {
                "public_key": raw["reality-opts"].get("public-key", ""),
                "short_id": raw["reality-opts"].get("short-id", ""),
            }
            params["tls"] = True

        if proxy_type == "ss":
            password = raw.get("password")
            cipher = raw.get("cipher")
            if not password or not cipher:
                raise ValueError("Missing Shadowsocks cipher or password")
            credentials = {"method": str(cipher), "password": str(password)}
            if raw.get("plugin"):
                params["plugin"] = raw.get("plugin")
                params["plugin_opts"] = raw.get("plugin-opts") or {}
        elif proxy_type == "vmess":
            uuid_val = raw.get("uuid")
            if not uuid_val:
                raise ValueError("Missing VMess uuid")
            credentials = {
                "uuid": str(uuid_val),
                "alter_id": int(raw.get("alterId", 0) or 0),
                "cipher": str(raw.get("cipher") or "auto"),
            }
        elif proxy_type == "vless":
            uuid_val = raw.get("uuid")
            if not uuid_val:
                raise ValueError("Missing VLESS uuid")
            credentials = {"uuid": str(uuid_val)}
            if raw.get("flow"):
                params["flow"] = str(raw["flow"])
        elif proxy_type == "trojan":
            password = raw.get("password")
            if not password:
                raise ValueError("Missing Trojan password")
            credentials = {"password": str(password)}
            params["tls"] = True
        elif proxy_type == "socks5":
            if raw.get("username"):
                credentials["username"] = str(raw["username"])
            if raw.get("password"):
                credentials["password"] = str(raw["password"])
        else:
            raise ValueError(f"Unsupported Clash proxy type: {proxy_type or 'unknown'}")

        return UnifiedNode(
            name=name,
            server=str(server or ""),
            port=port,
            protocol=proxy_type,
            credentials=credentials,
            params=params,
        )

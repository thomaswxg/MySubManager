from __future__ import annotations

from typing import Any, Dict, List, Set

import yaml

from app.converters.base import BaseConverter, ConvertResult, unique_node_name
from app.parsers.base import UnifiedNode


class ClashConverter(BaseConverter):
    target_format = "clash"
    filename = "mysub-clash.yaml"
    content_type = "application/x-yaml"

    def convert(self, nodes: List[UnifiedNode], group_name: str = "Proxy") -> ConvertResult:
        if not nodes:
            raise ValueError("No nodes available for Clash configuration generation")

        proxies: List[Dict[str, Any]] = []
        proxy_names: List[str] = []
        seen_names: Set[str] = set()
        warnings: List[str] = []

        for node in nodes:
            name = unique_node_name(node.name, seen_names)
            try:
                proxy_dict, node_warnings = self._node_to_clash(node, name)
                proxies.append(proxy_dict)
                proxy_names.append(name)
                warnings.extend(node_warnings)
            except ValueError as exc:
                warnings.append(f"Skipped node '{node.name}': {exc}")

        if not proxies:
            raise ValueError("No convertible nodes for Clash configuration")

        config: Dict[str, Any] = {
            "mixed-port": 7890,
            "allow-lan": False,
            "mode": "rule",
            "log-level": "info",
            "external-controller": "127.0.0.1:9090",
            "proxies": proxies,
            "proxy-groups": [
                {
                    "name": group_name,
                    "type": "select",
                    "proxies": ["Auto-Best", *proxy_names],
                },
                {
                    "name": "Auto-Best",
                    "type": "url-test",
                    "proxies": proxy_names,
                    "url": "https://www.gstatic.com/generate_204",
                    "interval": 300,
                },
            ],
            "rules": [
                f"MATCH,{group_name}",
            ],
        }

        rendered = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
        self._validate_yaml(rendered)

        return ConvertResult(
            target_format=self.target_format,
            filename=self.filename,
            content_type=self.content_type,
            content=rendered,
            node_count=len(proxies),
            warnings=warnings,
        )

    def _node_to_clash(self, node: UnifiedNode, name: str) -> tuple[Dict[str, Any], List[str]]:
        warnings: List[str] = []
        p = node.params or {}
        c = node.credentials or {}

        base: Dict[str, Any] = {
            "name": name,
            "type": node.protocol,
            "server": node.server,
            "port": int(node.port),
            "udp": bool(p.get("udp", True)),
        }

        transport = str(p.get("transport") or "tcp").lower()
        if transport and transport != "tcp":
            if transport in {"ws", "grpc", "h2", "http"}:
                base["network"] = transport
                if transport == "ws":
                    ws_opts: Dict[str, Any] = {"path": p.get("ws_path") or "/"}
                    if p.get("ws_host"):
                        ws_opts["headers"] = {"Host": p["ws_host"]}
                    base["ws-opts"] = ws_opts
                elif transport == "grpc":
                    base["grpc-opts"] = {"grpc-service-name": p.get("grpc_service_name") or ""}
                elif transport == "h2":
                    base["h2-opts"] = {
                        "path": p.get("h2_path") or "/",
                        "host": p.get("h2_host") or [],
                    }
            else:
                warnings.append(f"Node '{name}': transport '{transport}' is not natively supported in standard Clash")

        if p.get("tls"):
            base["tls"] = True
            if p.get("sni"):
                base["servername"] = p["sni"]
            if p.get("insecure"):
                base["skip-cert-verify"] = True
            if p.get("alpn"):
                base["alpn"] = p["alpn"]
            if p.get("fingerprint"):
                base["client-fingerprint"] = p["fingerprint"]

        if p.get("reality"):
            reality = p["reality"]
            base["reality-opts"] = {
                "public-key": reality.get("public_key", ""),
                "short-id": reality.get("short_id", ""),
            }
            warnings.append(f"Node '{name}': reality-opts requires Clash.Meta / Mihomo kernel")

        if node.protocol == "ss":
            base["cipher"] = c.get("method", "aes-256-gcm")
            base["password"] = c.get("password", "")
            if p.get("plugin"):
                base["plugin"] = p["plugin"]
                if isinstance(p.get("plugin_opts"), dict):
                    base["plugin-opts"] = p["plugin_opts"]
                else:
                    warnings.append(f"Node '{name}': string plugin_opts may require manual review for Clash")
        elif node.protocol == "vmess":
            base["uuid"] = c.get("uuid", "")
            base["alterId"] = int(c.get("alter_id", 0) or 0)
            base["cipher"] = c.get("cipher", "auto")
        elif node.protocol == "vless":
            base["uuid"] = c.get("uuid", "")
            if p.get("flow"):
                base["flow"] = p["flow"]
            warnings.append(f"Node '{name}': VLESS requires Clash.Meta / Mihomo kernel")
        elif node.protocol == "trojan":
            base["password"] = c.get("password", "")
            if p.get("sni"):
                base["sni"] = p["sni"]
        elif node.protocol == "socks5":
            if c.get("username"):
                base["username"] = c["username"]
            if c.get("password"):
                base["password"] = c["password"]
        else:
            raise ValueError(f"Unsupported protocol '{node.protocol}'")

        return base, warnings

    @staticmethod
    def _validate_yaml(rendered: str) -> None:
        parsed = yaml.safe_load(rendered)
        if not isinstance(parsed, dict):
            raise ValueError("Generated Clash YAML is not a mapping")
        for key in ("proxies", "proxy-groups", "rules"):
            if key not in parsed or not isinstance(parsed[key], list):
                raise ValueError(f"Generated Clash YAML missing required list '{key}'")

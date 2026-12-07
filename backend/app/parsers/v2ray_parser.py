from __future__ import annotations

import base64
import json
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

from app.parsers.base import BaseParser, ParseResult, UnifiedNode

_SHARE_SCHEMES = ("vmess://", "vless://", "trojan://", "ss://", "socks://", "socks5://")


def _b64_decode(data: str) -> bytes:
    cleaned = (data or "").strip().replace("-", "+").replace("_", "/")
    padding = (-len(cleaned)) % 4
    cleaned += "=" * padding
    return base64.b64decode(cleaned)


def _b64_decode_text(data: str) -> str:
    return _b64_decode(data).decode("utf-8", errors="strict")


def _looks_like_share_lines(text: str) -> bool:
    for line in text.splitlines():
        s = line.strip().lower()
        if any(s.startswith(prefix) for prefix in _SHARE_SCHEMES):
            return True
    return False


class V2RayParser(BaseParser):
    format_name = "v2ray_base64"

    def can_parse(self, content: str) -> bool:
        stripped = (content or "").strip()
        if not stripped:
            return False
        if _looks_like_share_lines(stripped):
            return True
        if stripped.startswith("{") or "proxies:" in stripped:
            return False
        try:
            decoded = _b64_decode_text(stripped)
            return _looks_like_share_lines(decoded)
        except Exception:
            return False

    def parse(self, content: str) -> ParseResult:
        stripped = (content or "").strip()
        if not stripped:
            raise ValueError("Subscription content is empty")

        detected_format = "v2ray_links"
        if not _looks_like_share_lines(stripped):
            try:
                stripped = _b64_decode_text(stripped)
                detected_format = "v2ray_base64"
            except Exception as exc:
                raise ValueError("Content is neither valid share links nor Base64 V2Ray bundle") from exc

        nodes: List[UnifiedNode] = []
        warnings: List[str] = []

        for idx, raw_line in enumerate(stripped.splitlines(), start=1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                node = self._parse_line(line)
                node.validate()
                nodes.append(node)
            except ValueError as exc:
                warnings.append(f"Line {idx}: {exc}")

        if not nodes:
            raise ValueError("No valid proxy nodes parsed from V2Ray subscription")

        return ParseResult(format_name=detected_format, nodes=nodes, warnings=warnings)

    def _parse_line(self, line: str) -> UnifiedNode:
        lower = line.lower()
        if lower.startswith("vmess://"):
            return self._parse_vmess(line)
        if lower.startswith("vless://"):
            return self._parse_vless(line)
        if lower.startswith("trojan://"):
            return self._parse_trojan(line)
        if lower.startswith("ss://"):
            return self._parse_ss(line)
        if lower.startswith("socks://") or lower.startswith("socks5://"):
            return self._parse_socks(line)
        scheme = line.split("://", 1)[0] if "://" in line else "unknown"
        raise ValueError(f"Unsupported share link protocol: {scheme}")

    def _parse_vmess(self, uri: str) -> UnifiedNode:
        body = uri[len("vmess://"):].strip()
        # Standard v2rayN Base64 JSON format
        if "@" not in body:
            try:
                raw_json = _b64_decode_text(body)
                data = json.loads(raw_json)
            except Exception as exc:
                raise ValueError("Invalid VMess Base64 JSON payload") from exc

            if not isinstance(data, dict):
                raise ValueError("VMess payload must be a JSON object")

            server = data.get("add") or ""
            port = data.get("port")
            uuid_val = data.get("id")
            if not server or not port or not uuid_val:
                raise ValueError("Missing required VMess fields (add/port/id)")

            name = str(data.get("ps") or f"vmess-{server}:{port}")
            tls_val = str(data.get("tls") or "").lower()
            alpn_raw = data.get("alpn") or ""
            alpn_list = [a.strip() for a in str(alpn_raw).split(",") if a.strip()] if alpn_raw else []
            net = str(data.get("net") or "tcp").lower()

            params: Dict[str, Any] = {
                "tls": tls_val in {"tls", "1", "true"},
                "sni": str(data.get("sni") or data.get("host") or ""),
                "alpn": alpn_list,
                "fingerprint": str(data.get("fp") or ""),
                "transport": net,
                "ws_path": str(data.get("path") or "/"),
                "ws_host": str(data.get("host") or ""),
                "insecure": str(data.get("allowInsecure") or "").lower() in {"1", "true"},
                "udp": True,
            }
            if net == "grpc":
                params["grpc_service_name"] = str(data.get("path") or "")

            return UnifiedNode(
                name=name,
                server=str(server),
                port=port,
                protocol="vmess",
                credentials={
                    "uuid": str(uuid_val),
                    "alter_id": int(data.get("aid", 0) or 0),
                    "cipher": str(data.get("scy") or "auto"),
                },
                params=params,
            )

        # URL-style vmess://uuid@server:port?...#name
        return self._parse_vless_or_vmess_uri(uri, protocol="vmess")

    def _parse_vless(self, uri: str) -> UnifiedNode:
        return self._parse_vless_or_vmess_uri(uri, protocol="vless")

    def _parse_vless_or_vmess_uri(self, uri: str, protocol: str) -> UnifiedNode:
        parts = urlsplit(uri)
        uuid_val = unquote(parts.username or "")
        server = parts.hostname or ""
        port = parts.port
        if not uuid_val or not server or not port:
            raise ValueError(f"Invalid {protocol.upper()} URI: missing uuid, server, or port")

        qs = parse_qs(parts.query)
        name = unquote(parts.fragment) if parts.fragment else f"{protocol}-{server}:{port}"
        security = (qs.get("security", [""])[0] or "").lower()
        transport = (qs.get("type", ["tcp"])[0] or "tcp").lower()
        alpn_raw = qs.get("alpn", [""])[0]
        alpn_list = [a.strip() for a in alpn_raw.split(",") if a.strip()] if alpn_raw else []

        params: Dict[str, Any] = {
            "tls": security in {"tls", "reality", "xtls"},
            "sni": qs.get("sni", [""])[0] or qs.get("peer", [""])[0],
            "alpn": alpn_list,
            "fingerprint": qs.get("fp", [""])[0],
            "transport": transport,
            "ws_path": qs.get("path", ["/"])[0],
            "ws_host": qs.get("host", [""])[0],
            "grpc_service_name": qs.get("serviceName", [""])[0],
            "insecure": qs.get("allowInsecure", ["0"])[0] in {"1", "true", "True"},
            "udp": True,
        }
        if qs.get("flow", [""])[0]:
            params["flow"] = qs["flow"][0]
        if security == "reality":
            params["reality"] = {
                "public_key": qs.get("pbk", [""])[0],
                "short_id": qs.get("sid", [""])[0],
            }

        credentials: Dict[str, Any] = {"uuid": uuid_val}
        if protocol == "vmess":
            credentials["alter_id"] = int(qs.get("aid", ["0"])[0] or 0)
            credentials["cipher"] = qs.get("encryption", ["auto"])[0] or "auto"
        else:
            params["encryption"] = qs.get("encryption", ["none"])[0] or "none"

        return UnifiedNode(
            name=name,
            server=server,
            port=port,
            protocol=protocol,
            credentials=credentials,
            params=params,
        )

    def _parse_trojan(self, uri: str) -> UnifiedNode:
        parts = urlsplit(uri)
        password = unquote(parts.username or "")
        server = parts.hostname or ""
        port = parts.port
        if not password or not server or not port:
            raise ValueError("Invalid Trojan URI: missing password, server, or port")

        qs = parse_qs(parts.query)
        name = unquote(parts.fragment) if parts.fragment else f"trojan-{server}:{port}"
        transport = (qs.get("type", ["tcp"])[0] or "tcp").lower()
        alpn_raw = qs.get("alpn", [""])[0]
        alpn_list = [a.strip() for a in alpn_raw.split(",") if a.strip()] if alpn_raw else []

        params: Dict[str, Any] = {
            "tls": True,
            "sni": qs.get("sni", [""])[0] or qs.get("peer", [""])[0] or server,
            "alpn": alpn_list,
            "fingerprint": qs.get("fp", [""])[0],
            "transport": transport,
            "ws_path": qs.get("path", ["/"])[0],
            "ws_host": qs.get("host", [""])[0],
            "grpc_service_name": qs.get("serviceName", [""])[0],
            "insecure": qs.get("allowInsecure", ["0"])[0] in {"1", "true", "True"},
            "udp": True,
        }

        return UnifiedNode(
            name=name,
            server=server,
            port=port,
            protocol="trojan",
            credentials={"password": password},
            params=params,
        )

    def _parse_ss(self, uri: str) -> UnifiedNode:
        # Format 1 (SIP002): ss://base64(method:password)@server:port?plugin=...#name
        # Format 2 (SIP002 plain): ss://method:password@server:port#name
        # Format 3 (Legacy): ss://base64(method:password@server:port)#name
        raw = uri[len("ss://"):]
        name = ""
        if "#" in raw:
            raw, frag = raw.split("#", 1)
            name = unquote(frag).strip()

        query_str = ""
        if "?" in raw:
            raw, query_str = raw.split("?", 1)

        if "@" in raw:
            userinfo, hostport = raw.rsplit("@", 1)
            if ":" in userinfo and not self._is_likely_base64_pair(userinfo):
                method, password = userinfo.split(":", 1)
                method = unquote(method)
                password = unquote(password)
            else:
                try:
                    decoded_user = _b64_decode_text(userinfo)
                except Exception:
                    decoded_user = unquote(userinfo)
                if ":" not in decoded_user:
                    raise ValueError("Invalid Shadowsocks userinfo")
                method, password = decoded_user.split(":", 1)
            server, port = self._split_host_port(hostport)
        else:
            try:
                decoded = _b64_decode_text(raw)
            except Exception as exc:
                raise ValueError("Invalid Shadowsocks Base64 URI") from exc
            if "@" not in decoded:
                raise ValueError("Invalid legacy Shadowsocks URI")
            userinfo, hostport = decoded.rsplit("@", 1)
            if ":" not in userinfo:
                raise ValueError("Invalid Shadowsocks credentials")
            method, password = userinfo.split(":", 1)
            server, port = self._split_host_port(hostport)

        if not method or not password:
            raise ValueError("Missing Shadowsocks method or password")

        params: Dict[str, Any] = {"udp": True, "transport": "tcp"}
        if query_str:
            qs = parse_qs(query_str)
            if qs.get("plugin", [""])[0]:
                params["plugin"] = qs["plugin"][0]

        return UnifiedNode(
            name=name or f"ss-{server}:{port}",
            server=server,
            port=port,
            protocol="ss",
            credentials={"method": method, "password": password},
            params=params,
        )

    def _parse_socks(self, uri: str) -> UnifiedNode:
        scheme_sep = uri.index("://") + 3
        raw = uri[scheme_sep:]
        name = ""
        if "#" in raw:
            raw, frag = raw.split("#", 1)
            name = unquote(frag).strip()
        if "?" in raw:
            raw, _ = raw.split("?", 1)

        credentials: Dict[str, Any] = {}
        if "@" in raw:
            userinfo, hostport = raw.rsplit("@", 1)
            if ":" in userinfo:
                user, pwd = userinfo.split(":", 1)
                credentials["username"] = unquote(user)
                credentials["password"] = unquote(pwd)
            else:
                try:
                    decoded = _b64_decode_text(userinfo)
                    if ":" in decoded:
                        user, pwd = decoded.split(":", 1)
                        credentials["username"] = user
                        credentials["password"] = pwd
                except Exception:
                    credentials["username"] = unquote(userinfo)
            server, port = self._split_host_port(hostport)
        else:
            try:
                decoded = _b64_decode_text(raw)
                if "@" in decoded:
                    userinfo, hostport = decoded.rsplit("@", 1)
                    if ":" in userinfo:
                        user, pwd = userinfo.split(":", 1)
                        credentials["username"] = user
                        credentials["password"] = pwd
                    server, port = self._split_host_port(hostport)
                else:
                    server, port = self._split_host_port(raw)
            except Exception:
                server, port = self._split_host_port(raw)

        return UnifiedNode(
            name=name or f"socks5-{server}:{port}",
            server=server,
            port=port,
            protocol="socks5",
            credentials=credentials,
            params={"udp": True, "transport": "tcp"},
        )

    @staticmethod
    def _is_likely_base64_pair(text: str) -> bool:
        try:
            decoded = _b64_decode_text(text)
            return ":" in decoded and all(ord(c) >= 32 for c in decoded)
        except Exception:
            return False

    @staticmethod
    def _split_host_port(hostport: str) -> Tuple[str, int]:
        hp = hostport.strip().rstrip("/")
        if hp.startswith("["):
            end = hp.find("]")
            if end == -1 or ":" not in hp[end:]:
                raise ValueError("Invalid IPv6 host:port")
            host = hp[1:end]
            port_str = hp[end + 2:]
        else:
            if ":" not in hp:
                raise ValueError("Missing port in host:port")
            host, port_str = hp.rsplit(":", 1)
        try:
            return host.strip(), int(port_str.strip())
        except ValueError as exc:
            raise ValueError("Invalid port number") from exc

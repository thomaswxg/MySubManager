from __future__ import annotations

import base64
import json

import pytest
import yaml

from app.converters.clash_converter import ClashConverter
from app.converters.singbox_converter import SingboxConverter
from app.services.parser_service import ParserService


CLASH_SAMPLE = """
mixed-port: 7890
proxies:
  - name: "🇭🇰 HK SS 01"
    type: ss
    server: hk1.example.com
    port: 8388
    cipher: aes-256-gcm
    password: "ss-password-1"
    udp: true
  - name: "🇯🇵 JP VMess WS"
    type: vmess
    server: jp1.example.com
    port: 443
    uuid: 11111111-1111-1111-1111-111111111111
    alterId: 0
    cipher: auto
    tls: true
    servername: jp1.example.com
    network: ws
    ws-opts:
      path: /ws
      headers:
        Host: jp1.example.com
  - name: "🇺🇸 US Trojan"
    type: trojan
    server: us1.example.com
    port: 443
    password: "trojan-secret"
    sni: us1.example.com
  - name: "Bad Protocol Node"
    type: unknownproto
    server: bad.example.com
    port: 443
"""

SINGBOX_SAMPLE = json.dumps(
    {
        "outbounds": [
            {"type": "selector", "tag": "proxy", "outbounds": ["SG-VLESS"]},
            {
                "type": "vless",
                "tag": "🇸🇬 SG-VLESS",
                "server": "sg1.example.com",
                "server_port": 443,
                "uuid": "22222222-2222-2222-2222-222222222222",
                "flow": "xtls-rprx-vision",
                "tls": {
                    "enabled": True,
                    "server_name": "sg1.example.com",
                    "utls": {"enabled": True, "fingerprint": "chrome"},
                },
            },
            {
                "type": "socks",
                "tag": "Socks-Node",
                "server": "socks.example.com",
                "server_port": 1080,
                "username": "u1",
                "password": "p1",
            },
            {"type": "direct", "tag": "direct"},
        ]
    }
)


def _build_v2ray_base64() -> str:
    vmess_obj = {
        "v": "2",
        "ps": "🇯🇵 Tokyo VMess",
        "add": "tyo.example.com",
        "port": "443",
        "id": "33333333-3333-3333-3333-333333333333",
        "aid": "0",
        "scy": "auto",
        "net": "ws",
        "host": "tyo.example.com",
        "path": "/ray",
        "tls": "tls",
    }
    vmess_link = "vmess://" + base64.b64encode(json.dumps(vmess_obj).encode()).decode()
    vless_link = (
        "vless://44444444-4444-4444-4444-444444444444@fra.example.com:443"
        "?security=tls&sni=fra.example.com&type=grpc&serviceName=grpcSvc#🇩🇪 Germany VLESS"
    )
    trojan_link = "trojan://trojanpass@lon.example.com:443?sni=lon.example.com#🇬🇧 London Trojan"
    ss_cred = base64.b64encode(b"chacha20-ietf-poly1305:sspass").decode()
    ss_link = f"ss://{ss_cred}@hkg.example.com:8888#🇭🇰 HK SS"
    socks_link = "socks5://user:pass@nyc.example.com:1080#🇺🇸 US Socks"
    bundle = "\n".join([vmess_link, vless_link, trojan_link, ss_link, socks_link])
    return base64.b64encode(bundle.encode()).decode()


def test_parse_clash_singbox_and_v2ray():
    parser = ParserService()

    clash_res = parser.detect_and_parse(CLASH_SAMPLE)
    assert clash_res.format_name == "clash_yaml"
    assert len(clash_res.nodes) == 3
    assert clash_res.nodes[0].region == "HK"
    assert clash_res.nodes[1].region == "JP"
    assert len(clash_res.warnings) == 1

    sb_res = parser.detect_and_parse(SINGBOX_SAMPLE)
    assert sb_res.format_name == "singbox_json"
    assert len(sb_res.nodes) == 2
    assert sb_res.nodes[0].protocol == "vless"
    assert sb_res.nodes[0].region == "SG"
    assert sb_res.nodes[1].protocol == "socks5"

    v2_res = parser.detect_and_parse(_build_v2ray_base64())
    assert v2_res.format_name == "v2ray_base64"
    assert len(v2_res.nodes) == 5
    protocols = {n.protocol for n in v2_res.nodes}
    assert protocols == {"vmess", "vless", "trojan", "ss", "socks5"}


def test_parse_errors_on_empty_or_invalid():
    parser = ParserService()
    with pytest.raises(ValueError):
        parser.detect_and_parse("   ")
    with pytest.raises(ValueError):
        parser.detect_and_parse("not a valid subscription at all")


def test_converters_produce_valid_clash_and_singbox():
    parser = ParserService()
    parsed = parser.detect_and_parse(_build_v2ray_base64())

    clash_out = ClashConverter().convert(parsed.nodes, group_name="MyGroup")
    clash_data = yaml.safe_load(clash_out.content)
    assert clash_out.node_count == 5
    assert len(clash_data["proxies"]) == 5
    assert clash_data["proxy-groups"][0]["name"] == "MyGroup"

    sb_out = SingboxConverter().convert(parsed.nodes, group_name="MyGroup")
    sb_data = json.loads(sb_out.content)
    assert sb_out.node_count == 5
    ob_tags = {o["tag"] for o in sb_data["outbounds"]}
    assert "MyGroup" in ob_tags
    assert "direct" in ob_tags

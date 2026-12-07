from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

import app.services.subscription_service as sub_service_mod
from app.converters.uri_converter import UriConverter
from app.services.parser_service import ParserService


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_uri_converter_roundtrip_all_protocols():
    sample_yaml = """
proxies:
  - name: "HK SS"
    type: ss
    server: hk.example.com
    port: 8388
    cipher: aes-256-gcm
    password: "pw1"
  - name: "JP VMess"
    type: vmess
    server: jp.example.com
    port: 443
    uuid: 11111111-1111-1111-1111-111111111111
    alterId: 0
    cipher: auto
    tls: true
    network: ws
    ws-opts:
      path: /ws
      headers:
        Host: jp.example.com
  - name: "SG VLESS"
    type: vless
    server: sg.example.com
    port: 443
    uuid: 22222222-2222-2222-2222-222222222222
    tls: true
    servername: sg.example.com
    flow: xtls-rprx-vision
  - name: "US Trojan"
    type: trojan
    server: us.example.com
    port: 443
    password: "pw2"
    sni: us.example.com
  - name: "UK Socks5"
    type: socks5
    server: uk.example.com
    port: 1080
    username: u1
    password: p1
"""
    parser = ParserService()
    parsed = parser.detect_and_parse(sample_yaml)
    assert len(parsed.nodes) == 5

    uri_res = UriConverter().convert(parsed.nodes)
    assert uri_res.node_count == 5

    reparsed = parser.detect_and_parse(uri_res.content)
    assert reparsed.format_name == "v2ray_base64"
    assert len(reparsed.nodes) == 5
    assert {n.protocol for n in reparsed.nodes} == {"ss", "vmess", "vless", "trojan", "socks5"}


def test_sub_token_delivery_ua_detection_headers_and_revocation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    admin_token = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "ChangeMe123!"},
    ).json()["access_token"]

    future_ts = int((datetime.now(timezone.utc) + timedelta(days=15)).timestamp())

    async def mock_fetch(_url: str):
        headers = httpx.Headers(
            {"subscription-userinfo": f"upload=100; download=200; total=1000; expire={future_ts}"}
        )
        return "trojan://pass@sg.example.com:443#🇸🇬 SG-Node", headers

    monkeypatch.setattr(sub_service_mod, "fetch_subscription_content", mock_fetch)

    sub_id = client.post(
        "/api/v1/subscriptions",
        headers=_auth_headers(admin_token),
        json={"name": "Captain Style Sub", "url": "https://example.com/sub"},
    ).json()["id"]
    client.post(f"/api/v1/subscriptions/{sub_id}/refresh", headers=_auth_headers(admin_token))

    tok_resp = client.post(
        "/api/v1/sub-tokens",
        headers=_auth_headers(admin_token),
        json={"name": "My Phone", "subscription_id": sub_id, "default_client": "auto"},
    )
    assert tok_resp.status_code == 201
    tok_data = tok_resp.json()
    sub_path = tok_data["sub_path"]

    # 1. Clash User-Agent -> YAML + standard subscription headers
    r_clash = client.get(sub_path, headers={"User-Agent": "clash-verge/v2.0.0"})
    assert r_clash.status_code == 200
    assert "Subscription-Userinfo" in r_clash.headers
    assert "Profile-Update-Interval" in r_clash.headers
    assert "Profile-Title" in r_clash.headers
    assert "Content-Disposition" in r_clash.headers
    clash_doc = yaml.safe_load(r_clash.text)
    assert len(clash_doc["proxies"]) == 1

    # 2. sing-box / NekoBox User-Agent -> sing-box JSON
    r_sb = client.get(sub_path, headers={"User-Agent": "SFA/1.10 (sing-box)"})
    assert r_sb.status_code == 200
    sb_doc = json.loads(r_sb.text)
    assert any(o["type"] == "trojan" for o in sb_doc["outbounds"])

    # 3. Explicit ?client=uri override -> V2Ray Base64
    r_uri = client.get(f"{sub_path}?client=uri", headers={"User-Agent": "clash-verge/v2.0.0"})
    assert r_uri.status_code == 200
    reparsed = ParserService().detect_and_parse(r_uri.text)
    assert len(reparsed.nodes) == 1
    assert reparsed.nodes[0].protocol == "trojan"

    # 4. Revoke token -> 404
    del_r = client.delete(f"/api/v1/sub-tokens/{tok_data['id']}", headers=_auth_headers(admin_token))
    assert del_r.status_code == 200
    assert client.get(sub_path).status_code == 404

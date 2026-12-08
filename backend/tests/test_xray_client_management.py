from __future__ import annotations

import yaml
from fastapi.testclient import TestClient

from app.services.parser_service import ParserService


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register_and_login(
    client: TestClient,
    username: str,
    password: str = "Pass12345!",
) -> tuple[str, int]:
    response = client.post(
        "/api/v1/auth/register",
        json={"username": username, "password": password},
    )
    assert response.status_code == 201, response.text
    login = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert login.status_code == 200, login.text
    return login.json()["access_token"], response.json()["id"]


def test_xray_inbound_client_links_quota_and_rotation(client: TestClient):
    token, _ = _register_and_login(client, "xray_owner")
    other_token, _ = _register_and_login(client, "xray_other")

    inbound_response = client.post(
        "/api/v1/xray/inbounds",
        headers=_auth_headers(token),
        json={
            "name": "HK Edge",
            "protocol": "trojan",
            "server": "edge.example.com",
            "port": 443,
            "network": "ws",
            "security": "tls",
            "server_name": "edge.example.com",
            "path": "/tunnel",
            "enabled": True,
            "remark": "Hong Kong edge",
        },
    )
    assert inbound_response.status_code == 201, inbound_response.text
    inbound = inbound_response.json()

    denied = client.get(
        f"/api/v1/xray/inbounds/{inbound['id']}",
        headers=_auth_headers(other_token),
    )
    assert denied.status_code == 403

    client_response = client.post(
        f"/api/v1/xray/inbounds/{inbound['id']}/clients",
        headers=_auth_headers(token),
        json={
            "name": "Alice Phone",
            "traffic_limit_bytes": 1000,
            "ip_limit": 2,
            "enabled": True,
        },
    )
    assert client_response.status_code == 201, client_response.text
    xray_client = client_response.json()
    assert xray_client["status"] == "active"
    assert xray_client["share_link"].startswith("trojan://")
    assert xray_client["sub_path"].startswith("/sub/client/")

    parsed_share = ParserService().detect_and_parse(xray_client["share_link"])
    assert parsed_share.nodes[0].protocol == "trojan"
    assert parsed_share.nodes[0].server == "edge.example.com"

    clash_response = client.get(
        xray_client["sub_path"],
        headers={"User-Agent": "clash-verge/v2.0.0"},
    )
    assert clash_response.status_code == 200, clash_response.text
    assert "Subscription-Userinfo" in clash_response.headers
    clash = yaml.safe_load(clash_response.text)
    assert len(clash["proxies"]) == 1

    quota_response = client.post(
        f"/api/v1/xray/clients/{xray_client['id']}/traffic",
        headers=_auth_headers(token),
        json={
            "upload_bytes": 700,
            "download_bytes": 400,
            "ip": "203.0.113.10",
            "mark_online": True,
        },
    )
    assert quota_response.status_code == 200, quota_response.text
    assert quota_response.json()["status"] == "quota_exceeded"
    assert quota_response.json()["online"] is True
    assert client.get(xray_client["sub_path"]).status_code == 403

    reset_response = client.post(
        f"/api/v1/xray/clients/{xray_client['id']}/reset-traffic",
        headers=_auth_headers(token),
    )
    assert reset_response.status_code == 200
    assert reset_response.json()["status"] == "active"
    assert reset_response.json()["traffic_used_bytes"] == 0
    assert client.get(xray_client["sub_path"]).status_code == 200

    rotated = client.post(
        f"/api/v1/xray/clients/{xray_client['id']}/rotate",
        headers=_auth_headers(token),
        json={},
    )
    assert rotated.status_code == 200, rotated.text
    new_path = rotated.json()["sub_path"]
    assert new_path != xray_client["sub_path"]
    assert client.get(xray_client["sub_path"]).status_code == 404
    assert client.get(new_path).status_code == 200

    listing = client.get(
        f"/api/v1/xray/inbounds/{inbound['id']}/clients",
        headers=_auth_headers(token),
    )
    assert listing.status_code == 200
    assert listing.json()[0]["traffic_limit_bytes"] == 1000


def test_xray_inbound_validation_and_dashboard_counts(client: TestClient):
    token, _ = _register_and_login(client, "xray_dashboard")

    invalid = client.post(
        "/api/v1/xray/inbounds",
        headers=_auth_headers(token),
        json={
            "name": "Bad Reality",
            "protocol": "vless",
            "server": "reality.example.com",
            "port": 443,
            "security": "reality",
        },
    )
    assert invalid.status_code == 400

    inbound = client.post(
        "/api/v1/xray/inbounds",
        headers=_auth_headers(token),
        json={
            "name": "Reality Edge",
            "protocol": "vless",
            "server": "reality.example.com",
            "port": 443,
            "network": "tcp",
            "security": "reality",
            "server_name": "www.example.com",
            "reality_public_key": "public-key-value",
            "reality_short_id": "abcd1234",
            "flow": "xtls-rprx-vision",
        },
    )
    assert inbound.status_code == 201, inbound.text

    xray_client = client.post(
        f"/api/v1/xray/inbounds/{inbound.json()['id']}/clients",
        headers=_auth_headers(token),
        json={"name": "Reality User"},
    )
    assert xray_client.status_code == 201, xray_client.text
    assert xray_client.json()["share_link"].startswith("vless://")
    assert "security=reality" in xray_client.json()["share_link"]

    dashboard = client.get("/api/v1/dashboard/stats", headers=_auth_headers(token))
    assert dashboard.status_code == 200
    stats = dashboard.json()
    assert stats["xray_inbounds_total"] == 1
    assert stats["xray_clients_total"] == 1
    assert stats["xray_clients_active"] == 1

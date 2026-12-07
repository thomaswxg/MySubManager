from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

import app.services.subscription_service as sub_service_mod
from app.core.scheduler import scheduler_manager
from app.database.models import Subscription


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register_and_login(client: TestClient, username: str, password: str = "Pass12345!") -> tuple[str, int]:
    r = client.post("/api/v1/auth/register", json={"username": username, "password": password})
    assert r.status_code == 201, r.text
    user_id = r.json()["id"]
    login_r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert login_r.status_code == 200, login_r.text
    return login_r.json()["access_token"], user_id


def test_auth_lifecycle_and_role_isolation(client: TestClient):
    # Admin seeded automatically
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "ChangeMe123!"},
    )
    assert admin_login.status_code == 200
    admin_token = admin_login.json()["access_token"]

    # Register & login normal user A and user B
    token_a, _ = _register_and_login(client, "alice")
    token_b, _ = _register_and_login(client, "bob")

    # Admin creates readonly user
    ro_resp = client.post(
        "/api/v1/users",
        headers=_auth_headers(admin_token),
        json={"username": "viewer", "password": "Pass12345!", "role": "readonly"},
    )
    assert ro_resp.status_code == 201
    ro_login = client.post("/api/v1/auth/login", json={"username": "viewer", "password": "Pass12345!"})
    ro_token = ro_login.json()["access_token"]

    # Readonly user cannot create subscription or access admin endpoints
    assert (
        client.post(
            "/api/v1/subscriptions",
            headers=_auth_headers(ro_token),
            json={"name": "RO Sub", "url": "https://example.com/sub"},
        ).status_code
        == 403
    )
    assert client.get("/api/v1/users", headers=_auth_headers(token_a)).status_code == 403

    # User A creates subscription; User B cannot view/modify/delete it
    create_sub = client.post(
        "/api/v1/subscriptions",
        headers=_auth_headers(token_a),
        json={"name": "Alice Sub", "url": "https://sub.example.com/feed?token=secret123"},
    )
    assert create_sub.status_code == 201
    sub_data = create_sub.json()
    sub_id = sub_data["id"]
    assert "secret123" not in sub_data["url_masked"]

    assert client.get(f"/api/v1/subscriptions/{sub_id}", headers=_auth_headers(token_b)).status_code == 403
    assert client.delete(f"/api/v1/subscriptions/{sub_id}", headers=_auth_headers(token_b)).status_code == 403

    # Logout revokes token
    assert client.post("/api/v1/auth/logout", headers=_auth_headers(token_a)).status_code == 200
    assert client.get("/api/v1/users/me", headers=_auth_headers(token_a)).status_code == 401


def test_subscription_refresh_nodes_groups_convert_and_tcp_test(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    import socket

    token, _ = _register_and_login(client, "charlie")

    # Start a real ephemeral local TCP listener to verify live TCP latency testing
    tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tcp_sock.bind(("127.0.0.1", 0))
    tcp_sock.listen(5)
    open_port = tcp_sock.getsockname()[1]

    try:
        sample_yaml = f"""
proxies:
  - name: "🇭🇰 Local Open Node"
    type: ss
    server: 127.0.0.1
    port: {open_port}
    cipher: aes-256-gcm
    password: "pass1"
  - name: "🇯🇵 Unreachable Node"
    type: trojan
    server: 127.0.0.1
    port: 1
    password: "pass2"
"""
        future_ts = int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp())

        async def mock_fetch_ok(_url: str):
            headers = httpx.Headers(
                {"subscription-userinfo": f"upload=1073741824; download=2147483648; total=10737418240; expire={future_ts}"}
            )
            return sample_yaml, headers

        monkeypatch.setattr(sub_service_mod, "fetch_subscription_content", mock_fetch_ok)

        # Create & refresh subscription
        sub_r = client.post(
            "/api/v1/subscriptions",
            headers=_auth_headers(token),
            json={"name": "Test Sub", "url": "https://provider.example.com/sub?token=abc"},
        )
        assert sub_r.status_code == 201
        sub_id = sub_r.json()["id"]

        refresh_r = client.post(f"/api/v1/subscriptions/{sub_id}/refresh", headers=_auth_headers(token))
        assert refresh_r.status_code == 200
        res_json = refresh_r.json()
        assert res_json["task"]["status"] == "success"
        assert res_json["task"]["nodes_total"] == 2
        assert res_json["subscription"]["usage"]["has_data"] is True
        assert res_json["subscription"]["usage"]["remaining_bytes"] == 10737418240 - (1073741824 + 2147483648)

        # Simulate failed refresh -> existing 2 nodes MUST be preserved
        async def mock_fetch_fail(_url: str):
            raise RuntimeError("Upstream 502 Bad Gateway")

        monkeypatch.setattr(sub_service_mod, "fetch_subscription_content", mock_fetch_fail)
        fail_r = client.post(f"/api/v1/subscriptions/{sub_id}/refresh", headers=_auth_headers(token))
        assert fail_r.status_code == 200
        assert fail_r.json()["task"]["status"] == "failed"
        assert fail_r.json()["subscription"]["node_count"] == 2

        # List and filter nodes
        nodes_r = client.get("/api/v1/nodes?region=HK", headers=_auth_headers(token))
        assert nodes_r.status_code == 200
        hk_nodes = nodes_r.json()["items"]
        assert len(hk_nodes) == 1
        open_node_id = hk_nodes[0]["id"]

        # Create group & assign node
        grp_r = client.post(
            "/api/v1/groups",
            headers=_auth_headers(token),
            json={"name": "HK Group", "description": "Hong Kong nodes"},
        )
        assert grp_r.status_code == 201
        grp_id = grp_r.json()["id"]

        assign_r = client.post(
            f"/api/v1/groups/{grp_id}/nodes",
            headers=_auth_headers(token),
            json={"node_ids": [open_node_id]},
        )
        assert assign_r.status_code == 200
        assert assign_r.json()["node_count"] == 1

        # Test open node via TCP (mocking speedtest endpoint hits our ephemeral server)
        test_r = client.post(
            f"/api/v1/nodes/{open_node_id}/test",
            headers=_auth_headers(token),
            json={"mode": "tcp", "timeout": 2.0},
        )
        assert test_r.status_code == 200
        assert test_r.json()["status"] == "available"
        assert test_r.json()["latency"] is not None

        # Convert & export Clash YAML and sing-box JSON for the group
        conv_clash = client.post(
            "/api/v1/config/convert",
            headers=_auth_headers(token),
            json={"target_format": "clash", "group_id": grp_id},
        )
        assert conv_clash.status_code == 200
        parsed_yaml = yaml.safe_load(conv_clash.json()["content"])
        assert len(parsed_yaml["proxies"]) == 1

        exp_sb = client.post(
            "/api/v1/config/export",
            headers=_auth_headers(token),
            json={"target_format": "singbox", "group_id": grp_id},
        )
        assert exp_sb.status_code == 200
        parsed_sb = json.loads(exp_sb.text)
        assert any(o["type"] == "shadowsocks" for o in parsed_sb["outbounds"])

        # Dashboard stats & backup check
        dash_r = client.get("/api/v1/dashboard/stats", headers=_auth_headers(token))
        assert dash_r.status_code == 200
        assert dash_r.json()["nodes_available"] == 1
    finally:
        tcp_sock.close()


@pytest.mark.asyncio
async def test_scheduler_runs_due_updates(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "ChangeMe123!"},
    )
    admin_token = admin_login.json()["access_token"]

    sub_r = client.post(
        "/api/v1/subscriptions",
        headers=_auth_headers(admin_token),
        json={"name": "Scheduled Sub", "url": "https://sched.example.com/sub", "update_interval": 60},
    )
    sub_id = sub_r.json()["id"]

    # Force next_update_at to the past in DB
    import app.core.scheduler as sched_mod

    db = sched_mod.SessionLocal()
    try:
        sub = db.query(Subscription).filter(Subscription.id == sub_id).first()
        assert sub is not None
        sub.next_update_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    finally:
        db.close()

    async def mock_fetch(_url: str):
        return "trojan://pass@sg.example.com:443#🇸🇬 Sched Node", httpx.Headers({})

    monkeypatch.setattr(sub_service_mod, "fetch_subscription_content", mock_fetch)

    updated = await scheduler_manager.run_due_updates()
    assert updated == 1

    # Verify subscription now has 1 node and usage gracefully shows "暂无数据"
    detail = client.get(f"/api/v1/subscriptions/{sub_id}", headers=_auth_headers(admin_token)).json()
    assert detail["node_count"] == 1
    assert detail["usage"]["display_text"] == "暂无数据"


def test_web_ui_swagger_backup_and_batch_ops(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/docs").status_code == 200
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "MySub Manager" in root_resp.text

    admin_token = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "ChangeMe123!"},
    ).json()["access_token"]

    async def mock_fetch(_url: str):
        return (
            "trojan://p1@a.example.com:443#NodeA\ntrojan://p2@b.example.com:443#NodeB",
            httpx.Headers({}),
        )

    monkeypatch.setattr(sub_service_mod, "fetch_subscription_content", mock_fetch)
    sub_id = client.post(
        "/api/v1/subscriptions",
        headers=_auth_headers(admin_token),
        json={"name": "Batch Sub", "url": "https://batch.example.com/sub"},
    ).json()["id"]
    client.post(f"/api/v1/subscriptions/{sub_id}/refresh", headers=_auth_headers(admin_token))

    nodes = client.get("/api/v1/nodes", headers=_auth_headers(admin_token)).json()["items"]
    node_ids = [n["id"] for n in nodes]
    assert len(node_ids) == 2

    # Batch disable & batch test
    assert (
        client.post(
            "/api/v1/nodes/batch",
            headers=_auth_headers(admin_token),
            json={"node_ids": node_ids, "action": "disable"},
        ).status_code
        == 200
    )
    disabled_nodes = client.get("/api/v1/nodes?enabled=false", headers=_auth_headers(admin_token)).json()["items"]
    assert len(disabled_nodes) == 2

    # Backup export & verify
    backup_resp = client.get("/api/v1/system/backup", headers=_auth_headers(admin_token))
    assert backup_resp.status_code == 200
    verify_resp = client.post(
        "/api/v1/system/backup/verify",
        headers=_auth_headers(admin_token),
        json=backup_resp.json(),
    )
    assert verify_resp.status_code == 200
    assert "Backup payload valid" in verify_resp.json()["message"]

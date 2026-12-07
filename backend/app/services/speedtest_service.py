from __future__ import annotations

import asyncio
import json
import shutil
import socket
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.converters.singbox_converter import SingboxConverter
from app.core.config import get_settings
from app.core.logging_utils import redact_sensitive
from app.core.security import CryptoManager, SSRFError, validate_subscription_url
from app.database.models import Node, NodeTest, User
from app.services.parser_service import ParserService


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def tcp_ping(host: str, port: int, timeout: float) -> Tuple[str, Optional[float], Optional[str]]:
    """Measure TCP handshake latency in milliseconds."""
    start = time.perf_counter()
    try:
        conn = asyncio.open_connection(host, port)
        reader, writer = await asyncio.wait_for(conn, timeout=timeout)
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return "available", elapsed_ms, None
    except asyncio.TimeoutError:
        return "timeout", None, f"TCP connection timed out after {timeout}s"
    except OSError as exc:
        return "unavailable", None, redact_sensitive(str(exc))[:300]
    except Exception as exc:
        return "unavailable", None, redact_sensitive(str(exc))[:300]


async def proxy_ping_via_singbox(
    node: Node,
    crypto: CryptoManager,
    target_url: str,
    timeout: float,
) -> Tuple[str, Optional[float], Optional[str]]:
    """
    Test end-to-end proxy connectivity using a short-lived local sing-box instance.
    Only invoked when sing-box binary is installed on the host.
    """
    settings = get_settings()
    binary = shutil.which(settings.singbox_binary_path)
    if not binary:
        return "unavailable", None, "sing-box core binary not found on system PATH"

    validate_subscription_url(target_url, allow_private=False, resolve_dns=True)

    unified = ParserService.node_to_unified(node, crypto)
    converter = SingboxConverter()
    outbound, _ = converter._node_to_singbox(unified, "test-node")
    listen_port = _find_free_port()

    cfg = {
        "log": {"level": "error"},
        "inbounds": [
            {
                "type": "http",
                "tag": "http-in",
                "listen": "127.0.0.1",
                "listen_port": listen_port,
            }
        ],
        "outbounds": [outbound],
        "route": {"final": "test-node"},
    }

    with tempfile.TemporaryDirectory(prefix="mysub_sb_") as tmpdir:
        cfg_path = Path(tmpdir) / "config.json"
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

        proc = await asyncio.create_subprocess_exec(
            binary,
            "run",
            "-c",
            str(cfg_path),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            # Wait briefly for local HTTP proxy port to bind
            ready = False
            for _ in range(15):
                if proc.returncode is not None:
                    break
                try:
                    _, w = await asyncio.open_connection("127.0.0.1", listen_port)
                    w.close()
                    ready = True
                    break
                except OSError:
                    await asyncio.sleep(0.1)

            if not ready:
                return "unavailable", None, "sing-box failed to start local test listener"

            start = time.perf_counter()
            async with httpx.AsyncClient(
                proxy=f"http://127.0.0.1:{listen_port}",
                timeout=httpx.Timeout(timeout),
                follow_redirects=False,
                trust_env=False,
            ) as client:
                resp = await client.get(target_url)
                elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
                if resp.status_code < 500:
                    return "available", elapsed_ms, None
                return "unavailable", None, f"Target returned HTTP {resp.status_code}"
        except httpx.TimeoutException:
            return "timeout", None, f"Proxy request timed out after {timeout}s"
        except Exception as exc:
            return "unavailable", None, redact_sensitive(str(exc))[:300]
        finally:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    proc.kill()


class SpeedtestService:
    def __init__(self, crypto: Optional[CryptoManager] = None) -> None:
        self.crypto = crypto or CryptoManager()

    async def test_single_node(
        self,
        db: Session,
        user: User,
        node: Node,
        *,
        mode: str = "tcp",
        target_url: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> NodeTest:
        settings = get_settings()
        effective_timeout = timeout or settings.speedtest_timeout
        effective_url = (target_url or settings.speedtest_test_url).strip()

        if mode in {"proxy", "auto"}:
            try:
                validate_subscription_url(effective_url, allow_private=False, resolve_dns=False)
            except SSRFError as exc:
                raise ValueError(f"Unsafe speedtest target URL: {exc}") from exc

        used_type = mode
        if mode == "tcp":
            status, latency, err = await tcp_ping(node.server, node.port, effective_timeout)
        elif mode == "proxy":
            status, latency, err = await proxy_ping_via_singbox(
                node, self.crypto, effective_url, effective_timeout
            )
        else:  # auto: try sing-box proxy test if binary present, else tcp
            if shutil.which(settings.singbox_binary_path):
                used_type = "proxy"
                status, latency, err = await proxy_ping_via_singbox(
                    node, self.crypto, effective_url, effective_timeout
                )
            else:
                used_type = "tcp"
                status, latency, err = await tcp_ping(node.server, node.port, effective_timeout)

        now = datetime.now(timezone.utc)
        node.status = status
        node.latency = latency
        node.last_error = err
        node.last_tested_at = now

        test_record = NodeTest(
            node_id=node.id,
            user_id=user.id,
            test_type=used_type,
            target_url=effective_url if used_type == "proxy" else f"tcp://{node.server}:{node.port}",
            latency=latency,
            status=status,
            error_message=err,
            tested_at=now,
        )
        db.add(test_record)
        db.commit()
        db.refresh(test_record)
        return test_record

    async def test_batch(
        self,
        db: Session,
        user: User,
        nodes: List[Node],
        *,
        mode: str = "tcp",
        target_url: Optional[str] = None,
        timeout: Optional[float] = None,
        concurrency: Optional[int] = None,
    ) -> List[NodeTest]:
        settings = get_settings()
        effective_timeout = timeout or settings.speedtest_timeout
        effective_url = (target_url or settings.speedtest_test_url).strip()
        max_conc = min(concurrency or settings.speedtest_max_concurrency, settings.speedtest_max_concurrency)
        sem = asyncio.Semaphore(max(1, max_conc))

        if mode in {"proxy", "auto"}:
            try:
                validate_subscription_url(effective_url, allow_private=False, resolve_dns=False)
            except SSRFError as exc:
                raise ValueError(f"Unsafe speedtest target URL: {exc}") from exc

        use_proxy = mode == "proxy" or (mode == "auto" and bool(shutil.which(settings.singbox_binary_path)))
        used_type = "proxy" if use_proxy else "tcp"

        async def _probe(n: Node) -> Tuple[Node, str, Optional[float], Optional[str]]:
            async with sem:
                if use_proxy:
                    st, lat, err = await proxy_ping_via_singbox(n, self.crypto, effective_url, effective_timeout)
                else:
                    st, lat, err = await tcp_ping(n.server, n.port, effective_timeout)
                return n, st, lat, err

        results = await asyncio.gather(*[_probe(n) for n in nodes])
        now = datetime.now(timezone.utc)
        records: List[NodeTest] = []

        for n, st, lat, err in results:
            n.status = st
            n.latency = lat
            n.last_error = err
            n.last_tested_at = now
            rec = NodeTest(
                node_id=n.id,
                user_id=user.id,
                test_type=used_type,
                target_url=effective_url if used_type == "proxy" else f"tcp://{n.server}:{n.port}",
                latency=lat,
                status=st,
                error_message=err,
                tested_at=now,
            )
            db.add(rec)
            records.append(rec)

        db.commit()
        for rec in records:
            db.refresh(rec)
        return records

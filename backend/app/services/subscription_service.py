from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging_utils import mask_url, redact_sensitive
from app.core.security import CryptoManager, SSRFError, validate_subscription_url
from app.database.models import Node, Subscription, SubscriptionUsage, UpdateTask, User
from app.parsers.base import ParseResult, UnifiedNode
from app.schemas.subscription import SubscriptionCreate, SubscriptionUpdate, SubscriptionUsageOut
from app.services.parser_service import ParserService

_USERINFO_PATTERN = re.compile(r"(upload|download|total|expire)\s*=\s*(-?\d+)", re.IGNORECASE)


def parse_subscription_userinfo(headers: httpx.Headers | Dict[str, str]) -> Optional[Dict[str, Optional[Any]]]:
    """Parse standard subscription-userinfo header into usage metrics."""
    raw = ""
    for k, v in headers.items():
        if k.lower() == "subscription-userinfo":
            raw = v
            break
    if not raw:
        return None

    parsed: Dict[str, int] = {}
    for match in _USERINFO_PATTERN.finditer(raw):
        key = match.group(1).lower()
        try:
            parsed[key] = int(match.group(2))
        except ValueError:
            continue

    if not parsed:
        return None

    upload = parsed.get("upload")
    download = parsed.get("download")
    total = parsed.get("total")
    remaining: Optional[int] = None
    if total is not None and (upload is not None or download is not None):
        used = (upload or 0) + (download or 0)
        remaining = max(total - used, 0)

    expire_at: Optional[datetime] = None
    expire_ts = parsed.get("expire")
    if expire_ts and expire_ts > 0:
        try:
            expire_at = datetime.fromtimestamp(expire_ts, tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            expire_at = None

    return {
        "upload_bytes": upload,
        "download_bytes": download,
        "total_bytes": total,
        "remaining_bytes": remaining,
        "expire_at": expire_at,
    }


def format_bytes(num_bytes: Optional[int]) -> str:
    if num_bytes is None:
        return "暂无数据"
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(value) < 1024.0:
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{value:.2f} PB"


def build_usage_out(subscription_id: int, record: Optional[SubscriptionUsage]) -> SubscriptionUsageOut:
    if record is None:
        return SubscriptionUsageOut(
            subscription_id=subscription_id,
            source="none",
            has_data=False,
            display_text="暂无数据",
        )
    parts: List[str] = []
    if record.total_bytes is not None:
        used = (record.upload_bytes or 0) + (record.download_bytes or 0)
        parts.append(f"已用 {format_bytes(used)} / 总计 {format_bytes(record.total_bytes)}")
    elif record.upload_bytes is not None or record.download_bytes is not None:
        used = (record.upload_bytes or 0) + (record.download_bytes or 0)
        parts.append(f"已用 {format_bytes(used)}")
    if record.remaining_bytes is not None:
        parts.append(f"剩余 {format_bytes(record.remaining_bytes)}")
    if record.expire_at is not None:
        parts.append(f"到期 {record.expire_at.strftime('%Y-%m-%d')}")

    return SubscriptionUsageOut(
        id=record.id,
        subscription_id=subscription_id,
        upload_bytes=record.upload_bytes,
        download_bytes=record.download_bytes,
        total_bytes=record.total_bytes,
        remaining_bytes=record.remaining_bytes,
        expire_at=record.expire_at,
        source=record.source,
        has_data=True,
        display_text=" | ".join(parts) if parts else "暂无数据",
        recorded_at=record.recorded_at,
    )


async def fetch_subscription_content(url: str) -> Tuple[str, httpx.Headers]:
    """
    Download subscription content safely with SSRF checks, manual redirect validation,
    and strict size/timeout limits.
    """
    settings = get_settings()
    current_url = url
    headers = {
        "User-Agent": "MySubManager/1.0 (clash.meta; sing-box)",
        "Accept": "text/plain, application/yaml, application/json, */*",
    }

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(settings.subscription_fetch_timeout),
        follow_redirects=False,
        trust_env=False,
    ) as client:
        for hop in range(settings.subscription_max_redirects + 1):
            validated_url, _ = validate_subscription_url(current_url)

            async with client.stream("GET", validated_url, headers=headers) as resp:
                if resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("location")
                    if not location:
                        raise ValueError("Redirect response missing Location header")
                    if hop >= settings.subscription_max_redirects:
                        raise SSRFError("Exceeded maximum allowed HTTP redirects")
                    current_url = urljoin(validated_url, location)
                    continue

                if resp.status_code >= 400:
                    raise ValueError(f"Subscription endpoint returned HTTP {resp.status_code}")

                content_len = resp.headers.get("content-length")
                if content_len and content_len.isdigit():
                    if int(content_len) > settings.subscription_max_bytes:
                        raise ValueError("Subscription response exceeds maximum allowed size")

                chunks: List[bytes] = []
                total_read = 0
                async for chunk in resp.aiter_bytes():
                    total_read += len(chunk)
                    if total_read > settings.subscription_max_bytes:
                        raise ValueError("Subscription response exceeds maximum allowed size")
                    chunks.append(chunk)

                body = b"".join(chunks).decode("utf-8", errors="replace")
                return body, resp.headers

    raise ValueError("Failed to fetch subscription content")


class SubscriptionService:
    def __init__(self, crypto: Optional[CryptoManager] = None) -> None:
        self.crypto = crypto or CryptoManager()
        self.parser_service = ParserService()

    def create_subscription(self, db: Session, user: User, data: SubscriptionCreate) -> Subscription:
        normalized_url, _ = validate_subscription_url(data.url, resolve_dns=False)
        encrypted = self.crypto.encrypt(normalized_url)
        masked = mask_url(normalized_url)
        now = datetime.now(timezone.utc)
        next_update = (
            now + timedelta(minutes=data.update_interval)
            if data.auto_update and data.update_interval > 0
            else None
        )

        sub = Subscription(
            user_id=user.id,
            name=data.name.strip(),
            url_encrypted=encrypted,
            url_masked=masked,
            status="pending",
            update_interval=data.update_interval,
            auto_update=data.auto_update,
            enabled=data.enabled,
            next_update_at=next_update,
        )
        db.add(sub)
        db.commit()
        db.refresh(sub)
        return sub

    def update_subscription(self, db: Session, sub: Subscription, data: SubscriptionUpdate) -> Subscription:
        if data.name is not None:
            sub.name = data.name.strip()
        if data.url is not None:
            normalized_url, _ = validate_subscription_url(data.url, resolve_dns=False)
            sub.url_encrypted = self.crypto.encrypt(normalized_url)
            sub.url_masked = mask_url(normalized_url)
        if data.update_interval is not None:
            sub.update_interval = data.update_interval
        if data.auto_update is not None:
            sub.auto_update = data.auto_update
        if data.enabled is not None:
            sub.enabled = data.enabled

        if sub.auto_update and sub.update_interval > 0 and sub.enabled:
            base_time = sub.last_updated_at or datetime.now(timezone.utc)
            sub.next_update_at = base_time + timedelta(minutes=sub.update_interval)
        else:
            sub.next_update_at = None

        db.commit()
        db.refresh(sub)
        return sub

    def delete_subscription(self, db: Session, sub: Subscription) -> None:
        db.delete(sub)
        db.commit()

    async def refresh_subscription(
        self,
        db: Session,
        sub: Subscription,
        *,
        trigger_type: str = "manual",
        fetcher=None,
    ) -> Tuple[Subscription, UpdateTask, List[str]]:
        """
        Fetch, parse, and transactionally sync nodes for a subscription.
        Preserves existing valid nodes if download or parsing fails.
        """
        fetch_fn = fetcher or fetch_subscription_content
        task = UpdateTask(
            subscription_id=sub.id,
            trigger_type=trigger_type,
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        db.add(task)
        sub.status = "updating"
        db.commit()
        db.refresh(task)

        warnings: List[str] = []
        try:
            raw_url = self.crypto.decrypt(sub.url_encrypted)
            content, headers = await fetch_fn(raw_url)
            parse_result: ParseResult = self.parser_service.detect_and_parse(content)
            warnings = list(parse_result.warnings)

            usage_info = parse_subscription_userinfo(headers)
            added, updated, total = self._sync_nodes_transactionally(db, sub, parse_result.nodes)

            now = datetime.now(timezone.utc)
            is_expired = False
            if usage_info is not None:
                usage_rec = SubscriptionUsage(
                    subscription_id=sub.id,
                    upload_bytes=usage_info["upload_bytes"],
                    download_bytes=usage_info["download_bytes"],
                    total_bytes=usage_info["total_bytes"],
                    remaining_bytes=usage_info["remaining_bytes"],
                    expire_at=usage_info["expire_at"],
                    source="subscription-userinfo",
                    recorded_at=now,
                )
                db.add(usage_rec)
                if usage_info["expire_at"] is not None and usage_info["expire_at"] <= now:
                    is_expired = True

            sub.status = "expired" if is_expired else "success"
            sub.node_count = total
            sub.last_error = None
            sub.last_updated_at = now
            sub.retry_count = 0
            if sub.auto_update and sub.update_interval > 0 and sub.enabled:
                sub.next_update_at = now + timedelta(minutes=sub.update_interval)

            task.status = "success"
            task.detected_format = parse_result.format_name
            task.nodes_total = total
            task.nodes_added = added
            task.nodes_updated = updated
            task.finished_at = now

            db.commit()
            db.refresh(sub)
            db.refresh(task)
            return sub, task, warnings
        except Exception as exc:
            db.rollback()
            safe_error = redact_sensitive(str(exc)) or "Subscription update failed"
            now = datetime.now(timezone.utc)

            # Re-fetch persistent rows after rollback and record failure without touching existing nodes
            sub_db = db.query(Subscription).filter(Subscription.id == sub.id).first()
            task_db = db.query(UpdateTask).filter(UpdateTask.id == task.id).first()
            if sub_db is not None:
                sub_db.status = "failed"
                sub_db.last_error = safe_error[:1000]
                sub_db.retry_count = (sub_db.retry_count or 0) + 1
                if sub_db.auto_update and sub_db.update_interval > 0 and sub_db.enabled:
                    # Exponential backoff retry in minutes (5, 15, 30, capped by update_interval)
                    backoff_mins = min(5 * (2 ** min(sub_db.retry_count - 1, 3)), max(sub_db.update_interval, 5))
                    sub_db.next_update_at = now + timedelta(minutes=backoff_mins)
            if task_db is not None:
                task_db.status = "failed"
                task_db.error_message = safe_error[:1000]
                task_db.finished_at = now
            db.commit()
            if sub_db is not None:
                db.refresh(sub_db)
            if task_db is not None:
                db.refresh(task_db)
            return sub_db or sub, task_db or task, warnings

    def _sync_nodes_transactionally(
        self,
        db: Session,
        sub: Subscription,
        parsed_nodes: List[UnifiedNode],
    ) -> Tuple[int, int, int]:
        """Synchronize subscription nodes inside the active DB transaction."""
        existing_nodes = db.query(Node).filter(Node.subscription_id == sub.id).all()
        existing_by_fp: Dict[str, List[Node]] = {}
        for node in existing_nodes:
            existing_by_fp.setdefault(node.fingerprint, []).append(node)

        kept_ids = set()
        added = 0
        updated = 0

        for u_node in parsed_nodes:
            fp = u_node.fingerprint()
            cred_enc = self.crypto.encrypt(json.dumps(u_node.credentials, ensure_ascii=False))
            params_str = json.dumps(u_node.params, ensure_ascii=False)

            bucket = existing_by_fp.get(fp)
            if bucket:
                db_node = bucket.pop(0)
                db_node.name = u_node.name
                db_node.server = u_node.server
                db_node.port = u_node.port
                db_node.protocol = u_node.protocol
                db_node.region = u_node.region
                db_node.credentials_encrypted = cred_enc
                db_node.params_json = params_str
                kept_ids.add(db_node.id)
                updated += 1
            else:
                db_node = Node(
                    subscription_id=sub.id,
                    user_id=sub.user_id,
                    name=u_node.name,
                    server=u_node.server,
                    port=u_node.port,
                    protocol=u_node.protocol,
                    region=u_node.region,
                    enabled=True,
                    status="untested",
                    fingerprint=fp,
                    credentials_encrypted=cred_enc,
                    params_json=params_str,
                )
                db.add(db_node)
                db.flush()
                kept_ids.add(db_node.id)
                added += 1

        for old_node in existing_nodes:
            if old_node.id not in kept_ids:
                db.delete(old_node)

        db.flush()
        return added, updated, len(parsed_nodes)

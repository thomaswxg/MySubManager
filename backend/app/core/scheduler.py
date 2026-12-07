from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Set

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import DATA_DIR, get_settings
from app.database.database import SessionLocal
from app.database.models import Subscription
from app.services.subscription_service import SubscriptionService

logger = logging.getLogger("mysub.scheduler")


class SubscriptionScheduler:
    """Single-instance background scheduler for periodic subscription updates."""

    def __init__(self) -> None:
        self._scheduler: Optional[AsyncIOScheduler] = None
        self._running_subs: Set[int] = set()
        self._mutex = asyncio.Lock()
        self._lock_fh = None
        self._is_leader = False

    def _acquire_process_lock(self) -> bool:
        """Ensure only one worker process runs the scheduler on the host."""
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        lock_path = DATA_DIR / ".scheduler.lock"
        try:
            fh = open(lock_path, "a+")
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._lock_fh = fh
            return True
        except OSError:
            return False

    def _release_process_lock(self) -> None:
        if self._lock_fh is not None:
            try:
                if os.name == "nt":
                    import msvcrt

                    self._lock_fh.seek(0)
                    msvcrt.locking(self._lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self._lock_fh.fileno(), fcntl.LOCK_UN)
                self._lock_fh.close()
            except OSError:
                pass
            self._lock_fh = None

    def start(self) -> None:
        settings = get_settings()
        if not settings.enable_scheduler or self._scheduler is not None:
            return

        if not self._acquire_process_lock():
            logger.info("Another process holds the scheduler lock; skipping scheduler startup.")
            return

        self._is_leader = True
        self._scheduler = AsyncIOScheduler(timezone="UTC")
        self._scheduler.add_job(
            self.run_due_updates,
            trigger="interval",
            seconds=max(10, settings.scheduler_poll_seconds),
            id="subscription_auto_update",
            max_instances=1,
            coalesce=True,
        )
        self._scheduler.start()
        logger.info("Subscription scheduler started (poll=%ss)", settings.scheduler_poll_seconds)

    def shutdown(self) -> None:
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None
        if self._is_leader:
            self._release_process_lock()
            self._is_leader = False

    def status(self) -> dict:
        settings = get_settings()
        return {
            "enabled": settings.enable_scheduler,
            "running": bool(self._scheduler and self._scheduler.running),
            "is_leader": self._is_leader,
            "poll_seconds": settings.scheduler_poll_seconds,
            "active_subscription_ids": sorted(self._running_subs),
        }

    async def run_due_updates(self) -> int:
        if self._mutex.locked():
            return 0
        async with self._mutex:
            db = SessionLocal()
            updated_count = 0
            try:
                now = datetime.now(timezone.utc)
                due_subs = (
                    db.query(Subscription)
                    .filter(
                        Subscription.enabled.is_(True),
                        Subscription.auto_update.is_(True),
                        Subscription.update_interval > 0,
                    )
                    .all()
                )
                service = SubscriptionService()
                for sub in due_subs:
                    next_at = sub.next_update_at
                    if next_at is not None and next_at.tzinfo is None:
                        next_at = next_at.replace(tzinfo=timezone.utc)
                    if next_at is not None and next_at > now:
                        continue
                    if sub.id in self._running_subs:
                        continue

                    self._running_subs.add(sub.id)
                    try:
                        trigger = "retry" if (sub.retry_count or 0) > 0 else "scheduled"
                        await service.refresh_subscription(db, sub, trigger_type=trigger)
                        updated_count += 1
                    except Exception as exc:
                        logger.warning("Scheduled update failed for subscription %s: %s", sub.id, type(exc).__name__)
                    finally:
                        self._running_subs.discard(sub.id)
            finally:
                db.close()
            return updated_count


scheduler_manager = SubscriptionScheduler()

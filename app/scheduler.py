"""Planification APScheduler (fuseau Europe/Zurich) : 4 scans par jour configurables."""
from __future__ import annotations

import logging
import re

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from . import config

log = logging.getLogger("veille.scheduler")
scheduler = AsyncIOScheduler(timezone=config.TZ)

_HM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def parse_times(raw: str) -> list[str]:
    """« 8:00, 12:00 » -> ['08:00', '12:00'] (invalides ignorés, doublons retirés, triés)."""
    out = []
    for part in re.split(r"[,;\s]+", raw or ""):
        m = _HM.match(part.strip())
        if m:
            out.append(f"{int(m.group(1)):02d}:{m.group(2)}")
    return sorted(set(out))


async def _scheduled_scan() -> None:
    from .scanner import run_scan

    await run_scan("scheduled")


def apply_schedule(times: list[str]) -> None:
    for job in scheduler.get_jobs():
        if job.id.startswith("scan_"):
            job.remove()
    for t in times:
        h, m = t.split(":")
        scheduler.add_job(_scheduled_scan, CronTrigger(hour=int(h), minute=int(m), timezone=config.TZ), id=f"scan_{t}",
                          replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=1800)
    log.info("Scans planifiés à %s (Europe/Zurich)", ", ".join(times))

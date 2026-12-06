"""`weekly.reports`: every active car's weekly health report (Phase 6). Monday 07:00 Lagos;
queued by `alerts.evaluate` after trips, so a quiet fleet queues nothing (ADR-008)."""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.registry import job
from app.services.alerts import weekly


@job(weekly.JOB, max_attempts=3)
async def weekly_reports(payload: dict, session: AsyncSession) -> None:
    run_at = datetime.fromisoformat(payload["for"]) if payload.get("for") else None
    await weekly.run(session, run_at)

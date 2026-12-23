"""APScheduler AsyncIOScheduler synced with PostgreSQL workflow schedules and task reminders."""
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.models.workflow import Workflow, WorkflowSchedule
from app.services.task_service import notify_upcoming_or_overdue_tasks
from app.services.workflows.engine import execute_workflow

logger = logging.getLogger(__name__)


class SchedulerManager:
    """Manages persistent APScheduler jobs backed by PostgreSQL workflow_schedules."""

    def __init__(self) -> None:
        settings = get_settings()
        self.scheduler = AsyncIOScheduler(timezone=settings.scheduler_timezone)
        self._started = False

    async def start(self) -> None:
        settings = get_settings()
        if not settings.scheduler_enabled or self._started:
            return

        self.scheduler.start()
        self._started = True

        # Background task deadline check every 60 seconds (independent of frontend!)
        self.scheduler.add_job(
            self._run_task_deadline_check,
            trigger="interval",
            seconds=60,
            id="satyzen_task_deadline_monitor",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        await self.sync_all_from_db()
        logger.info("APScheduler started and synced with PostgreSQL schedules.")

    async def shutdown(self) -> None:
        if self._started:
            self.scheduler.shutdown(wait=False)
            self._started = False
            logger.info("APScheduler shut down cleanly.")

    async def sync_all_from_db(self) -> None:
        """Load all enabled active workflow schedules from PostgreSQL on startup."""
        async with AsyncSessionLocal() as db:
            q = await db.execute(
                select(Workflow)
                .options(selectinload(Workflow.schedule))
                .where(Workflow.trigger_type == "scheduled", Workflow.status == "active")
            )
            workflows = q.scalars().all()
            for wf in workflows:
                if wf.schedule and wf.schedule.enabled:
                    await self.register_workflow_schedule(wf, wf.schedule, db)
            await db.commit()

    async def register_workflow_schedule(
        self,
        workflow: Workflow,
        schedule: WorkflowSchedule,
        db=None,
    ) -> Optional[datetime]:
        """Add or update a workflow cron job and update next_run_at in PostgreSQL."""
        job_id = f"workflow_{workflow.id}"
        trigger = CronTrigger.from_crontab(schedule.cron_expression, timezone=schedule.timezone or "UTC")
        next_fire = trigger.get_next_fire_time(None, datetime.now(timezone.utc))
        schedule.next_run_at = next_fire

        if self._started and schedule.enabled and workflow.status == "active":
            self.scheduler.add_job(
                self._execute_scheduled_workflow,
                trigger=trigger,
                args=[str(workflow.id), str(workflow.user_id)],
                id=job_id,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=300,
            )
        elif self._started:
            self.remove_workflow_schedule(workflow.id)

        if db is not None:
            await db.flush()
        return next_fire

    def remove_workflow_schedule(self, workflow_id: uuid.UUID) -> None:
        job_id = f"workflow_{workflow_id}"
        if self._started and self.scheduler.get_job(job_id):
            self.scheduler.remove_job(job_id)

    async def _execute_scheduled_workflow(self, workflow_id_str: str, user_id_str: str) -> None:
        """Invoked automatically by APScheduler even when no browser is open."""
        wf_id = uuid.UUID(workflow_id_str)
        u_id = uuid.UUID(user_id_str)
        slot_key = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        idem_key = f"sched:{wf_id}:{slot_key}"

        async with AsyncSessionLocal() as db:
            try:
                await execute_workflow(
                    db=db,
                    workflow_id=wf_id,
                    user_id=u_id,
                    trigger_source="scheduled",
                    idempotency_key=idem_key,
                )
                # Refresh next_run_at after firing
                sched_q = await db.execute(
                    select(WorkflowSchedule).where(WorkflowSchedule.workflow_id == wf_id)
                )
                sched = sched_q.scalar_one_or_none()
                if sched and sched.enabled:
                    trigger = CronTrigger.from_crontab(sched.cron_expression, timezone=sched.timezone or "UTC")
                    sched.next_run_at = trigger.get_next_fire_time(None, datetime.now(timezone.utc))
                    await db.commit()
            except Exception as exc:
                logger.exception("Scheduled execution failed for workflow %s: %s", wf_id, exc)

    async def _run_task_deadline_check(self) -> None:
        async with AsyncSessionLocal() as db:
            try:
                sent = await notify_upcoming_or_overdue_tasks(db)
                if sent:
                    logger.info("Sent %d task deadline reminder(s).", sent)
            except Exception as exc:
                logger.exception("Task deadline check failed: %s", exc)


scheduler_manager = SchedulerManager()

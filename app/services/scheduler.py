from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
import logging
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models import Profile, Role, TaskAssigneeRecord, TaskRecord, UserRole
from app.services.email import (
    send_task_daily_reminder_email,
    send_task_overdue_lead_alert,
)

logger = logging.getLogger(__name__)


def _find_leads_for_assignee(db: Session, _assignee_id: UUID) -> list[Profile]:
    """Find all active workspace Leads for organization-wide overdue task alerts."""
    return db.scalars(
        select(Profile)
        .join(UserRole, UserRole.user_id == Profile.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(func.lower(Role.name) == 'lead', Profile.is_active.is_(True))
        .distinct()
        .order_by(Profile.id)
    ).all()


def process_task_reminders(db: Session) -> dict[str, int]:
    """
    Checks all non-completed tasks:
    1. Daily 9 AM reminder: Sent to the assignee if the task is not Done.
    2. Overdue alert: If task due date is past and not Done, sends alert to the team Lead (or Admin).
    """
    settings = get_settings()
    try:
        tz = ZoneInfo(settings.app_timezone)
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")

    today = datetime.now(tz).date()

    # Query all active, incomplete tasks
    active_tasks = db.scalars(
        select(TaskRecord).where(TaskRecord.status != 'Done')
    ).all()

    reminders_sent = 0
    overdue_alerts_sent = 0

    for task in active_tasks:
        assignees = db.scalars(
            select(Profile)
            .join(TaskAssigneeRecord, TaskAssigneeRecord.user_id == Profile.id)
            .where(TaskAssigneeRecord.task_id == task.id)
            .order_by(TaskAssigneeRecord.created_at, Profile.id)
        ).all()
        if not assignees:
            primary = db.get(Profile, task.assigned_to_id)
            assignees = [primary] if primary else []
        assignees = [assignee for assignee in assignees if assignee.is_active and assignee.email]
        if not assignees:
            continue

        due_date_str = task.due_date.isoformat() if task.due_date else 'No due date set'
        is_overdue = bool(task.due_date and task.due_date < today)

        # 1. Send daily reminder to the assigned employee
        if task.due_date:
            days_diff = (task.due_date - today).days
            if days_diff < 0:
                days_left_str = f"Overdue by {abs(days_diff)} day(s)"
            elif days_diff == 0:
                days_left_str = "Due today"
            else:
                days_left_str = f"{days_diff} day(s) remaining"
        else:
            days_left_str = "Open / Ongoing"

        for assignee in assignees:
            try:
                send_task_daily_reminder_email(
                    recipient=assignee.email,
                    full_name=assignee.name,
                    task_title=task.title,
                    due_date=due_date_str,
                    days_left_str=days_left_str,
                )
                reminders_sent += 1
                logger.info("Sent daily reminder for task %s to %s", task.id, assignee.email)
            except Exception:
                logger.exception("Failed to send daily reminder for task %s to %s", task.id, assignee.email)

        # 2. If overdue, notify the lead / creator
        if is_overdue:
            notified: set[UUID] = set()
            for assignee in assignees:
                leads = _find_leads_for_assignee(db, assignee.id)
                assigner = db.get(Profile, task.assigned_by_id)
                if assigner and assigner.is_active and assigner.id != assignee.id:
                    if assigner.id not in {lead.id for lead in leads}:
                        leads.append(assigner)

                for lead in leads:
                    if not lead.email or lead.id == assignee.id or lead.id in notified:
                        continue
                    notified.add(lead.id)
                    try:
                        send_task_overdue_lead_alert(
                            recipient=lead.email,
                            lead_name=lead.name,
                            assignee_name=assignee.name,
                            task_title=task.title,
                            due_date=due_date_str,
                        )
                        overdue_alerts_sent += 1
                        logger.info("Sent overdue alert for task %s to lead %s", task.id, lead.email)
                    except Exception:
                        logger.exception("Failed to send overdue alert for task %s to lead %s", task.id, lead.email)

    return {"reminders_sent": reminders_sent, "overdue_alerts_sent": overdue_alerts_sent}


async def task_reminder_scheduler_loop() -> None:
    """
    Background loop that runs daily at 09:00 AM in the configured timezone (default Asia/Kolkata).
    """
    settings = get_settings()
    try:
        tz = ZoneInfo(settings.app_timezone)
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")

    logger.info("Task reminder scheduler started. Timezone: %s", tz)

    while True:
        try:
            now = datetime.now(tz)
            # Target 9:00 AM today
            target_time = now.replace(hour=9, minute=0, second=0, microsecond=0)
            if now >= target_time:
                # If 9:00 AM already passed today, target tomorrow 9:00 AM
                target_time += timedelta(days=1)

            seconds_to_wait = (target_time - now).total_seconds()
            logger.info("Next task reminder run scheduled at %s (in %.0f seconds)", target_time, seconds_to_wait)

            await asyncio.sleep(seconds_to_wait)

            # It is now 9:00 AM, execute reminders
            logger.info("Starting scheduled 9:00 AM daily task reminder check...")
            db = SessionLocal()
            try:
                stats = process_task_reminders(db)
                logger.info("Daily 9 AM reminders completed successfully: %s", stats)
            finally:
                db.close()

            # Prevent double execution within the same minute
            await asyncio.sleep(65)

        except asyncio.CancelledError:
            logger.info("Task reminder scheduler cancelled.")
            break
        except Exception:
            logger.exception("Unexpected error in task reminder scheduler loop. Retrying in 60s...")
            await asyncio.sleep(60)


async def daily_update_reminder_scheduler_loop() -> None:
    """Send the daily update reminder at 18:00 local time, including catch-up."""
    try:
        tz = ZoneInfo(get_settings().app_timezone or 'Asia/Kolkata')
    except ZoneInfoNotFoundError:
        tz = ZoneInfo('Asia/Kolkata')
    processed_today: date | None = None
    logger.info('Daily update reminder scheduler started. Timezone: %s', tz)

    while True:
        now = datetime.now(tz)
        cutoff = now.replace(hour=18, minute=0, second=0, microsecond=0)
        if now >= cutoff and processed_today != now.date():
            db = SessionLocal()
            try:
                from app.services.daily_update_reminders import process_daily_update_reminders

                stats = process_daily_update_reminders(db, now.date())
                processed_today = now.date()
                logger.info('Daily update reminders processed for %s: %s', now.date(), stats)
            except Exception:
                logger.exception('Daily update reminder run failed; retrying shortly')
                await asyncio.sleep(60)
            finally:
                db.close()
            continue

        next_run = cutoff if now < cutoff else (cutoff + timedelta(days=1))
        await asyncio.sleep(max(1, (next_run - now).total_seconds()))


async def attendance_finalization_scheduler_loop() -> None:
    """
    Background loop that runs daily attendance finalization at 20:00 (8:00 PM close time)
    in the configured timezone (Section 4.3). Evaluates daily hours, consecutive short hours,
    and dispatches notifications to responsible leads.
    """
    from app.services.attendance import finalize_daily_attendance

    settings = get_settings()
    try:
        tz = ZoneInfo(settings.app_timezone)
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")

    logger.info("Attendance finalization scheduler started. Timezone: %s", tz)

    while True:
        try:
            now = datetime.now(tz)
            # Target 20:00 (8:00 PM) today
            target_time = now.replace(hour=20, minute=0, second=0, microsecond=0)
            if now >= target_time:
                target_time += timedelta(days=1)

            seconds_to_wait = (target_time - now).total_seconds()
            logger.info("Next attendance finalization scheduled at %s (in %.0f seconds)", target_time, seconds_to_wait)

            await asyncio.sleep(seconds_to_wait)

            logger.info("Starting scheduled daily attendance finalization...")
            db = SessionLocal()
            try:
                stats = finalize_daily_attendance(db)
                logger.info("Daily attendance finalization completed: %s", stats)
            finally:
                db.close()

            await asyncio.sleep(65)

        except asyncio.CancelledError:
            logger.info("Attendance finalization scheduler cancelled.")
            break
        except Exception:
            logger.exception("Unexpected error in attendance finalization scheduler loop. Retrying in 60s...")
            await asyncio.sleep(60)


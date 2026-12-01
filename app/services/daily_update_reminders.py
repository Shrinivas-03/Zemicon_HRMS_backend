from __future__ import annotations

import logging
import re
from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import (
    DailyUpdate,
    DailyUpdateReminderDelivery,
    Profile,
    Role,
    UserAccount,
    UserRole,
)
from app.services.email import send_daily_update_reminder_email

logger = logging.getLogger(__name__)
_EMAIL_LIKE = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')


def process_daily_update_reminders(db: Session, work_date: date) -> dict[str, int]:
    """Attempt one reminder per active Employee or Lead lacking a daily update.

    The unique ledger row is committed before contacting Resend. This gives
    multiple API workers an at-most-once claim per employee and work date. A
    provider failure is retained as a failed attempt and is not retried that
    day, since a retry after an ambiguous network failure could send twice.
    """
    recipients = db.execute(
        select(Profile, UserAccount.email)
        .join(UserAccount, UserAccount.id == Profile.id)
        .join(UserRole, UserRole.user_id == Profile.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            Profile.is_active.is_(True),
            UserAccount.is_active.is_(True),
            func.lower(Role.name).in_(('employee', 'lead')),
            func.lower(Profile.email) == func.lower(UserAccount.email),
            ~exists(select(DailyUpdate.id).where(
                DailyUpdate.author_id == Profile.id,
                DailyUpdate.work_date == work_date,
            )),
        )
        .distinct()
        .order_by(Profile.id)
    ).all()

    stats = {'eligible': 0, 'sent': 0, 'failed': 0, 'skipped': 0}
    for profile, account_email in recipients:
        recipient = (account_email or '').strip()
        if not _EMAIL_LIKE.fullmatch(recipient):
            stats['skipped'] += 1
            continue
        stats['eligible'] += 1

        claim_id = db.scalar(
            pg_insert(DailyUpdateReminderDelivery)
            .values(
                id=uuid4(),
                user_id=profile.id,
                work_date=work_date,
                status='claimed',
                claimed_at=datetime.now(timezone.utc),
            )
            .on_conflict_do_nothing(constraint='uq_daily_update_reminders_user_date')
            .returning(DailyUpdateReminderDelivery.id)
        )
        if claim_id is None:
            db.rollback()
            stats['skipped'] += 1
            continue

        # Commit the claim first so parallel workers cannot send a duplicate.
        db.commit()

        try:
            # The daily-update route locks Profile before saving. Hold both
            # account rows while rechecking so a concurrent submission or
            # deactivation cannot slip between this check and the send attempt.
            locked_profile = db.scalar(
                select(Profile).where(Profile.id == profile.id).with_for_update()
            )
            locked_account = db.scalar(
                select(UserAccount).where(UserAccount.id == profile.id).with_for_update()
            )
            still_employee = db.scalar(
                select(UserRole.user_id)
                .join(Role, Role.id == UserRole.role_id)
                .where(UserRole.user_id == profile.id, func.lower(Role.name).in_(('employee', 'lead')))
                .with_for_update()
                .limit(1)
            )
            has_update = db.scalar(select(DailyUpdate.id).where(
                DailyUpdate.author_id == profile.id,
                DailyUpdate.work_date == work_date,
            ))
            delivery = db.get(DailyUpdateReminderDelivery, claim_id)
            if delivery is None:
                db.rollback()
                stats['skipped'] += 1
                continue
            if (
                has_update
                or not locked_profile
                or not locked_profile.is_active
                or not locked_account
                or not locked_account.is_active
                or locked_profile.email.casefold() != locked_account.email.casefold()
                or not still_employee
                or not _EMAIL_LIKE.fullmatch(locked_account.email.strip())
            ):
                delivery.status = 'skipped'
                delivery.finished_at = datetime.now(timezone.utc)
                db.commit()
                stats['skipped'] += 1
                continue

            send_daily_update_reminder_email(
                recipient=locked_account.email.strip(),
                full_name=locked_profile.name,
                work_date=work_date.isoformat(),
            )
            delivery.status = 'sent'
            delivery.finished_at = datetime.now(timezone.utc)
            db.commit()
            stats['sent'] += 1
        except Exception as exc:
            db.rollback()
            delivery = db.get(DailyUpdateReminderDelivery, claim_id)
            if delivery is not None:
                delivery.status = 'failed'
                delivery.failure_reason = str(exc)[:1000]
                delivery.finished_at = datetime.now(timezone.utc)
                db.commit()
            logger.exception('Daily update reminder delivery failed for profile %s', profile.id)
            stats['failed'] += 1

    return stats

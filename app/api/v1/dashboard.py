from __future__ import annotations

from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, exists, func, or_, select, true
from sqlalchemy.orm import Session

from app.api.dependencies import Principal, get_principal
from app.core.config import get_settings
from app.db.session import get_db
from app.models import (
    LeaveRequest,
    Meeting,
    MeetingAttendee,
    Profile,
    Role,
    TaskRecord,
    TeamMembership,
    UserRole,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
def dashboard_summary(
    view: Literal["admin", "lead", "employee"],
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict[str, int | None]:
    """Return counts for the requested workspace role, limited to its data scope."""
    if view not in {role.casefold() for role in user.roles}:
        raise HTTPException(403, "The selected dashboard role is not assigned to this account")

    try:
        today = datetime.now(ZoneInfo(get_settings().app_timezone)).date()
    except Exception:
        today = datetime.now(ZoneInfo("Asia/Kolkata")).date()

    employee_count: int | None = None
    team_member_count: int | None = None

    if view == "admin":
        employee_role_users = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
            func.lower(Role.name) == "employee"
        )
        management_role_users = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
            func.lower(Role.name).in_(("admin", "lead"))
        )
        employee_count = db.scalar(
            select(func.count(func.distinct(Profile.id))).where(
                Profile.is_active.is_(True),
                Profile.id.in_(employee_role_users),
                Profile.id.not_in(management_role_users),
            )
        ) or 0
        task_scope = true()
        leave_scope = true()
        meeting_scope = true()
    elif view == "lead":
        team_user_ids = select(TeamMembership.user_id).where(
            TeamMembership.team_id.in_(user.lead_team_ids)
        )
        team_member_count = db.scalar(
            select(func.count(func.distinct(Profile.id))).where(
                Profile.is_active.is_(True),
                Profile.id.in_(team_user_ids),
                Profile.id != user.id,
            )
        ) or 0
        task_scope = or_(
            TaskRecord.assigned_to_id.in_(team_user_ids),
            TaskRecord.assigned_by_id == user.id,
        )
        leave_scope = LeaveRequest.team_id.in_(user.lead_team_ids)
        # Leads can read meetings in the workspace under the existing meeting access rules.
        meeting_scope = true()
    else:
        task_scope = TaskRecord.assigned_to_id == user.id
        leave_scope = LeaveRequest.employee_id == user.id
        public_meeting = and_(
            Meeting.status == "Published",
            Meeting.is_hidden.is_(False),
        )
        invited_to_meeting = exists(
            select(MeetingAttendee.id).where(
                MeetingAttendee.meeting_id == Meeting.id,
                MeetingAttendee.user_id == user.id,
            )
        )
        meeting_scope = or_(public_meeting, Meeting.created_by == user.id, invited_to_meeting)

    active_task_count = db.scalar(
        select(func.count(TaskRecord.id)).where(task_scope, TaskRecord.status != "Done")
    ) or 0
    overdue_task_count = db.scalar(
        select(func.count(TaskRecord.id)).where(
            task_scope,
            TaskRecord.status != "Done",
            TaskRecord.due_date.is_not(None),
            TaskRecord.due_date < today,
        )
    ) or 0
    pending_leave_count = db.scalar(
        select(func.count(LeaveRequest.id)).where(leave_scope, LeaveRequest.status == "pending")
    ) or 0
    meetings_today_count = db.scalar(
        select(func.count(Meeting.id)).where(
            meeting_scope,
            Meeting.date == today,
            Meeting.archived_at.is_(None),
        )
    ) or 0

    return {
        "employee_count": employee_count,
        "team_member_count": team_member_count,
        "pending_leave_count": pending_leave_count,
        "active_task_count": active_task_count,
        "overdue_task_count": overdue_task_count,
        "meetings_today_count": meetings_today_count,
    }

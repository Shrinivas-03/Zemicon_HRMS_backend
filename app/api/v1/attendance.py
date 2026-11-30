from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.dependencies import (
    Principal,
    get_principal,
    require_admin,
    require_lead_or_admin,
)
from app.db.session import get_db
from app.services.attendance import (
    finalize_daily_attendance,
    get_current_date,
    get_employee_attendance_history,
    get_organization_attendance_overview,
    get_team_attendance_overview,
    get_today_attendance,
    record_entry,
    record_exit,
)

router = APIRouter(prefix="/attendance", tags=["attendance"])


@router.get("/today")
def get_today_status(
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """Retrieve today's attendance record and clock-in/out status for the logged-in employee."""
    return get_today_attendance(db, user.id)


@router.post("/entry")
def clock_in(
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """Record daily clock-in (Entry). Only 1 entry is permitted per employee per day."""
    return record_entry(db, user.id)


@router.post("/exit")
def clock_out(
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """
    Record daily clock-out (Exit) and calculate daily working time.
    Prevents exit before entry. Only 1 exit is permitted per day.
    """
    return record_exit(db, user.id)


@router.get("/my-history")
def get_my_attendance_history(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """
    Retrieve employee's own daily working hours, total hours over selected date range,
    and days below the 9-hour requirement.
    """
    today = get_current_date()
    if end_date is None:
        end_date = today
    if start_date is None:
        start_date = end_date - timedelta(days=30)

    return get_employee_attendance_history(db, user.id, start_date, end_date)


@router.get("/team")
def get_team_attendance(
    target_date: Optional[date] = Query(default=None),
    user: Principal = Depends(require_lead_or_admin),
    db: Session = Depends(get_db),
):
    """
    Leads view attendance reports and analytics for their teams.
    Admins can also view team reports.
    """
    if target_date is None:
        target_date = get_current_date()

    team_ids = list(user.lead_team_ids)
    if not team_ids and "Admin" in user.roles:
        # Admin can view all teams if not explicitly a lead of a specific team
        from app.models import Team
        from sqlalchemy import select
        all_teams = db.scalars(select(Team.id)).all()
        team_ids = list(all_teams)

    return get_team_attendance_overview(db, team_ids, target_date)


@router.get("/organization")
def get_organization_attendance(
    target_date: Optional[date] = Query(default=None),
    user: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admins view attendance reports and analytics for all employees across the organization."""
    if target_date is None:
        target_date = get_current_date()

    return get_organization_attendance_overview(db, target_date)


@router.post("/finalize")
def trigger_daily_finalization(
    target_date: Optional[date] = Query(default=None),
    user: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Finalize daily attendance records, calculate working hours, update analytics,
    and evaluate consecutive short-hours alert rule (<9h on 2 consecutive working days).
    """
    today = get_current_date()
    if target_date is not None and target_date != today:
        raise HTTPException(422, "Manual finalization is limited to today")
    target_date = today

    return finalize_daily_attendance(db, target_date)

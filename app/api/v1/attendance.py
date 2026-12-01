from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.dependencies import (
    Principal,
    get_principal,
    require_admin,
    require_lead_or_admin,
)
from app.db.session import get_db
from app.schemas.attendance import (
    AttendanceChallengeComplete,
    AttendanceChallengeCreate,
)
from app.services.attendance import (
    complete_attendance_challenge,
    create_attendance_challenge,
    finalize_daily_attendance,
    get_attendance_challenge_status,
    get_current_date,
    get_employee_attendance_history,
    get_organization_attendance_overview,
    get_team_attendance_overview,
    get_today_attendance,
)

router = APIRouter(prefix="/attendance", tags=["attendance"])
MAX_ATTENDANCE_QR_COMPLETION_BODY_BYTES = 8 * 1024


@router.get("/today")
def get_today_status(
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """Retrieve today's attendance record and clock-in/out status for the logged-in employee."""
    return get_today_attendance(db, user.id)


@router.post("/challenges")
def create_attendance_qr(
    request: AttendanceChallengeCreate,
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """Create a short-lived QR challenge from the signed-in employee's desktop."""
    if 'Admin' in user.roles:
        raise HTTPException(403, 'Admins cannot record personal attendance')
    return create_attendance_challenge(db, user.id, request.action)


@router.get("/challenges/{challenge_id}/status")
def get_attendance_qr_status(
    challenge_id: UUID,
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    """Return only the signed-in owner's status for a QR challenge."""
    return get_attendance_challenge_status(db, user.id, challenge_id)


@router.post(
    "/challenges/complete",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["challenge_token", "location"],
                        "properties": {
                            "challenge_token": {
                                "type": "string",
                                "minLength": 40,
                                "maxLength": 100,
                            },
                            "location": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["latitude", "longitude", "accuracy_meters"],
                                "properties": {
                                    "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                                    "longitude": {"type": "number", "minimum": -180, "maximum": 180},
                                    "accuracy_meters": {"type": "number", "minimum": 0, "maximum": 100},
                                },
                            },
                        },
                    },
                },
            },
        },
    },
)
async def complete_attendance_qr(request: Request, db: Session = Depends(get_db)):
    """Public one-time QR capability endpoint; its random token is the authorization."""
    raw_body = bytearray()
    async for chunk in request.stream():
        if len(raw_body) + len(chunk) > MAX_ATTENDANCE_QR_COMPLETION_BODY_BYTES:
            raise HTTPException(413, "Attendance QR request body is too large")
        raw_body.extend(chunk)

    try:
        body = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(400, "A valid JSON request body is required") from None

    try:
        payload = AttendanceChallengeComplete.model_validate(body)
    except ValidationError as exc:
        errors = [
            {
                "loc": ["body", *error["loc"]],
                "msg": error["msg"],
                "type": error["type"],
            }
            for error in exc.errors()
        ]
        raise HTTPException(422, detail=errors) from None

    return complete_attendance_challenge(
        db,
        payload.challenge_token,
        payload.location.model_dump(),
    )


@router.post("/entry")
def clock_in(
    user: Principal = Depends(get_principal),
):
    """Prevent bypassing the office QR verification with a direct API request."""
    del user
    raise HTTPException(410, 'Start clock-in from the workspace and scan its QR code')


@router.post("/exit")
def clock_out(
    user: Principal = Depends(get_principal),
):
    """Prevent bypassing the office QR verification with a direct API request."""
    del user
    raise HTTPException(410, 'Start clock-out from the workspace and scan its QR code')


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


@router.get("/team", deprecated=True)
def get_team_attendance(
    target_date: Optional[date] = Query(default=None),
    user: Principal = Depends(require_lead_or_admin),
    db: Session = Depends(get_db),
):
    """Deprecated compatibility alias for organization-wide employee attendance."""
    if target_date is None:
        target_date = get_current_date()
    return get_team_attendance_overview(db, None, target_date)


@router.get("/organization")
def get_organization_attendance(
    target_date: Optional[date] = Query(default=None),
    user: Principal = Depends(require_lead_or_admin),
    db: Session = Depends(get_db),
):
    """Leads and Admins view organization-wide attendance reports and analytics."""
    if target_date is None:
        target_date = get_current_date()

    return get_organization_attendance_overview(
        db, target_date, employee_only='Admin' not in user.roles,
    )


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

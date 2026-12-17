from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, EmailStr, ValidationError
from sqlalchemy.orm import Session

from app.api.dependencies import (
    Principal,
    get_principal,
    require_admin,
    require_lead_or_admin,
)
from app.db.session import get_db
from app.schemas.attendance import (
    AdminMissingCheckinRequest,
    AdminMissingCheckoutRequest,
    AttendanceChallengeComplete,
    AttendanceChallengeCreate,
)
from app.services.attendance import (
    add_missing_checkin,
    add_missing_checkout,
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
from app.services.attendance_exclusions import (
    add_attendance_exclusion,
    list_attendance_exclusions,
    remove_attendance_exclusion,
    require_attendance_enabled,
)

router = APIRouter(prefix="/attendance", tags=["attendance"])
MAX_ATTENDANCE_QR_COMPLETION_BODY_BYTES = 8 * 1024


class AttendanceExclusionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr


def require_attendance_viewer(
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Principal:
    require_attendance_enabled(db, user.id)
    return user


@router.get("/exclusions")
def get_attendance_exclusions(
    user: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return [{"email": email} for email in list_attendance_exclusions(db)]


@router.post("/exclusions", status_code=201)
def create_attendance_exclusion(
    data: AttendanceExclusionRequest,
    user: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    email = str(data.email).casefold()
    add_attendance_exclusion(db, email, get_current_date(), user.id)
    return {"email": email}


@router.delete("/exclusions", status_code=204)
def delete_attendance_exclusion(
    data: AttendanceExclusionRequest,
    user: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    remove_attendance_exclusion(db, str(data.email).casefold(), get_current_date(), user.id)


@router.get("/today")
def get_today_status(
    user: Principal = Depends(require_attendance_viewer),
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
    user: Principal = Depends(require_attendance_viewer),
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
    user: Principal = Depends(require_attendance_viewer),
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
    require_attendance_enabled(db, user.id)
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
    require_attendance_enabled(db, user.id)
    if target_date is None:
        target_date = get_current_date()

    return get_organization_attendance_overview(
        db, target_date, employee_only='Admin' not in user.roles,
    )


@router.post("/entries/{entry_id}/missing-checkout")
def create_missing_checkout(
    entry_id: UUID,
    data: AdminMissingCheckoutRequest,
    request: Request,
    user: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Add a missing checkout to an open attendance entry, with an audit record."""
    return add_missing_checkout(
        db,
        entry_id,
        data.exit_time,
        reason=data.reason,
        actor_id=user.id,
        ip_address=request.client.host if request.client else None,
    )


@router.post("/employees/{employee_id}/missing-checkin", status_code=201)
def create_missing_checkin(
    employee_id: UUID,
    data: AdminMissingCheckinRequest,
    request: Request,
    user: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Create a missing check-in with an audit record."""
    return add_missing_checkin(
        db,
        employee_id,
        data.target_date,
        data.entry_time,
        reason=data.reason,
        actor_id=user.id,
        ip_address=request.client.host if request.client else None,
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
    require_attendance_enabled(db, user.id)
    today = get_current_date()
    if target_date is not None and target_date != today:
        raise HTTPException(422, "Manual finalization is limited to today")
    target_date = today

    return finalize_daily_attendance(db, target_date)

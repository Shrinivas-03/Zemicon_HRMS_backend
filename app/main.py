import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from typing import List
from datetime import datetime, date, timedelta, timezone
from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.schemas.tasks import Task, TaskAssigneeOption, TaskCreateRequest, TaskUpdateRequest, TaskStatusChangeRequest, TaskCommentRequest, TaskStatus
from app.api.v1.leave import router as leave_router
from app.api.v1.access import router as access_router
from app.api.v1.auth import router as auth_router
from app.api.v1.meetings import router as meetings_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.attendance import router as attendance_router
from app.api.v1.reports import router as reports_router
from app.api.v1.daily_updates import router as daily_updates_router
from app.api.v1.community import router as community_router
from app.api.dependencies import Principal, get_principal, require_admin, require_lead_or_admin
from app.core.config import get_settings
from app.db.session import get_db
from app.schemas.meetings import ActionPointTaskCreate
from app.services.tasks import (
    add_workspace_task_comment,
    create_task_from_action_point,
    create_workspace_task,
    get_workspace_task,
    list_task_assignees,
    list_workspace_tasks,
    update_workspace_task,
    update_workspace_task_status,
)
from app.services.scheduler import (
    daily_update_reminder_scheduler_loop,
    process_task_reminders,
    task_reminder_scheduler_loop,
)
from app.services.notification_realtime import (
    notification_realtime_scheduler_loop,
    realtime_is_configured,
)
from app.models import AuditLog, Profile, Role, UserRole


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Task and daily-update reminders run here; attendance finalization runs in Celery Beat.
    reminder_task = asyncio.create_task(task_reminder_scheduler_loop())
    daily_update_reminder_task = asyncio.create_task(daily_update_reminder_scheduler_loop())
    realtime_task = None
    if get_settings().notification_realtime_enabled:
        if realtime_is_configured():
            realtime_task = asyncio.create_task(notification_realtime_scheduler_loop())
        else:
            logging.getLogger(__name__).warning(
                'Supabase Realtime is enabled but its server and JWT settings are incomplete'
            )
    yield
    reminder_task.cancel()
    daily_update_reminder_task.cancel()
    if realtime_task:
        realtime_task.cancel()
    try:
        await asyncio.gather(
            reminder_task, daily_update_reminder_task,
            *([realtime_task] if realtime_task else []),
            return_exceptions=True,
        )
    except asyncio.CancelledError:
        pass



app = FastAPI(title="Zemicon Workspace API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(leave_router, prefix="/api/v1")
app.include_router(access_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
app.include_router(meetings_router, prefix="/api/v1")
app.include_router(notifications_router, prefix="/api/v1")
app.include_router(dashboard_router, prefix="/api/v1")
app.include_router(attendance_router, prefix="/api/v1")
app.include_router(reports_router, prefix="/api/v1")
app.include_router(daily_updates_router, prefix="/api/v1")
app.include_router(community_router, prefix="/api/v1")


@app.post("/api/v1/tasks/trigger-reminders")
def trigger_task_reminders_now(
    principal: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Allow one workspace-wide manual reminder run every 15 minutes."""
    admin_ids = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
        func.lower(Role.name) == "admin"
    )
    db.scalars(
        select(Profile.id).where(Profile.id.in_(admin_ids)).order_by(Profile.id).with_for_update()
    ).all()

    now = datetime.now(timezone.utc)
    cooldown_since = now - timedelta(minutes=15)
    recent_run = db.scalar(
        select(AuditLog.id).where(
            AuditLog.action == "task_reminder_manual_trigger",
            AuditLog.created_at >= cooldown_since,
        ).limit(1)
    )
    if recent_run:
        raise HTTPException(429, "A workspace reminder run was triggered recently. Try again in 15 minutes.")

    audit = AuditLog(
        actor_id=principal.id,
        action="task_reminder_manual_trigger",
        record_type="task_reminder_run",
        record_id=None,
        details={"status": "started"},
    )
    db.add(audit)
    db.flush()
    stats = process_task_reminders(db)
    audit.details = {"status": "completed", **stats}
    db.commit()
    return {"status": "ok", "details": stats}



@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/tasks", response_model=List[Task])
def list_tasks(
    view: str = "all",
    status: str | None = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    return list_workspace_tasks(db, principal, view=view, status=status)


@app.get("/api/v1/tasks/summary")
def tasks_summary(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    tasks = list_workspace_tasks(db, principal)

    total = len(tasks)
    open_count = 0
    new_count = 0
    due_soon_count = 0
    overdue_count = 0
    completed_count = 0

    for t in tasks:
        if t.status == TaskStatus.NEW:
            new_count += 1
        if t.status in [TaskStatus.NEW, TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED]:
            open_count += 1
        if t.status == TaskStatus.DONE:
            completed_count += 1

        if t.status != TaskStatus.DONE and t.due_date:
            try:
                due = datetime.strptime(t.due_date, "%Y-%m-%d").date()
                today = date.today()
                if due < today:
                    overdue_count += 1
                elif 0 <= (due - today).days <= 2:
                    due_soon_count += 1
            except Exception:
                pass

    return {
        "total": total,
        "new": new_count,
        "open": open_count,
        "due_soon": due_soon_count,
        "overdue": overdue_count,
        "completed": completed_count,
    }


@app.post("/api/v1/tasks", response_model=Task)
def create_task(
    req: TaskCreateRequest,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    return create_workspace_task(db, req, principal, request)


@app.get("/api/v1/tasks/assignees", response_model=list[TaskAssigneeOption])
def get_task_assignees(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    return list_task_assignees(db)


@app.post("/api/v1/tasks/from-action-point/{action_point_id}", response_model=Task)
def create_task_from_mom_action_point(
    action_point_id: UUID,
    req: ActionPointTaskCreate,
    request: Request,
    principal: Principal = Depends(require_lead_or_admin),
    db: Session = Depends(get_db),
):
    return create_task_from_action_point(db, action_point_id, req, principal, request)


@app.get("/api/v1/tasks/{task_id}", response_model=Task)
def get_task_details(
    task_id: UUID,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    task = get_workspace_task(db, task_id, principal)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found or access restricted")
    return task


@app.patch("/api/v1/tasks/{task_id}", response_model=Task)
def update_task_details(
    task_id: UUID,
    req: TaskUpdateRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    return update_workspace_task(db, task_id, req, principal)


@app.patch("/api/v1/tasks/{task_id}/status", response_model=Task)
def update_status(
    task_id: UUID,
    req: TaskStatusChangeRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    if req.status == TaskStatus.DONE:
        if not req.completion_note or not req.completion_note.strip():
            raise HTTPException(status_code=400, detail="Mandatory completion note required when marking task as Done.")
        if not req.completion_result or not req.completion_result.strip():
            raise HTTPException(status_code=400, detail="Mandatory completion result outcome required when marking task as Done.")

    if req.status == TaskStatus.BLOCKED:
        if not req.blocker_reason or not req.blocker_reason.strip():
            raise HTTPException(status_code=400, detail="Issue or blocker details required when changing status to Blocked.")

    return update_workspace_task_status(db, task_id, req, principal)


@app.post("/api/v1/tasks/{task_id}/comments")
def add_task_comment(
    task_id: UUID,
    req: TaskCommentRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    if not req.comment.strip():
        raise HTTPException(status_code=400, detail="Comment cannot be empty")

    return add_workspace_task_comment(db, task_id, req.comment, principal)

import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from typing import List
from datetime import datetime, date, timedelta, timezone
from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.schemas.tasks import Task, TaskCreateRequest, TaskUpdateRequest, TaskStatusChangeRequest, TaskCommentRequest, TaskStatus, UserProfile, UserRole as TaskUserRole
from app.task_store import store
from app.api.v1.leave import router as leave_router
from app.api.v1.access import router as access_router
from app.api.v1.auth import router as auth_router
from app.api.v1.meetings import router as meetings_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.attendance import router as attendance_router
from app.api.v1.reports import router as reports_router
from app.api.v1.daily_updates import router as daily_updates_router
from app.api.dependencies import Principal, get_principal, require_admin, require_lead_or_admin
from app.core.config import get_settings
from app.db.session import get_db
from app.schemas.meetings import ActionPointTaskCreate
from app.services.tasks import create_task_from_action_point, create_workspace_task, update_workspace_task
from app.services.scheduler import task_reminder_scheduler_loop, process_task_reminders, attendance_finalization_scheduler_loop
from app.models import AuditLog, Profile, Role, UserRole


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start background scheduled workers (Section 4.3 & 9.1)
    reminder_task = asyncio.create_task(task_reminder_scheduler_loop())
    attendance_task = asyncio.create_task(attendance_finalization_scheduler_loop())
    yield
    reminder_task.cancel()
    attendance_task.cancel()
    try:
        await asyncio.gather(reminder_task, attendance_task, return_exceptions=True)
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



def get_current_user(principal: Principal = Depends(get_principal)) -> UserProfile:
    # Convert authenticated, database-backed roles for the legacy task store.
    role = TaskUserRole.ADMIN if 'Admin' in principal.roles else TaskUserRole.LEAD if 'Lead' in principal.roles else TaskUserRole.EMPLOYEE
    return UserProfile(id=str(principal.id), name=principal.name, email=principal.email, role=role)


def _can_change_task(task: Task, principal: Principal) -> bool:
    if {'Admin', 'Lead'} & principal.roles:
        return True
    return task.assigned_to_id == str(principal.id)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/tasks", response_model=List[Task])
async def list_tasks(
    view: str = "all",
    status: str | None = None,
    current_user: UserProfile = Depends(get_current_user),
):
    tasks = store.get_tasks_for_user(current_user.id, current_user.role)
    today = date.today()

    filtered = []
    for t in tasks:
        if status and t.status.value.lower() != str(status).lower():
            continue

        if view == "new":
            if t.status != TaskStatus.NEW:
                continue
        elif view == "open":
            if t.status not in [TaskStatus.NEW, TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED]:
                continue
        elif view == "completed":
            if t.status != TaskStatus.DONE:
                continue
        elif view == "due_soon":
            if t.status == TaskStatus.DONE or not t.due_date:
                continue
            try:
                due = datetime.strptime(t.due_date, "%Y-%m-%d").date()
                diff = (due - today).days
                if not (0 <= diff <= 2):
                    continue
            except Exception:
                continue
        elif view == "overdue":
            if t.status == TaskStatus.DONE or not t.due_date:
                continue
            try:
                due = datetime.strptime(t.due_date, "%Y-%m-%d").date()
                if due >= today:
                    continue
            except Exception:
                continue
        elif view == "my_tasks":
            if t.assigned_to_id != current_user.id and t.assigned_by_id != current_user.id:
                continue

        filtered.append(t)

    return filtered


@app.get("/api/v1/tasks/summary")
async def tasks_summary(
    current_user: UserProfile = Depends(get_current_user),
):
    tasks = store.get_tasks_for_user(current_user.id, current_user.role)
    today = date.today()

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
    principal: Principal = Depends(require_lead_or_admin),
    db: Session = Depends(get_db),
):
    return create_workspace_task(db, req, principal, request)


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
async def get_task_details(
    task_id: str,
    current_user: UserProfile = Depends(get_current_user),
):
    task = store.get_task_by_id(task_id, current_user.id, current_user.role)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found or access restricted")
    return task


@app.patch("/api/v1/tasks/{task_id}", response_model=Task)
def update_task_details(
    task_id: UUID,
    req: TaskUpdateRequest,
    request: Request,
    principal: Principal = Depends(require_lead_or_admin),
    db: Session = Depends(get_db),
):
    return update_workspace_task(db, task_id, req, principal, request)


@app.patch("/api/v1/tasks/{task_id}/status", response_model=Task)
async def update_status(
    task_id: str,
    req: TaskStatusChangeRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    current_user = get_current_user(principal)
    task = store.get_task_by_id(task_id, current_user.id, current_user.role)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found or access restricted")
    if not _can_change_task(task, principal):
        raise HTTPException(status_code=403, detail="You cannot change this task's status")

    if req.status == TaskStatus.DONE:
        if not req.completion_note or not req.completion_note.strip():
            raise HTTPException(status_code=400, detail="Mandatory completion note required when marking task as Done.")
        if not req.completion_result or not req.completion_result.strip():
            raise HTTPException(status_code=400, detail="Mandatory completion result outcome required when marking task as Done.")

    if req.status == TaskStatus.BLOCKED:
        if not req.blocker_reason or not req.blocker_reason.strip():
            raise HTTPException(status_code=400, detail="Issue or blocker details required when changing status to Blocked.")

    return store.update_task_status(task, req, current_user)


@app.post("/api/v1/tasks/{task_id}/comments")
async def add_task_comment(
    task_id: str,
    req: TaskCommentRequest,
    principal: Principal = Depends(get_principal),
):
    current_user = get_current_user(principal)
    task = store.get_task_by_id(task_id, current_user.id, current_user.role)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found or access restricted")
    if not _can_change_task(task, principal):
        raise HTTPException(status_code=403, detail="You cannot comment on this task")

    if not req.comment.strip():
        raise HTTPException(status_code=400, detail="Comment cannot be empty")

    return store.add_comment(task, req.comment, current_user)

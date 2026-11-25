from fastapi import FastAPI, HTTPException, Header, Query
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Optional
from datetime import datetime, date

from app.schemas.tasks import (
    Task, TaskCreateRequest, TaskUpdateRequest, TaskStatusChangeRequest,
    TaskCommentRequest, TaskStatus, UserProfile, UserRole, UserCreateRequest
)
from app.task_store import store
from app.api.v1.leave import router as leave_router
from app.core.config import get_settings

app = FastAPI(title="Zemicon Workspace API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(leave_router, prefix="/api/v1")


def get_current_user(
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default="admin")
) -> UserProfile:
    users = store.get_users()
    if x_user_id:
        user = store.get_user(x_user_id)
        if user:
            return user

    try:
        parsed_role = UserRole(x_user_role)
    except (ValueError, TypeError):
        parsed_role = UserRole.ADMIN

    for u in users:
        if u.role == parsed_role:
            return u

    # Bootstrap default admin profile if database has zero users
    default_admin = UserProfile(
        id="default-admin-1",
        name="Workspace Admin",
        email="admin@zemicon.com",
        role=parsed_role,
        department="Leadership",
        is_active=True
    )
    return default_admin


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/users", response_model=List[UserProfile])
async def list_users():
    return store.get_users()


@app.post("/api/v1/users", response_model=UserProfile)
async def add_user(
    req: UserCreateRequest,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default="admin")
):
    current_user = get_current_user(x_user_id, x_user_role)

    # Permission check (Sec 1.2 / 2.1 in Readme):
    # - Only Admins can add Lead or Admin roles.
    # - Leads can invite/add Employees only.
    # - Employees cannot add users.
    if current_user.role == UserRole.EMPLOYEE:
        raise HTTPException(status_code=403, detail="Employees do not have permission to invite or add users.")

    if current_user.role == UserRole.LEAD and req.role != UserRole.EMPLOYEE:
        raise HTTPException(
            status_code=403,
            detail="Leads can only invite Employees. Only Admins can create or assign Lead and Admin roles."
        )

    if not req.name.strip():
        raise HTTPException(status_code=400, detail="User full name is required.")

    if not req.email.strip() or "@" not in req.email:
        raise HTTPException(status_code=400, detail="A valid email address is required.")

    try:
        new_user = store.create_user(req)
        return new_user
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))



@app.get("/api/v1/tasks", response_model=List[Task])
async def list_tasks(
    view: Optional[str] = "all",
    status: Optional[str] = None,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default="admin")
):
    current_user = get_current_user(x_user_id, x_user_role)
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
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default="admin")
):
    current_user = get_current_user(x_user_id, x_user_role)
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
async def create_task(
    req: TaskCreateRequest,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default="admin")
):
    current_user = get_current_user(x_user_id, x_user_role)
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Title cannot be empty")
    return store.create_task(req, current_user)


@app.get("/api/v1/tasks/{task_id}", response_model=Task)
async def get_task_details(
    task_id: str,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default="admin")
):
    current_user = get_current_user(x_user_id, x_user_role)
    task = store.get_task_by_id(task_id, current_user.id, current_user.role)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found or access restricted")
    return task


@app.patch("/api/v1/tasks/{task_id}/status", response_model=Task)
async def update_status(
    task_id: str,
    req: TaskStatusChangeRequest,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default="admin")
):
    current_user = get_current_user(x_user_id, x_user_role)
    task = store.get_task_by_id(task_id, current_user.id, current_user.role)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found or access restricted")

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
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default="admin")
):
    current_user = get_current_user(x_user_id, x_user_role)
    task = store.get_task_by_id(task_id, current_user.id, current_user.role)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found or access restricted")

    if not req.comment.strip():
        raise HTTPException(status_code=400, detail="Comment cannot be empty")

    return store.add_comment(task, req.comment, current_user)

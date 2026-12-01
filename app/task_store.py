import uuid
from uuid import UUID
from typing import List, Optional
from fastapi import HTTPException
from app.schemas.tasks import (
    Task, TaskUpdate,
    TaskStatusChangeRequest,
    UserProfile, UserRole, UserCreateRequest
)
from app.supabase_client import supabase


def _task_principal(user: UserProfile):
    from app.api.dependencies import Principal

    try:
        user_id = UUID(user.id)
    except ValueError:
        raise HTTPException(401, 'Invalid task user') from None
    role = {
        UserRole.ADMIN: 'Admin',
        UserRole.LEAD: 'Lead',
        UserRole.EMPLOYEE: 'Employee',
    }[user.role]
    return Principal(user_id, {role}, set(), set(), user.name, user.email)

class TaskStore:
    def __init__(self):
        # Clean local storage without any dummy tasks/users
        self.local_users: List[UserProfile] = []

    def get_users(self) -> List[UserProfile]:
        try:
            res = supabase.table("profiles").select("*").execute()
            if res.data is not None and len(res.data) > 0:
                users = []
                for item in res.data:
                    users.append(UserProfile(
                        id=str(item["id"]),
                        name=item["name"],
                        email=item["email"],
                        role=UserRole(item["role"]),
                        department=item.get("department", "Engineering"),
                        is_active=item.get("is_active", True)
                    ))
                self.local_users = users
                return users
        except Exception:
            pass
        return self.local_users

    def get_user(self, user_id: str) -> Optional[UserProfile]:
        users = self.get_users()
        for u in users:
            if u.id == user_id:
                return u
        return None

    def create_user(self, req: UserCreateRequest) -> UserProfile:
        users = self.get_users()
        for u in users:
            if u.email.lower() == req.email.strip().lower() and u.is_active:
                raise ValueError(f"An active account with email {req.email} already exists.")

        user_data = {
            "name": req.name.strip(),
            "email": req.email.strip().lower(),
            "role": req.role.value,
            "department": req.department or "Engineering",
            "is_active": True
        }

        try:
            res = supabase.table("profiles").insert(user_data).execute()
            if res.data and len(res.data) > 0:
                item = res.data[0]
                new_user = UserProfile(
                    id=str(item["id"]),
                    name=item["name"],
                    email=item["email"],
                    role=UserRole(item["role"]),
                    department=item.get("department", "Engineering"),
                    is_active=item.get("is_active", True)
                )
                self.local_users.append(new_user)
                return new_user
        except Exception:
            pass

        # In-memory storage for clean data created by the user
        new_user = UserProfile(
            id=str(uuid.uuid4()),
            name=req.name.strip(),
            email=req.email.strip().lower(),
            role=req.role,
            department=req.department or "Engineering",
            is_active=True
        )
        self.local_users.append(new_user)
        return new_user

    def get_tasks_for_user(self, current_user_id: str, current_user_role: UserRole) -> List[Task]:
        try:
            from app.db.session import SessionLocal
            from app.services.tasks import list_workspace_tasks

            with SessionLocal() as db:
                principal = _task_principal(UserProfile(
                    id=current_user_id, name='', email='', role=current_user_role,
                ))
                return list_workspace_tasks(db, principal)
        except Exception as exc:
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(503, "Task service is unavailable") from exc

    def get_task_by_id(self, task_id: str, current_user_id: str, current_user_role: UserRole) -> Optional[Task]:
        try:
            from app.db.session import SessionLocal
            from app.services.tasks import get_workspace_task

            with SessionLocal() as db:
                principal = _task_principal(UserProfile(
                    id=current_user_id, name='', email='', role=current_user_role,
                ))
                return get_workspace_task(db, UUID(task_id), principal)
        except ValueError:
            return None
        except Exception as exc:
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(503, "Task service is unavailable") from exc

    def update_task_status(
        self,
        task: Task,
        status_req: TaskStatusChangeRequest,
        user: UserProfile
    ) -> Task:
        try:
            from app.db.session import SessionLocal
            from app.services.tasks import update_workspace_task_status

            with SessionLocal() as db:
                response = update_workspace_task_status(
                    db, UUID(task.id), status_req, _task_principal(user),
                )
                return response
        except Exception as exc:
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(503, "Task update could not be saved") from exc

    def add_comment(self, task: Task, comment: str, user: UserProfile) -> TaskUpdate:
        try:
            from app.db.session import SessionLocal
            from app.services.tasks import add_workspace_task_comment

            with SessionLocal() as db:
                return add_workspace_task_comment(
                    db, UUID(task.id), comment, _task_principal(user),
                )
        except Exception as exc:
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(503, "Task comment could not be saved") from exc

store = TaskStore()

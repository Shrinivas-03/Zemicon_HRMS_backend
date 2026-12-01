from datetime import datetime
import uuid
from typing import List, Optional
from fastapi import HTTPException
from app.schemas.tasks import (
    Task, TaskPriority, TaskStatus, TaskLink, TaskUpdate,
    TaskStatusChangeRequest,
    UserProfile, UserRole, UserCreateRequest
)
from app.supabase_client import supabase

class TaskStore:
    def __init__(self):
        # Clean local storage without any dummy tasks/users
        self.local_users: List[UserProfile] = []
        self.local_tasks: List[Task] = []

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
        tasks = []
        try:
            res = supabase.table("tasks").select("*, task_links(*), task_updates(*)").execute()
            if res.data is not None and len(res.data) > 0:
                for item in res.data:
                    links = [
                        TaskLink(id=str(l["id"]), title=l["title"], url=l["url"])
                        for l in (item.get("task_links") or [])
                    ]
                    updates = [
                        TaskUpdate(
                            id=str(u["id"]),
                            task_id=str(u["task_id"]),
                            user_id=str(u["user_id"]),
                            user_name=u["user_name"],
                            update_type=u["update_type"],
                            comment=u.get("comment"),
                            old_status=TaskStatus(u["old_status"]) if u.get("old_status") else None,
                            new_status=TaskStatus(u["new_status"]) if u.get("new_status") else None,
                            **(
                                {"created_at": u["created_at"]}
                                if u.get("created_at")
                                else {}
                            ),
                        )
                        for u in (item.get("task_updates") or [])
                    ]
                    t = Task(
                        id=str(item["id"]),
                        title=item["title"],
                        description=item.get("description", ""),
                        assigned_by_id=str(item["assigned_by_id"]),
                        assigned_by_name=item["assigned_by_name"],
                        assigned_to_id=str(item["assigned_to_id"]),
                        assigned_to_name=item["assigned_to_name"],
                        priority=TaskPriority(item["priority"]),
                        status=TaskStatus(item["status"]),
                        start_date=str(item["start_date"]) if item.get("start_date") else None,
                        due_date=str(item["due_date"]) if item.get("due_date") else None,
                        is_hidden=item.get("is_hidden", False),
                        blocker_reason=item.get("blocker_reason"),
                        completion_note=item.get("completion_note"),
                        completion_result=item.get("completion_result"),
                        completed_at=item.get("completed_at"),
                        links=links,
                        updates=updates,
                        **(
                            {
                                k: item[k]
                                for k in ("created_at", "updated_at")
                                if item.get(k)
                            }
                        ),
                    )
                    tasks.append(t)
        except Exception as exc:
            raise HTTPException(503, "Task service is unavailable") from exc

        allowed = []
        for task in tasks:
            if not task.is_hidden:
                allowed.append(task)
            else:
                if (
                    current_user_role in [UserRole.ADMIN, UserRole.LEAD]
                    or task.assigned_by_id == current_user_id
                    or task.assigned_to_id == current_user_id
                ):
                    allowed.append(task)
        return allowed

    def get_task_by_id(self, task_id: str, current_user_id: str, current_user_role: UserRole) -> Optional[Task]:
        tasks = self.get_tasks_for_user(current_user_id, current_user_role)
        for task in tasks:
            if task.id == task_id:
                return task
        return None

    def update_task_status(
        self,
        task: Task,
        status_req: TaskStatusChangeRequest,
        user: UserProfile
    ) -> Task:
        old_status = task.status
        task.status = status_req.status
        task.updated_at = datetime.utcnow()

        if status_req.status == TaskStatus.BLOCKED:
            task.blocker_reason = status_req.blocker_reason
        elif status_req.status == TaskStatus.DONE:
            task.completion_note = status_req.completion_note
            task.completion_result = status_req.completion_result
            task.completed_at = datetime.utcnow()
            task.blocker_reason = None
        else:
            task.blocker_reason = None

        update_payload = {
            "status": status_req.status.value,
            "blocker_reason": task.blocker_reason,
            "completion_note": task.completion_note,
            "completion_result": task.completion_result,
        }

        try:
            supabase.table("tasks").update(update_payload).eq("id", task.id).execute()
            supabase.table("task_updates").insert({
                "task_id": task.id,
                "user_id": user.id,
                "user_name": user.name,
                "update_type": "STATUS_CHANGE",
                "old_status": old_status.value,
                "new_status": status_req.status.value,
                "comment": f"Status changed from {old_status.value} to {status_req.status.value}" + (
                    f": {status_req.completion_note}" if status_req.completion_note else ""
                )
            }).execute()
        except Exception as exc:
            raise HTTPException(503, "Task update could not be saved") from exc

        update = TaskUpdate(
            task_id=task.id,
            user_id=user.id,
            user_name=user.name,
            update_type="STATUS_CHANGE",
            old_status=old_status,
            new_status=status_req.status,
            comment=f"Status changed from {old_status.value} to {status_req.status.value}" + (
                f": {status_req.completion_note}" if status_req.completion_note else ""
            )
        )
        task.updates.append(update)
        return task

    def add_comment(self, task: Task, comment: str, user: UserProfile) -> TaskUpdate:
        try:
            supabase.table("task_updates").insert({
                "task_id": task.id,
                "user_id": user.id,
                "user_name": user.name,
                "update_type": "COMMENT",
                "comment": comment
            }).execute()
        except Exception as exc:
            raise HTTPException(503, "Task comment could not be saved") from exc

        update = TaskUpdate(
            task_id=task.id,
            user_id=user.id,
            user_name=user.name,
            update_type="COMMENT",
            comment=comment
        )
        task.updates.append(update)
        task.updated_at = datetime.utcnow()
        return update

store = TaskStore()

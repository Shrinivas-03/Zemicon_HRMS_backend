from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime
from enum import Enum
import uuid

class TaskPriority(str, Enum):
    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"
    URGENT = "Urgent"

class TaskStatus(str, Enum):
    NEW = "New"
    IN_PROGRESS = "In Progress"
    BLOCKED = "Blocked"
    DONE = "Done"

class UserRole(str, Enum):
    ADMIN = "admin"
    LEAD = "lead"
    EMPLOYEE = "employee"

class TaskLink(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    title: str
    url: str
    created_at: datetime = Field(default_factory=datetime.utcnow)

class TaskUpdate(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str
    user_id: str
    user_name: str
    update_type: str # "COMMENT" | "STATUS_CHANGE" | "BLOCKER"
    comment: Optional[str] = None
    old_status: Optional[TaskStatus] = None
    new_status: Optional[TaskStatus] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)

class Task(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    title: str
    description: Optional[str] = ""
    assigned_by_id: str
    assigned_by_name: str
    assigned_to_id: str
    assigned_to_name: str
    assigned_to_ids: List[str] = Field(default_factory=list)
    assigned_to_names: List[str] = Field(default_factory=list)
    priority: TaskPriority = TaskPriority.MEDIUM
    status: TaskStatus = TaskStatus.NEW
    start_date: Optional[str] = None
    due_date: Optional[str] = None
    is_hidden: bool = False
    blocker_reason: Optional[str] = None
    completion_note: Optional[str] = None
    completion_result: Optional[str] = None
    completed_at: Optional[datetime] = None
    links: List[TaskLink] = Field(default_factory=list)
    updates: List[TaskUpdate] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

class TaskAssigneeOption(BaseModel):
    id: uuid.UUID
    name: str
    employee_code: str | None


class TaskCreateLink(BaseModel):
    title: str = Field(default="Link", max_length=300)
    url: str = Field(max_length=2048)


class TaskCreateRequest(BaseModel):
    title: str = Field(max_length=250)
    description: Optional[str] = Field(default="", max_length=10000)
    assigned_to_id: Optional[str] = None
    assigned_to_name: Optional[str] = None
    assigned_to_ids: Optional[List[str]] = Field(default=None, min_length=1, max_length=100)
    assigned_to_names: Optional[List[str]] = None
    priority: TaskPriority = TaskPriority.MEDIUM
    start_date: Optional[str] = None
    due_date: Optional[str] = None
    is_hidden: bool = False
    links: Optional[List[TaskCreateLink]] = Field(default_factory=list, max_length=20)

class TaskUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=250)
    description: Optional[str] = Field(default=None, max_length=10000)
    assigned_to_id: Optional[str] = None
    assigned_to_name: Optional[str] = None
    assigned_to_ids: Optional[List[str]] = Field(default=None, min_length=1, max_length=100)
    assigned_to_names: Optional[List[str]] = None
    priority: Optional[TaskPriority] = None
    start_date: Optional[str] = None
    due_date: Optional[str] = None
    is_hidden: Optional[bool] = None

class TaskStatusChangeRequest(BaseModel):
    status: TaskStatus
    blocker_reason: Optional[str] = None
    completion_note: Optional[str] = None
    completion_result: Optional[str] = None

class TaskCommentRequest(BaseModel):
    comment: str

class UserProfile(BaseModel):
    id: str
    name: str
    email: str
    role: UserRole
    department: Optional[str] = "Engineering"
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)

class UserCreateRequest(BaseModel):
    name: str
    email: str
    role: UserRole = UserRole.EMPLOYEE
    department: Optional[str] = "Engineering"

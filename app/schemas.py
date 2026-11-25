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
    priority: TaskPriority = TaskPriority.MEDIUM
    status: TaskStatus = TaskStatus.NEW
    start_date: Optional[str] = None
    due_date: Optional[str] = None
    is_hidden: bool = False
    blocker_reason: Optional[str] = None
    completion_note: Optional[str] = None
    completion_result: Optional[str] = None
    completed_at: Optional[datetime] = None
    links: List[TaskLink] = []
    updates: List[TaskUpdate] = []
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

class TaskCreateRequest(BaseModel):
    title: str
    description: Optional[str] = ""
    assigned_to_id: str
    assigned_to_name: str
    priority: TaskPriority = TaskPriority.MEDIUM
    start_date: Optional[str] = None
    due_date: Optional[str] = None
    is_hidden: bool = False
    links: Optional[List[dict]] = []

class TaskUpdateRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    assigned_to_id: Optional[str] = None
    assigned_to_name: Optional[str] = None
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



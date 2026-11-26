from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator

LeaveType = Literal['casual', 'sick', 'emergency', 'wfh', 'half_day']
Status = Literal['pending', 'approved', 'rejected', 'cancelled']


class RequestCreate(BaseModel):
    leave_type: LeaveType
    team_id: UUID
    start_at: datetime
    end_at: datetime
    reason: str = Field(min_length=1, max_length=5000)
    supporting_information: str | None = Field(default=None, max_length=10000)

    @field_validator('start_at', 'end_at')
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('Timezone offset is required')
        return value


class RequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    employee_id: UUID
    team_id: UUID
    leave_type: LeaveType
    start_at: datetime
    end_at: datetime
    duration_minutes: int
    reason: str
    supporting_information: str | None
    status: Status
    approved_by: UUID | None
    decision_reason: str | None
    decided_at: datetime | None
    notice_minutes_at_submission: int
    created_at: datetime
    updated_at: datetime


class Decision(BaseModel):
    decision: Literal['approved', 'rejected']
    reason: str = Field(min_length=1, max_length=5000)


class PolicyUpdate(BaseModel):
    minimum_notice_minutes: int = Field(ge=0, multiple_of=60)

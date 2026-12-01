from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator, model_validator


AttendanceStatus = Literal['Invited', 'Present', 'Absent']
MeetingStatus = Literal['Draft', 'Published']
MeetingPriority = Literal['Low', 'Medium', 'High', 'Urgent']


class InputModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')


class ParticipantInput(InputModel):
    user_id: UUID
    attendance_status: AttendanceStatus = 'Invited'


class AgendaItemInput(InputModel):
    id: UUID | None = None
    agenda_title: str = Field(min_length=1, max_length=500)
    discussion_notes: str | None = Field(default=None, max_length=10000)
    decisions_made: str | None = Field(default=None, max_length=10000)
    open_questions: str | None = Field(default=None, max_length=10000)
    order_index: int = Field(default=0, ge=0, le=100)


class ActionPointInput(InputModel):
    id: UUID | None = None
    agenda_item_id: UUID | None = None
    action_point: str = Field(min_length=1, max_length=3000)
    context: str | None = Field(default=None, max_length=5000)
    expected_outcome: str | None = Field(default=None, max_length=3000)
    priority: MeetingPriority = 'Medium'
    reference_link: AnyHttpUrl | None = None


class ReferenceLinkInput(InputModel):
    title: str = Field(min_length=1, max_length=300)
    url: AnyHttpUrl


class MeetingUpsert(InputModel):
    title: str = Field(min_length=1, max_length=300)
    department: str | None = Field(default=None, max_length=200)
    meeting_date: date
    start_at: datetime
    end_at: datetime
    location_or_url: str | None = Field(default=None, max_length=1000)
    organizer_id: UUID
    objective: str | None = Field(default=None, max_length=5000)
    is_hidden: bool = False
    status: MeetingStatus = 'Draft'
    participants: list[ParticipantInput] = Field(default_factory=list, max_length=300)
    agenda_items: list[AgendaItemInput] = Field(default_factory=list, max_length=50)
    action_points: list[ActionPointInput] = Field(default_factory=list, max_length=100)
    reference_links: list[ReferenceLinkInput] = Field(default_factory=list, max_length=50)

    @field_validator('start_at', 'end_at')
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('Meeting timestamps must include a timezone')
        return value

    @model_validator(mode='after')
    def validate_meeting(self):
        if self.end_at <= self.start_at:
            raise ValueError('Meeting end time must be after its start time')
        if len({participant.user_id for participant in self.participants}) != len(self.participants):
            raise ValueError('A participant can only be listed once')
        agenda_ids = [item.id for item in self.agenda_items if item.id is not None]
        if len(set(agenda_ids)) != len(agenda_ids):
            raise ValueError('Agenda item identifiers must be unique')
        action_ids = [item.id for item in self.action_points if item.id is not None]
        if len(set(action_ids)) != len(action_ids):
            raise ValueError('Action point identifiers must be unique')
        return self


class TaskLinkInput(InputModel):
    title: str = Field(min_length=1, max_length=300)
    url: AnyHttpUrl


class ActionPointTaskCreate(InputModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=10, max_length=5000)
    assigned_to_id: UUID | None = None
    assigned_to_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    priority: MeetingPriority = 'Medium'
    start_date: date | None = None
    due_date: date
    is_hidden: bool
    visibility_confirmed: bool
    links: list[TaskLinkInput] = Field(default_factory=list, max_length=20)

    @model_validator(mode='after')
    def validate_task(self):
        if not self.assigned_to_ids and self.assigned_to_id is None:
            raise ValueError('Choose at least one task assignee')
        assignee_ids = self.assigned_to_ids or [self.assigned_to_id]
        if len(set(assignee_ids)) != len(assignee_ids):
            raise ValueError('A task assignee can only be listed once')
        if self.start_date and self.due_date < self.start_date:
            raise ValueError('Task due date cannot be before its start date')
        if not self.visibility_confirmed:
            raise ValueError('Confirm the task visibility before creating it')
        return self

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint, func, text
from sqlalchemy.types import TypeDecorator
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


_LEAVE_TYPES = {
    'casual': 'Casual leave',
    'sick': 'Sick leave',
    'emergency': 'Emergency leave',
    'wfh': 'Work from home',
    'half_day': 'Half-day leave',
}
_LEAVE_TYPE_LOOKUP = {label.casefold(): value for value, label in _LEAVE_TYPES.items()}


class LeaveTypeValue(TypeDecorator[str]):
    """Translate API leave types to the labels stored in the existing schema."""

    impl = String(100)
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect: Any) -> str | None:
        if value is None:
            return None
        return _LEAVE_TYPES.get(value.casefold(), value)

    def process_result_value(self, value: str | None, dialect: Any) -> str | None:
        if value is None:
            return None
        return _LEAVE_TYPE_LOOKUP.get(value.casefold(), value.casefold())


class LeaveStatusValue(TypeDecorator[str]):
    """Keep the legacy title-case status constraint while exposing lowercase API values."""

    impl = String(20)
    cache_ok = True
    _stored = {'pending': 'Pending', 'approved': 'Approved', 'rejected': 'Rejected', 'cancelled': 'Cancelled'}

    def process_bind_param(self, value: str | None, dialect: Any) -> str | None:
        if value is None:
            return None
        return self._stored.get(value.casefold(), value)

    def process_result_value(self, value: str | None, dialect: Any) -> str | None:
        return value.casefold() if value is not None else None


class HoursToMinutes(TypeDecorator[int]):
    """Expose legacy whole-hour columns as minutes without rewriting stored values."""

    impl = Integer
    cache_ok = True

    def process_bind_param(self, value: int | None, dialect: Any) -> int | None:
        if value is None:
            return None
        if value % 60:
            raise ValueError('Existing policy storage supports whole-hour notice values only')
        return value // 60

    def process_result_value(self, value: int | None, dialect: Any) -> int | None:
        return value * 60 if value is not None else None


class DailyUpdate(Base):
    __tablename__ = 'daily_updates'
    __table_args__ = (UniqueConstraint('author_id', 'work_date', name='uq_daily_updates_author_date'),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    author_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id'), nullable=False)
    work_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    completed: Mapped[str] = mapped_column(Text, nullable=False)
    planned: Mapped[str] = mapped_column(Text, nullable=False, default='')
    blockers: Mapped[str] = mapped_column(Text, nullable=False, default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DailyUpdateReminderDelivery(Base):
    __tablename__ = 'daily_update_reminder_deliveries'
    __table_args__ = (UniqueConstraint('user_id', 'work_date', name='uq_daily_update_reminders_user_date'),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'), nullable=False)
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default='claimed', server_default='claimed')
    failure_reason: Mapped[str | None] = mapped_column(Text)
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Profile(Base):
    __tablename__ = 'profiles'

    id: Mapped[UUID] = mapped_column(primary_key=True)
    employee_code: Mapped[str | None] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), unique=True)
    role: Mapped[str] = mapped_column(String(20), default='employee', server_default='employee')
    department: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default='true')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserAccount(Base):
    """Local authentication credentials linked to an existing employee profile."""

    __tablename__ = 'users'

    id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default='true')
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PasswordResetToken(Base):
    __tablename__ = 'password_reset_tokens'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Team(Base):
    __tablename__ = 'teams'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TeamMembership(Base):
    __tablename__ = 'team_memberships'

    team_id: Mapped[UUID] = mapped_column(ForeignKey('teams.id'), primary_key=True, index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id'), primary_key=True, index=True)
    is_lead: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Role(Base):
    __tablename__ = 'roles'

    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)


class UserRole(Base):
    __tablename__ = 'user_roles'
    __table_args__ = (UniqueConstraint('user_id', 'role_id', name='uq_user_roles_user_role'),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'), index=True)
    role_id: Mapped[UUID] = mapped_column(ForeignKey('roles.id', ondelete='CASCADE'), index=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Invitation(Base):
    __tablename__ = 'invitations'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), index=True)
    role: Mapped[str] = mapped_column(String(20))
    department: Mapped[str | None] = mapped_column(Text)
    invited_by: Mapped[UUID] = mapped_column(ForeignKey('profiles.id'))
    # One-time invitation token digest; the raw token is only emailed once.
    token: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default='Pending', server_default='Pending')
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    full_name: Mapped[str | None] = mapped_column(String(200))
    employee_code: Mapped[str | None] = mapped_column(String(100))
    intended_team_id: Mapped[UUID | None] = mapped_column(ForeignKey('teams.id'))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class LeavePolicy(Base):
    __tablename__ = 'leave_policies'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    leave_type: Mapped[str] = mapped_column('request_type', LeaveTypeValue(), unique=True)
    minimum_notice_minutes: Mapped[int] = mapped_column('advance_notice_hours', HoursToMinutes())
    annual_allowance: Mapped[int | None] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class LeaveRequest(Base):
    __tablename__ = 'leave_requests'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    employee_id: Mapped[UUID] = mapped_column('user_id', ForeignKey('profiles.id'), index=True)
    team_id: Mapped[UUID | None] = mapped_column(ForeignKey('teams.id'), index=True, nullable=True)
    leave_type: Mapped[str] = mapped_column('request_type', LeaveTypeValue(), ForeignKey('leave_policies.request_type'), index=True)
    start_at: Mapped[datetime] = mapped_column('start_date', DateTime(timezone=True), index=True)
    end_at: Mapped[datetime] = mapped_column('end_date', DateTime(timezone=True), index=True)
    duration_days: Mapped[Decimal] = mapped_column(Numeric)
    duration_minutes: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    supporting_information: Mapped[str | None] = mapped_column(Text)
    notice_minutes_at_submission: Mapped[int] = mapped_column('policy_notice_hours_at_submission', HoursToMinutes())
    status: Mapped[str] = mapped_column(LeaveStatusValue(), default='pending', server_default='Pending', index=True)
    approved_by: Mapped[UUID | None] = mapped_column('approver_id', ForeignKey('profiles.id'))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column('decision_at', DateTime(timezone=True))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AuditLog(Base):
    __tablename__ = 'audit_logs'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    actor_id: Mapped[UUID | None] = mapped_column('user_id', ForeignKey('profiles.id', ondelete='SET NULL'))
    action: Mapped[str] = mapped_column(Text)
    record_type: Mapped[str] = mapped_column('entity_name', Text)
    record_id: Mapped[str | None] = mapped_column('entity_id', Text)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Meeting(Base):
    __tablename__ = 'meetings'
    __table_args__ = (
        CheckConstraint("status IN ('Draft', 'Published', 'Archived')", name='meetings_status_check'),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(Text)
    department: Mapped[str | None] = mapped_column(Text)
    date: Mapped[date] = mapped_column(Date)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    location_or_url: Mapped[str | None] = mapped_column(Text)
    organizer_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'))
    objective: Mapped[str | None] = mapped_column(Text)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    status: Mapped[str] = mapped_column(String(20), default='Draft', server_default='Draft')
    created_by: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'))
    updated_by: Mapped[UUID | None] = mapped_column(ForeignKey('profiles.id', ondelete='SET NULL'))
    published_by: Mapped[UUID | None] = mapped_column(ForeignKey('profiles.id', ondelete='SET NULL'))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[UUID | None] = mapped_column(ForeignKey('profiles.id', ondelete='SET NULL'))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MeetingAttendee(Base):
    __tablename__ = 'meeting_attendees'
    __table_args__ = (
        UniqueConstraint('meeting_id', 'user_id', name='uq_meeting_attendees_meeting_user'),
        CheckConstraint(
            "attendance_status IN ('Invited', 'Present', 'Absent', 'Excused')",
            name='meeting_attendees_attendance_status_check',
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    meeting_id: Mapped[UUID] = mapped_column(ForeignKey('meetings.id', ondelete='CASCADE'), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'), index=True)
    attendance_status: Mapped[str] = mapped_column(String(20), default='Invited', server_default='Invited')


class MeetingAgendaItem(Base):
    __tablename__ = 'meeting_agenda_items'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    meeting_id: Mapped[UUID] = mapped_column(ForeignKey('meetings.id', ondelete='CASCADE'), index=True)
    agenda_title: Mapped[str] = mapped_column(Text)
    discussion_notes: Mapped[str | None] = mapped_column(Text)
    decisions_made: Mapped[str | None] = mapped_column(Text)
    open_questions: Mapped[str | None] = mapped_column(Text)
    order_index: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ActionPoint(Base):
    __tablename__ = 'action_points'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    meeting_id: Mapped[UUID] = mapped_column(ForeignKey('meetings.id', ondelete='CASCADE'), index=True)
    agenda_item_id: Mapped[UUID | None] = mapped_column(ForeignKey('meeting_agenda_items.id', ondelete='SET NULL'))
    action_point: Mapped[str] = mapped_column(Text)
    context: Mapped[str | None] = mapped_column(Text)
    expected_outcome: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(20), default='Medium', server_default='Medium')
    reference_link: Mapped[str | None] = mapped_column(Text)
    created_task_id: Mapped[UUID | None] = mapped_column(ForeignKey('tasks.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MeetingLink(Base):
    __tablename__ = 'meeting_links'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    meeting_id: Mapped[UUID] = mapped_column(ForeignKey('meetings.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str] = mapped_column(Text)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey('profiles.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MeetingAttachment(Base):
    __tablename__ = 'meeting_attachments'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    meeting_id: Mapped[UUID] = mapped_column(ForeignKey('meetings.id', ondelete='CASCADE'), index=True)
    action_point_id: Mapped[UUID | None] = mapped_column(ForeignKey('action_points.id', ondelete='SET NULL'), index=True)
    uploaded_by: Mapped[UUID | None] = mapped_column(ForeignKey('profiles.id', ondelete='SET NULL'))
    original_filename: Mapped[str] = mapped_column(String(255))
    storage_path: Mapped[str] = mapped_column(Text, unique=True)
    mime_type: Mapped[str] = mapped_column(String(150))
    size_bytes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskRecord(Base):
    __tablename__ = 'tasks'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text, default='')
    assigned_by_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'))
    assigned_by_name: Mapped[str] = mapped_column(Text)
    assigned_to_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'))
    assigned_to_name: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(20), default='Medium', server_default='Medium')
    status: Mapped[str] = mapped_column(String(30), default='New', server_default='New')
    start_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    blocker_reason: Mapped[str | None] = mapped_column(Text)
    completion_note: Mapped[str | None] = mapped_column(Text)
    completion_result: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskAssigneeRecord(Base):
    __tablename__ = 'task_assignees'
    __table_args__ = (
        UniqueConstraint('task_id', 'user_id', name='uq_task_assignees_task_user'),
        Index('ix_task_assignees_user_id', 'user_id'),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey('tasks.id', ondelete='CASCADE'), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskLinkRecord(Base):
    __tablename__ = 'task_links'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey('tasks.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskUpdateRecord(Base):
    __tablename__ = 'task_updates'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey('tasks.id', ondelete='CASCADE'), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'))
    user_name: Mapped[str] = mapped_column(Text)
    update_type: Mapped[str] = mapped_column(String(30))
    comment: Mapped[str | None] = mapped_column(Text)
    old_status: Mapped[str | None] = mapped_column(String(30))
    new_status: Mapped[str | None] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationRecord(Base):
    __tablename__ = 'notifications'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'), index=True)
    event_type: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    message: Mapped[str] = mapped_column(Text)
    link_url: Mapped[str | None] = mapped_column(Text)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    email_sent: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    email_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CommunityPost(Base):
    __tablename__ = 'community_posts'
    __table_args__ = (
        CheckConstraint(
            "category IN ('general', 'questions', 'announcements', 'ideas', 'culture', 'recognition')",
            name='ck_community_posts_category',
        ),
        CheckConstraint(
            "post_type IN ('question', 'discussion', 'announcement')",
            name='ck_community_posts_type',
        ),
        Index('ix_community_posts_activity', 'last_activity_at'),
        Index('ix_community_posts_category_activity', 'category', 'last_activity_at'),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    author_id: Mapped[UUID | None] = mapped_column(ForeignKey('profiles.id', ondelete='SET NULL'))
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    post_type: Mapped[str] = mapped_column(String(20), nullable=False, default='discussion', server_default='discussion')
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list, server_default=text("'[]'"))
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default='false')
    solution_reply_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('community_replies.id', ondelete='SET NULL'), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CommunityReply(Base):
    __tablename__ = 'community_replies'
    __table_args__ = (Index('ix_community_replies_post_created', 'post_id', 'created_at'),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    post_id: Mapped[UUID] = mapped_column(ForeignKey('community_posts.id', ondelete='CASCADE'), nullable=False)
    author_id: Mapped[UUID | None] = mapped_column(ForeignKey('profiles.id', ondelete='SET NULL'))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CommunityPostReaction(Base):
    __tablename__ = 'community_post_reactions'
    __table_args__ = (
        UniqueConstraint('post_id', 'user_id', name='uq_community_post_reactions_post_user'),
        Index('ix_community_post_reactions_post', 'post_id'),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    post_id: Mapped[UUID] = mapped_column(ForeignKey('community_posts.id', ondelete='CASCADE'), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AttendanceExclusion(Base):
    __tablename__ = 'attendance_exclusions'
    __table_args__ = (
        Index(
            'uq_attendance_exclusions_active_email',
            'email',
            unique=True,
            postgresql_where=text('ends_on IS NULL'),
            sqlite_where=text('ends_on IS NULL'),
        ),
        CheckConstraint('ends_on IS NULL OR ends_on >= starts_on', name='ck_attendance_exclusion_dates'),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), index=True)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)


class AttendanceEntry(Base):
    __tablename__ = 'attendance_entries'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'), index=True)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    entry_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exit_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    working_hours: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    timezone: Mapped[str] = mapped_column(Text, default='Asia/Kolkata', server_default='Asia/Kolkata')
    entry_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    entry_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    entry_accuracy_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_accuracy_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AttendanceChallenge(Base):
    __tablename__ = 'attendance_qr_challenges'
    __table_args__ = (
        Index('ix_attendance_qr_challenges_expires_at', 'expires_at'),
        Index('ix_attendance_qr_challenges_user_created_at', 'user_id', 'created_at'),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'), index=True)
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AttendanceDailySummary(Base):
    __tablename__ = 'attendance_daily_summaries'

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id', ondelete='CASCADE'), index=True)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    total_hours: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal('0.00'), server_default='0')
    is_short_hours: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    consecutive_short_days_count: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    leave_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    finalized_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


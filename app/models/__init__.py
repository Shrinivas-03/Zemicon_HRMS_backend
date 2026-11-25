from datetime import date, datetime
from uuid import UUID, uuid4
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class Profile(Base):
    __tablename__ = 'profiles'
    id: Mapped[UUID] = mapped_column(primary_key=True)
    employee_code: Mapped[str] = mapped_column(String(100), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default='true')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Role(Base):
    __tablename__ = 'roles'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(20), unique=True)
    __table_args__ = (CheckConstraint("name IN ('Admin','Lead','Employee')", name='ck_role_name'),)


class UserRole(Base):
    __tablename__ = 'user_roles'
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id'), primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey('roles.id'), primary_key=True)


class Team(Base):
    __tablename__ = 'teams'
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TeamMembership(Base):
    __tablename__ = 'team_memberships'
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    team_id: Mapped[UUID] = mapped_column(ForeignKey('teams.id'), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id'), index=True)
    is_lead: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint('team_id', 'user_id'),)


class LeavePolicy(Base):
    __tablename__ = 'leave_policies'
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    leave_type: Mapped[str] = mapped_column(String(20), unique=True)
    minimum_notice_minutes: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default='true')
    effective_from: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    updated_by: Mapped[UUID | None] = mapped_column(ForeignKey('profiles.id'))
    __table_args__ = (CheckConstraint('minimum_notice_minutes >= 0', name='ck_policy_notice'), CheckConstraint("leave_type IN ('casual','sick','emergency','wfh','half_day')", name='ck_policy_type'))


class LeaveRequest(Base):
    __tablename__ = 'leave_requests'
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    employee_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id'), index=True)
    team_id: Mapped[UUID] = mapped_column(ForeignKey('teams.id'), index=True)
    leave_type: Mapped[str] = mapped_column(ForeignKey('leave_policies.leave_type'), index=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    duration_minutes: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    supporting_information: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default='pending', server_default='pending', index=True)
    approved_by: Mapped[UUID | None] = mapped_column(ForeignKey('profiles.id'))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notice_minutes_at_submission: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    __table_args__ = (CheckConstraint("status IN ('pending','approved','rejected')", name='ck_leave_status'), CheckConstraint('end_at > start_at', name='ck_leave_dates'), CheckConstraint('duration_minutes > 0', name='ck_leave_duration'), CheckConstraint('notice_minutes_at_submission >= 0', name='ck_leave_notice'))


class AuditLog(Base):
    __tablename__ = 'audit_logs'
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    actor_id: Mapped[UUID] = mapped_column(ForeignKey('profiles.id'))
    action: Mapped[str] = mapped_column(String(100))
    record_type: Mapped[str] = mapped_column(String(100))
    record_id: Mapped[UUID] = mapped_column(index=True)
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

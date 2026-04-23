"""
EduBot – ORM Models
All tables live in this single file for easy cross-reference.
In a larger project you could split per domain, but keep Base imported from engine.
"""
from __future__ import annotations

import enum
from datetime import date, datetime, time
from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Double,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.engine import Base

# ─────────────────────────────────────────────────────────────────────────────
# Enums
# ─────────────────────────────────────────────────────────────────────────────


class UserRole(str, enum.Enum):
    admin = "admin"
    teacher = "teacher"
    student = "student"
    parent = "parent"


class UserStatus(str, enum.Enum):
    pending = "pending"
    active = "active"
    rejected = "rejected"
    blocked = "blocked"


class LessonSessionStatus(str, enum.Enum):
    pending = "pending"
    started = "started"
    completed = "completed"
    late_started = "late_started"
    cancelled = "cancelled"


class AttendanceStatus(str, enum.Enum):
    present = "present"
    absent = "absent"
    late = "late"
    excused = "excused"


class PaymentStatus(str, enum.Enum):
    pending = "pending"
    paid = "paid"
    overdue = "overdue"
    cancelled = "cancelled"


# ─────────────────────────────────────────────────────────────────────────────
# Mixins
# ─────────────────────────────────────────────────────────────────────────────


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


# ─────────────────────────────────────────────────────────────────────────────
# User
# ─────────────────────────────────────────────────────────────────────────────


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # Telegram user ID
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    first_name: Mapped[str] = mapped_column(String(64), nullable=False)
    last_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), nullable=False)
    status: Mapped[UserStatus] = mapped_column(
        Enum(UserStatus), nullable=False, default=UserStatus.pending
    )
    language_code: Mapped[str] = mapped_column(String(8), nullable=False, default="uz")

    # ── Relationships ──────────────────────────────────────────────────────
    schedules_teaching: Mapped[List["Schedule"]] = relationship(
        "Schedule", back_populates="teacher", foreign_keys="Schedule.teacher_id"
    )
    student_groups: Mapped[List["StudentGroup"]] = relationship(
        "StudentGroup", back_populates="student", foreign_keys="StudentGroup.student_id"
    )
    # parent side
    parent_links: Mapped[List["ParentStudent"]] = relationship(
        "ParentStudent", back_populates="parent", foreign_keys="ParentStudent.parent_id"
    )
    # child side
    child_links: Mapped[List["ParentStudent"]] = relationship(
        "ParentStudent", back_populates="student", foreign_keys="ParentStudent.student_id"
    )
    attendances: Mapped[List["Attendance"]] = relationship(
        "Attendance", back_populates="student", foreign_keys="Attendance.student_id"
    )
    payments: Mapped[List["Payment"]] = relationship(
        "Payment", back_populates="student", foreign_keys="Payment.student_id"
    )
    ratings: Mapped[List["LessonRating"]] = relationship(
        "LessonRating", back_populates="student"
    )
    location_attempts: Mapped[List["LocationAttempt"]] = relationship(
        "LocationAttempt", back_populates="user"
    )

    @property
    def full_name(self) -> str:
        parts = [self.first_name]
        if self.last_name:
            parts.append(self.last_name)
        return " ".join(parts)

    def __repr__(self) -> str:
        return f"<User id={self.id} role={self.role} name={self.full_name!r}>"


# ─────────────────────────────────────────────────────────────────────────────
# Branch
# ─────────────────────────────────────────────────────────────────────────────


class Branch(Base):
    __tablename__ = "branches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    latitude: Mapped[float] = mapped_column(Double, nullable=False)
    longitude: Mapped[float] = mapped_column(Double, nullable=False)
    radius_meters: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    groups: Mapped[List["Group"]] = relationship("Group", back_populates="branch")
    schedules: Mapped[List["Schedule"]] = relationship("Schedule", back_populates="branch")

    def __repr__(self) -> str:
        return f"<Branch id={self.id} name={self.name!r}>"


# ─────────────────────────────────────────────────────────────────────────────
# Group
# ─────────────────────────────────────────────────────────────────────────────


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    branch: Mapped["Branch"] = relationship("Branch", back_populates="groups")
    schedules: Mapped[List["Schedule"]] = relationship("Schedule", back_populates="group")
    student_groups: Mapped[List["StudentGroup"]] = relationship(
        "StudentGroup", back_populates="group"
    )
    payments: Mapped[List["Payment"]] = relationship("Payment", back_populates="group")

    def __repr__(self) -> str:
        return f"<Group id={self.id} name={self.name!r}>"


# ─────────────────────────────────────────────────────────────────────────────
# Schedule  (the recurring plan)
# ─────────────────────────────────────────────────────────────────────────────


class Schedule(Base):
    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), nullable=False)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 0=Mon, 6=Sun
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    group: Mapped["Group"] = relationship("Group", back_populates="schedules")
    branch: Mapped["Branch"] = relationship("Branch", back_populates="schedules")
    teacher: Mapped["User"] = relationship(
        "User", back_populates="schedules_teaching", foreign_keys=[teacher_id]
    )
    sessions: Mapped[List["LessonSession"]] = relationship(
        "LessonSession", back_populates="schedule"
    )

    def __repr__(self) -> str:
        days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        return (
            f"<Schedule id={self.id} group={self.group_id} "
            f"day={days[self.weekday]} {self.start_time}-{self.end_time}>"
        )


# ─────────────────────────────────────────────────────────────────────────────
# StudentGroup  (many-to-many: student ↔ group)
# ─────────────────────────────────────────────────────────────────────────────


class StudentGroup(Base):
    __tablename__ = "student_groups"
    __table_args__ = (UniqueConstraint("student_id", "group_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), nullable=False)
    enrolled_at: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    student: Mapped["User"] = relationship(
        "User", back_populates="student_groups", foreign_keys=[student_id]
    )
    group: Mapped["Group"] = relationship("Group", back_populates="student_groups")


# ─────────────────────────────────────────────────────────────────────────────
# ParentStudent  (many-to-many: parent ↔ student)
# ─────────────────────────────────────────────────────────────────────────────


class ParentStudent(Base):
    __tablename__ = "parent_students"
    __table_args__ = (UniqueConstraint("parent_id", "student_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)

    parent: Mapped["User"] = relationship(
        "User", back_populates="parent_links", foreign_keys=[parent_id]
    )
    student: Mapped["User"] = relationship(
        "User", back_populates="child_links", foreign_keys=[student_id]
    )


# ─────────────────────────────────────────────────────────────────────────────
# LessonSession  (the actual fact on a given date)
# ─────────────────────────────────────────────────────────────────────────────


class LessonSession(Base):
    __tablename__ = "lesson_sessions"
    __table_args__ = (UniqueConstraint("schedule_id", "lesson_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    schedule_id: Mapped[int] = mapped_column(ForeignKey("schedules.id"), nullable=False)
    lesson_date: Mapped[date] = mapped_column(Date, nullable=False)
    actual_start_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    actual_end_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[LessonSessionStatus] = mapped_column(
        Enum(LessonSessionStatus),
        nullable=False,
        default=LessonSessionStatus.pending,
    )
    teacher_lat: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    teacher_lng: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    schedule: Mapped["Schedule"] = relationship("Schedule", back_populates="sessions")
    attendances: Mapped[List["Attendance"]] = relationship(
        "Attendance", back_populates="lesson_session"
    )
    ratings: Mapped[List["LessonRating"]] = relationship(
        "LessonRating", back_populates="lesson_session"
    )
    location_attempts: Mapped[List["LocationAttempt"]] = relationship(
        "LocationAttempt", back_populates="lesson_session"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Attendance
# ─────────────────────────────────────────────────────────────────────────────


class Attendance(Base):
    __tablename__ = "attendances"
    __table_args__ = (UniqueConstraint("lesson_session_id", "student_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lesson_session_id: Mapped[int] = mapped_column(
        ForeignKey("lesson_sessions.id"), nullable=False
    )
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    status: Mapped[AttendanceStatus] = mapped_column(
        Enum(AttendanceStatus), nullable=False, default=AttendanceStatus.absent
    )
    check_in_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    student_lat: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    student_lng: Mapped[Optional[float]] = mapped_column(Double, nullable=True)
    location_valid: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    marked_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )  # teacher override
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    lesson_session: Mapped["LessonSession"] = relationship(
        "LessonSession", back_populates="attendances"
    )
    student: Mapped["User"] = relationship(
        "User", back_populates="attendances", foreign_keys=[student_id]
    )


# ─────────────────────────────────────────────────────────────────────────────
# LocationAttempt  (audit log for geo-check failures & successes)
# ─────────────────────────────────────────────────────────────────────────────


class LocationAttempt(Base):
    __tablename__ = "location_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    lesson_session_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("lesson_sessions.id"), nullable=True
    )
    latitude: Mapped[float] = mapped_column(Double, nullable=False)
    longitude: Mapped[float] = mapped_column(Double, nullable=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, nullable=False)
    distance_meters: Mapped[float] = mapped_column(Double, nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped["User"] = relationship("User", back_populates="location_attempts")
    lesson_session: Mapped[Optional["LessonSession"]] = relationship(
        "LessonSession", back_populates="location_attempts"
    )


# ─────────────────────────────────────────────────────────────────────────────
# LessonRating
# ─────────────────────────────────────────────────────────────────────────────


class LessonRating(Base):
    __tablename__ = "lesson_ratings"
    __table_args__ = (UniqueConstraint("lesson_session_id", "student_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lesson_session_id: Mapped[int] = mapped_column(
        ForeignKey("lesson_sessions.id"), nullable=False
    )
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 1-5
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    lesson_session: Mapped["LessonSession"] = relationship(
        "LessonSession", back_populates="ratings"
    )
    student: Mapped["User"] = relationship("User", back_populates="ratings")


# ─────────────────────────────────────────────────────────────────────────────
# Payment
# ─────────────────────────────────────────────────────────────────────────────


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    group_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("groups.id"), nullable=True
    )
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="UZS")
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    paid_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus), nullable=False, default=PaymentStatus.pending
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    student: Mapped["User"] = relationship(
        "User", back_populates="payments", foreign_keys=[student_id]
    )
    group: Mapped[Optional["Group"]] = relationship("Group", back_populates="payments")


# ─────────────────────────────────────────────────────────────────────────────
# BotSetting  (key-value store for runtime config)
# ─────────────────────────────────────────────────────────────────────────────


class BotSetting(Base):
    __tablename__ = "bot_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

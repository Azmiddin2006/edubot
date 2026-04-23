"""
LessonService — orchestrates teacher lesson flow and student check-in.
This is the heart of the business logic; keep handlers thin and call this layer.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional, Tuple

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    Attendance,
    AttendanceStatus,
    LessonSession,
    LessonSessionStatus,
    LocationAttempt,
    Schedule,
    User,
)
from database.repositories import (
    AttendanceRepository,
    GroupRepository,
    LessonSessionRepository,
    ScheduleRepository,
    UserRepository,
)
from utils.geofence import GeoPoint, check_geofence
from utils.notifications import lesson_started_msg, student_arrived_msg, location_outside_msg
from utils.time_utils import now_local, today_weekday


class GeofenceError(Exception):
    """Raised when the user's location is outside the branch geofence."""

    def __init__(self, distance: float, radius: int) -> None:
        self.distance = distance
        self.radius = radius
        super().__init__(f"Outside geofence: {distance:.0f}m > {radius}m")


class NoActiveScheduleError(Exception):
    """Raised when no schedule is found for the user at the current time."""


class SessionAlreadyActiveError(Exception):
    """Raised when a lesson session is already started."""


class LessonService:
    def __init__(self, session: AsyncSession, bot: Bot) -> None:
        self._session = session
        self._bot = bot
        self._schedule_repo = ScheduleRepository(session)
        self._ls_repo = LessonSessionRepository(session)
        self._att_repo = AttendanceRepository(session)
        self._user_repo = UserRepository(session)
        self._group_repo = GroupRepository(session)

    # ─────────────────────────────────────────────────────────────────────────
    # Teacher flow
    # ─────────────────────────────────────────────────────────────────────────

    async def get_teacher_today_schedules(self, teacher_id: int) -> List[Schedule]:
        return list(
            await self._schedule_repo.get_teacher_schedules_for_weekday(
                teacher_id, today_weekday()
            )
        )

    async def start_lesson(
        self,
        teacher: User,
        schedule_id: int,
        lat: float,
        lng: float,
        late: bool = False,
    ) -> LessonSession:
        """
        Teacher starts a lesson:
        1. Validate geofence.
        2. Create or retrieve the LessonSession for today.
        3. Notify students + parents.
        """
        schedule = await self._schedule_repo.get_by_id(schedule_id)
        if not schedule:
            raise NoActiveScheduleError("Schedule not found.")
        if schedule.teacher_id != teacher.id:
            raise PermissionError("Schedule does not belong to this teacher.")

        # Geofence check
        user_point = GeoPoint(lat, lng)
        branch_point = GeoPoint(schedule.branch.latitude, schedule.branch.longitude)
        geo = check_geofence(user_point, branch_point, schedule.branch.radius_meters)

        # Audit log
        self._session.add(
            LocationAttempt(
                user_id=teacher.id,
                latitude=lat,
                longitude=lng,
                is_valid=geo.is_valid,
                distance_meters=geo.distance_meters,
            )
        )

        if not geo.is_valid:
            raise GeofenceError(geo.distance_meters, geo.allowed_radius)

        now = now_local()
        today = now.date()

        # Idempotent session creation
        existing = await self._ls_repo.get_for_schedule_and_date(schedule_id, today)
        if existing and existing.status == LessonSessionStatus.started:
            raise SessionAlreadyActiveError("Lesson already started.")

        status = LessonSessionStatus.late_started if late else LessonSessionStatus.started

        if existing:
            await self._ls_repo.update_status(
                existing.id,
                status,
                actual_start_time=now,
                teacher_lat=lat,
                teacher_lng=lng,
            )
            lesson_session = await self._ls_repo.get_by_id(existing.id)
        else:
            lesson_session = await self._ls_repo.create(
                schedule_id=schedule_id,
                lesson_date=today,
                actual_start_time=now,
                status=status,
                teacher_lat=lat,
                teacher_lng=lng,
            )
            # Re-fetch with relationships
            lesson_session = await self._ls_repo.get_by_id(lesson_session.id)

        # Pre-create absent attendance for all enrolled students
        students = await self._group_repo.list_students(schedule.group_id)
        for student in students:
            await self._att_repo.upsert(
                lesson_session_id=lesson_session.id,
                student_id=student.id,
                status=AttendanceStatus.absent,
            )

        await self._session.commit()

        # Notifications (best-effort — don't fail the whole flow if Telegram errors)
        await self._notify_lesson_started(lesson_session, students)

        return lesson_session

    async def end_lesson(self, teacher: User, session_id: int) -> LessonSession:
        lesson_session = await self._ls_repo.get_by_id(session_id)
        if not lesson_session:
            raise ValueError("Session not found.")
        if lesson_session.schedule.teacher_id != teacher.id:
            raise PermissionError("Not your lesson.")

        now = now_local()
        await self._ls_repo.update_status(
            session_id,
            LessonSessionStatus.completed,
            actual_end_time=now,
        )
        await self._session.commit()

        # Send rating requests to students
        students_with_attendance = await self._att_repo.list_for_session(session_id)
        for att in students_with_attendance:
            await self._send_rating_request(att.student, session_id)

        return await self._ls_repo.get_by_id(session_id)

    async def cancel_lesson(
        self, teacher: User, session_id: int, notes: Optional[str] = None
    ) -> None:
        lesson_session = await self._ls_repo.get_by_id(session_id)
        if lesson_session.schedule.teacher_id != teacher.id:
            raise PermissionError("Not your lesson.")
        await self._ls_repo.update_status(
            session_id,
            LessonSessionStatus.cancelled,
            actual_end_time=now_local(),
            notes=notes,
        )
        await self._session.commit()

    # ─────────────────────────────────────────────────────────────────────────
    # Student flow
    # ─────────────────────────────────────────────────────────────────────────

    async def student_check_in(
        self, student: User, lat: float, lng: float
    ) -> Tuple[Attendance, LessonSession]:
        """
        1. Find active session for student.
        2. Validate geofence.
        3. Mark attendance as present.
        4. Notify parent(s).
        """
        now = now_local()
        lesson_session = await self._ls_repo.get_active_session_for_student(student.id, now)
        if not lesson_session:
            raise NoActiveScheduleError("No active lesson found for you right now.")

        branch = lesson_session.schedule.branch
        user_point = GeoPoint(lat, lng)
        branch_point = GeoPoint(branch.latitude, branch.longitude)
        geo = check_geofence(user_point, branch_point, branch.radius_meters)

        self._session.add(
            LocationAttempt(
                user_id=student.id,
                lesson_session_id=lesson_session.id,
                latitude=lat,
                longitude=lng,
                is_valid=geo.is_valid,
                distance_meters=geo.distance_meters,
            )
        )

        if not geo.is_valid:
            await self._session.commit()  # persist the failed attempt
            raise GeofenceError(geo.distance_meters, geo.allowed_radius)

        # Determine late status
        schedule = lesson_session.schedule
        scheduled_start = datetime.combine(
            lesson_session.lesson_date, schedule.start_time
        ).replace(tzinfo=now.tzinfo)
        grace_minutes = 10
        is_late = (now - scheduled_start).total_seconds() > grace_minutes * 60

        att_status = AttendanceStatus.late if is_late else AttendanceStatus.present

        attendance = await self._att_repo.upsert(
            lesson_session_id=lesson_session.id,
            student_id=student.id,
            status=att_status,
            check_in_time=now,
            student_lat=lat,
            student_lng=lng,
            location_valid=True,
        )
        await self._session.commit()

        # Notify parents
        parents = await self._user_repo.get_parents_of_student(student.id)
        for parent in parents:
            try:
                await self._bot.send_message(
                    chat_id=parent.telegram_id,
                    text=student_arrived_msg(student, lesson_session),
                    parse_mode="HTML",
                )
            except Exception:
                pass  # don't crash on delivery failures

        return attendance, lesson_session

    # ─────────────────────────────────────────────────────────────────────────
    # Private helpers
    # ─────────────────────────────────────────────────────────────────────────

    async def _notify_lesson_started(
        self, lesson_session: LessonSession, students: List[User]
    ) -> None:
        msg = lesson_started_msg(lesson_session)
        for student in students:
            try:
                await self._bot.send_message(
                    chat_id=student.telegram_id, text=msg, parse_mode="HTML"
                )
            except Exception:
                pass
            parents = await self._user_repo.get_parents_of_student(student.id)
            for parent in parents:
                try:
                    await self._bot.send_message(
                        chat_id=parent.telegram_id, text=msg, parse_mode="HTML"
                    )
                except Exception:
                    pass

    async def _send_rating_request(self, student: User, session_id: int) -> None:
        from bot.keyboards.student_kb import rating_keyboard

        try:
            await self._bot.send_message(
                chat_id=student.telegram_id,
                text=(
                    "⭐ <b>Darsni baholang</b>\n\n"
                    "Bugungi dars qanday bo'ldi? 1-5 ball bering:"
                ),
                reply_markup=rating_keyboard(session_id),
                parse_mode="HTML",
            )
        except Exception:
            pass

"""
scheduler/jobs.py
APScheduler jobs for reminders and automated tasks.
Run by calling setup_scheduler(bot) at startup.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from config import settings
from database.engine import async_session_factory
from database.models import LessonSessionStatus
from database.repositories import (
    LessonSessionRepository,
    PaymentRepository,
    ScheduleRepository,
    UserRepository,
)
from utils.notifications import lesson_reminder_msg, payment_reminder_msg
from utils.time_utils import now_local

log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Job: daily morning lesson session seed (08:00 local)
# Creates a pending LessonSession row for each schedule that runs today.
# This makes it easy for teachers to pick their session without extra queries.
# ─────────────────────────────────────────────────────────────────────────────


async def seed_today_sessions() -> None:
    log.info("scheduler: seeding today's lesson sessions")
    now = now_local()
    today = now.date()
    weekday = now.weekday()

    async with async_session_factory() as session:
        sched_repo = ScheduleRepository(session)
        ls_repo = LessonSessionRepository(session)

        # Get all active schedules for today's weekday
        from sqlalchemy import select
        from database.models import Schedule

        result = await session.execute(
            select(Schedule).where(
                Schedule.weekday == weekday,
                Schedule.is_active.is_(True),
            )
        )
        schedules = result.scalars().all()

        for sched in schedules:
            existing = await ls_repo.get_for_schedule_and_date(sched.id, today)
            if not existing:
                await ls_repo.create(
                    schedule_id=sched.id,
                    lesson_date=today,
                    status=LessonSessionStatus.pending,
                )

        await session.commit()
    log.info("scheduler: seeded %d sessions for %s", len(schedules), today)


# ─────────────────────────────────────────────────────────────────────────────
# Job: morning reminder to all parties (09:00 local)
# ─────────────────────────────────────────────────────────────────────────────


async def morning_reminder(bot: Bot) -> None:
    log.info("scheduler: sending morning reminders")
    now = now_local()
    weekday = now.weekday()

    async with async_session_factory() as session:
        from sqlalchemy import select
        from database.models import Schedule, StudentGroup, ParentStudent, User, UserStatus

        result = await session.execute(
            select(Schedule)
            .where(Schedule.weekday == weekday, Schedule.is_active.is_(True))
        )
        schedules = result.scalars().all()

        # Load full relationships (lazy-ish approach per schedule)
        for sched in schedules:
            from database.repositories import BranchRepository, GroupRepository
            g_repo = GroupRepository(session)
            u_repo = UserRepository(session)

            # Load branch & group names for message
            from sqlalchemy.orm import selectinload
            from sqlalchemy import select as sel2
            from database.models import Schedule as Sched
            full_sched_result = await session.execute(
                sel2(Sched)
                .options(
                    selectinload(Sched.group),
                    selectinload(Sched.branch),
                    selectinload(Sched.teacher),
                )
                .where(Sched.id == sched.id)
            )
            full_sched = full_sched_result.scalar_one()
            msg = lesson_reminder_msg(full_sched, minutes_left=0)  # morning = "today"

            # Notify teacher
            teacher = await u_repo.get_by_id(full_sched.teacher_id)
            if teacher:
                try:
                    await bot.send_message(
                        teacher.telegram_id,
                        f"🌅 <b>Bugungi dars eslatmasi</b>\n\n"
                        f"📚 Guruh: <b>{full_sched.group.name}</b>\n"
                        f"⏰ Vaqt: <b>{full_sched.start_time.strftime('%H:%M')}</b>\n"
                        f"🏢 Filial: <b>{full_sched.branch.name}</b>",
                        parse_mode="HTML",
                    )
                except Exception:
                    pass

            # Notify students + parents
            students = await g_repo.list_students(full_sched.group_id)
            for student in students:
                try:
                    await bot.send_message(student.telegram_id, msg, parse_mode="HTML")
                except Exception:
                    pass
                parents = await u_repo.get_parents_of_student(student.id)
                for parent in parents:
                    try:
                        await bot.send_message(parent.telegram_id, msg, parse_mode="HTML")
                    except Exception:
                        pass

    log.info("scheduler: morning reminders sent")


# ─────────────────────────────────────────────────────────────────────────────
# Job: pre-lesson reminder (runs every 5 minutes, checks window)
# Sends reminder if lesson starts in [REMINDER_MINUTES-2 … REMINDER_MINUTES+2]
# ─────────────────────────────────────────────────────────────────────────────


async def pre_lesson_reminder(bot: Bot) -> None:
    from datetime import datetime, timedelta as td
    import zoneinfo

    now = now_local()
    reminder_delta = timedelta(minutes=settings.reminder_minutes_before)
    target_time = (now + reminder_delta).time()
    weekday = now.weekday()

    window_start = (now + reminder_delta - td(minutes=2)).time()
    window_end = (now + reminder_delta + td(minutes=2)).time()

    async with async_session_factory() as session:
        from sqlalchemy import select
        from database.models import Schedule
        from sqlalchemy.orm import selectinload

        result = await session.execute(
            select(Schedule)
            .options(
                selectinload(Schedule.group),
                selectinload(Schedule.branch),
                selectinload(Schedule.teacher),
            )
            .where(
                Schedule.weekday == weekday,
                Schedule.is_active.is_(True),
                Schedule.start_time >= window_start,
                Schedule.start_time <= window_end,
            )
        )
        schedules = result.scalars().all()

        u_repo = UserRepository(session)
        g_repo = GroupRepository(session) if schedules else None

        for sched in schedules:
            msg = lesson_reminder_msg(sched, settings.reminder_minutes_before)

            teacher = await u_repo.get_by_id(sched.teacher_id)
            if teacher:
                try:
                    await bot.send_message(teacher.telegram_id, msg, parse_mode="HTML")
                except Exception:
                    pass

            students = await g_repo.list_students(sched.group_id)
            for student in students:
                try:
                    await bot.send_message(student.telegram_id, msg, parse_mode="HTML")
                except Exception:
                    pass
                parents = await u_repo.get_parents_of_student(student.id)
                for parent in parents:
                    try:
                        await bot.send_message(parent.telegram_id, msg, parse_mode="HTML")
                    except Exception:
                        pass


# ─────────────────────────────────────────────────────────────────────────────
# Job: payment reminders (daily 10:00)
# ─────────────────────────────────────────────────────────────────────────────


async def payment_reminders(bot: Bot) -> None:
    log.info("scheduler: checking payment reminders")
    async with async_session_factory() as session:
        pay_repo = PaymentRepository(session)
        u_repo = UserRepository(session)

        # Update overdue statuses first
        await pay_repo.update_overdue()
        await session.commit()

        for days_ahead in settings.payment_reminder_day_list:
            payments = await pay_repo.list_due_in_days(days_ahead)
            for payment in payments:
                student = payment.student
                parents = await u_repo.get_parents_of_student(student.id)
                msg = payment_reminder_msg(
                    float(payment.amount), payment.currency, payment.due_date, days_ahead
                )
                # Notify parents primarily
                for parent in parents:
                    try:
                        await bot.send_message(parent.telegram_id, msg, parse_mode="HTML")
                    except Exception:
                        pass
                # Also notify student directly
                try:
                    await bot.send_message(student.telegram_id, msg, parse_mode="HTML")
                except Exception:
                    pass

    log.info("scheduler: payment reminders sent")


# ─────────────────────────────────────────────────────────────────────────────
# Scheduler setup
# ─────────────────────────────────────────────────────────────────────────────


def setup_scheduler(bot: Bot) -> AsyncIOScheduler:
    tz = settings.timezone
    scheduler = AsyncIOScheduler(timezone=tz)

    # Seed today's lesson sessions at 07:55 (before reminders fire)
    scheduler.add_job(
        seed_today_sessions,
        CronTrigger(hour=7, minute=55, timezone=tz),
        id="seed_sessions",
        replace_existing=True,
    )

    # Morning reminder at 09:00
    scheduler.add_job(
        morning_reminder,
        CronTrigger(hour=9, minute=0, timezone=tz),
        id="morning_reminder",
        args=[bot],
        replace_existing=True,
    )

    # Pre-lesson reminder every 5 minutes (checks time window internally)
    scheduler.add_job(
        pre_lesson_reminder,
        "interval",
        minutes=5,
        id="pre_lesson_reminder",
        args=[bot],
        replace_existing=True,
    )

    # Payment reminders at 10:00 daily
    scheduler.add_job(
        payment_reminders,
        CronTrigger(hour=10, minute=0, timezone=tz),
        id="payment_reminders",
        args=[bot],
        replace_existing=True,
    )

    return scheduler

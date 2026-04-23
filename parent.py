"""
handlers/parent.py
Parent panel: view child's today lesson, attendance, payment status.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.types import Message

from bot.middlewares.role_middleware import RoleFilter
from database.engine import async_session_factory
from database.models import PaymentStatus, UserRole
from database.repositories import (
    AttendanceRepository,
    PaymentRepository,
    ScheduleRepository,
    UserRepository,
)
from utils.time_utils import now_local, today_weekday

router = Router(name="parent")
router.message.filter(RoleFilter(UserRole.parent))


async def _get_children(parent_id: int):
    async with async_session_factory() as session:
        repo = UserRepository(session)
        return await repo.get_students_of_parent(parent_id)


# ─────────────────────────────────────────────────────────────────────────────
# Child's today lesson
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "📋 Farzandim darsi")
async def child_today_lesson(message: Message, db_user) -> None:
    children = await _get_children(db_user.id)
    if not children:
        await message.answer("❗ Sizga bog'langan o'quvchi yo'q.")
        return

    async with async_session_factory() as session:
        repo = ScheduleRepository(session)
        lines = []
        for child in children:
            schedules = await repo.get_student_schedules_for_weekday(
                child.id, today_weekday()
            )
            lines.append(f"👤 <b>{child.full_name}</b>")
            if schedules:
                for s in schedules:
                    lines.append(
                        f"  📚 {s.group.name}\n"
                        f"  👩‍🏫 {s.teacher.full_name}\n"
                        f"  ⏰ {s.start_time.strftime('%H:%M')} – {s.end_time.strftime('%H:%M')}\n"
                        f"  🏢 {s.branch.name}"
                    )
            else:
                lines.append("  📭 Bugun dars yo'q")

    await message.answer("\n".join(lines), parse_mode="HTML")


# ─────────────────────────────────────────────────────────────────────────────
# Child attendance
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "📊 Davomat")
async def child_attendance(message: Message, db_user) -> None:
    children = await _get_children(db_user.id)
    if not children:
        await message.answer("❗ Sizga bog'langan o'quvchi yo'q.")
        return

    now = now_local()
    async with async_session_factory() as session:
        repo = AttendanceRepository(session)
        sections = []
        for child in children:
            records = await repo.list_for_student(
                child.id, month=now.month, year=now.year
            )
            total = len(records)
            present = sum(1 for r in records if r.status.value == "present")
            absent = sum(1 for r in records if r.status.value == "absent")
            late = sum(1 for r in records if r.status.value == "late")
            pct = round(present / total * 100) if total else 0
            sections.append(
                f"👤 <b>{child.full_name}</b>\n"
                f"  📅 Jami: {total} | ✅ {present} | ❌ {absent} | ⏰ {late}\n"
                f"  📈 Davomat: <b>{pct}%</b>"
            )

    await message.answer(
        f"📊 <b>{now.strftime('%B %Y')} davomati</b>\n\n" + "\n\n".join(sections),
        parse_mode="HTML",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Payment status
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "💰 To'lov holati")
async def payment_status(message: Message, db_user) -> None:
    children = await _get_children(db_user.id)
    if not children:
        await message.answer("❗ Sizga bog'langan o'quvchi yo'q.")
        return

    async with async_session_factory() as session:
        repo = PaymentRepository(session)
        sections = []
        for child in children:
            payments = await repo.list_for_student(child.id)
            pending = [p for p in payments if p.status == PaymentStatus.pending]
            overdue = [p for p in payments if p.status == PaymentStatus.overdue]
            paid = [p for p in payments if p.status == PaymentStatus.paid]

            lines = [f"👤 <b>{child.full_name}</b>"]
            if overdue:
                for p in overdue:
                    lines.append(
                        f"  🔴 Muddati o'tgan: {p.amount:,.0f} {p.currency} "
                        f"(muddat: {p.due_date.strftime('%d.%m.%Y')})"
                    )
            if pending:
                for p in pending:
                    lines.append(
                        f"  ⏳ Kutilmoqda: {p.amount:,.0f} {p.currency} "
                        f"(muddat: {p.due_date.strftime('%d.%m.%Y')})"
                    )
            if not overdue and not pending:
                lines.append("  ✅ Barcha to'lovlar amalga oshirilgan")
            sections.append("\n".join(lines))

    await message.answer("\n\n".join(sections), parse_mode="HTML")


# ─────────────────────────────────────────────────────────────────────────────
# Notification settings info
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "🔔 Bildirishnomalar")
async def notification_info(message: Message) -> None:
    await message.answer(
        "🔔 <b>Bildirishnomalar</b>\n\n"
        "Siz quyidagi hodisalar haqida avtomatik xabardor qilinasiz:\n\n"
        "✅ Farzandingiz darsga kelganda\n"
        "▶️ Dars boshlanganida\n"
        "⏰ Dars boshlanishidan 30 daqiqa oldin\n"
        "💰 To'lov muddati yaqinlashganda",
        parse_mode="HTML",
    )

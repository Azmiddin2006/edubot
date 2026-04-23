"""
handlers/student.py
Student panel: view today's lesson, check in with location, view attendance, rate lessons.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.keyboards.inline_kb import rating_keyboard, skip_comment_keyboard
from bot.keyboards.main_menus import location_request_keyboard, student_menu
from bot.middlewares.role_middleware import RoleFilter
from bot.states import StudentCheckInSG, StudentRatingSG
from database.engine import async_session_factory
from database.models import UserRole
from database.repositories import (
    AttendanceRepository,
    RatingRepository,
    ScheduleRepository,
)
from services.lesson_service import GeofenceError, LessonService, NoActiveScheduleError
from utils.notifications import location_outside_msg
from utils.time_utils import now_local, today_weekday

router = Router(name="student")
router.message.filter(RoleFilter(UserRole.student))
router.callback_query.filter(RoleFilter(UserRole.student))


# ─────────────────────────────────────────────────────────────────────────────
# Today's lesson info
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "📋 Bugungi darsim")
async def today_lesson(message: Message, db_user) -> None:
    async with async_session_factory() as session:
        repo = ScheduleRepository(session)
        schedules = await repo.get_student_schedules_for_weekday(db_user.id, today_weekday())

    if not schedules:
        await message.answer("📭 Bugun dars yo'q.")
        return

    lines = ["📋 <b>Bugungi darslaringiz:</b>\n"]
    for s in schedules:
        lines.append(
            f"• <b>{s.group.name}</b>\n"
            f"  👩‍🏫 {s.teacher.full_name}\n"
            f"  ⏰ {s.start_time.strftime('%H:%M')} – {s.end_time.strftime('%H:%M')}\n"
            f"  🏢 {s.branch.name}"
        )
    await message.answer("\n".join(lines), parse_mode="HTML")


# ─────────────────────────────────────────────────────────────────────────────
# Check-in ("Keldim")
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "✅ Keldim")
async def check_in_start(message: Message, state: FSMContext) -> None:
    await state.set_state(StudentCheckInSG.waiting_location)
    await message.answer(
        "📍 Joylashuvingizni yuboring:",
        reply_markup=location_request_keyboard(),
    )


@router.message(StudentCheckInSG.waiting_location, F.location)
async def check_in_location(message: Message, state: FSMContext, db_user) -> None:
    lat = message.location.latitude
    lng = message.location.longitude

    try:
        async with async_session_factory() as session:
            svc = LessonService(session, message.bot)
            attendance, lesson_session = await svc.student_check_in(db_user, lat, lng)

        await state.clear()
        status_icon = "✅" if attendance.status.value == "present" else "⏰"
        status_label = "Keldi" if attendance.status.value == "present" else "Kech qoldi"

        await message.answer(
            f"{status_icon} <b>Kelganingiz qayd etildi!</b>\n\n"
            f"📚 Guruh: <b>{lesson_session.schedule.group.name}</b>\n"
            f"👩‍🏫 O'qituvchi: <b>{lesson_session.schedule.teacher.full_name}</b>\n"
            f"📊 Holat: <b>{status_label}</b>\n"
            f"📍 Joylashuv: markaz ichida ✅\n"
            f"Ota-onam xabardor qilindi. 🔔",
            reply_markup=student_menu(),
            parse_mode="HTML",
        )

    except GeofenceError as e:
        await state.clear()
        await message.answer(
            location_outside_msg(e.distance, e.radius),
            reply_markup=student_menu(),
            parse_mode="HTML",
        )

    except NoActiveScheduleError:
        await state.clear()
        await message.answer(
            "⚠️ Hozir faol dars topilmadi.\n\n"
            "Dars boshlanishini kuting yoki jadvalni tekshiring.",
            reply_markup=student_menu(),
        )

    except Exception as e:
        await state.clear()
        await message.answer(f"❌ Xatolik: {e}", reply_markup=student_menu())


@router.message(StudentCheckInSG.waiting_location)
async def check_in_no_location(message: Message) -> None:
    await message.answer(
        "❗ Iltimos, joylashuvingizni yuboring.",
        reply_markup=location_request_keyboard(),
    )


# ─────────────────────────────────────────────────────────────────────────────
# My attendance
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "📊 Davomatim")
async def my_attendance(message: Message, db_user) -> None:
    now = now_local()
    async with async_session_factory() as session:
        repo = AttendanceRepository(session)
        records = await repo.list_for_student(
            db_user.id, month=now.month, year=now.year
        )

    if not records:
        await message.answer(f"📭 {now.strftime('%B %Y')} uchun davomat yozuvi yo'q.")
        return

    total = len(records)
    present = sum(1 for r in records if r.status.value == "present")
    absent = sum(1 for r in records if r.status.value == "absent")
    late = sum(1 for r in records if r.status.value == "late")
    excused = sum(1 for r in records if r.status.value == "excused")
    pct = round(present / total * 100) if total else 0

    await message.answer(
        f"📊 <b>{now.strftime('%B %Y')} davomatingiz</b>\n\n"
        f"📅 Jami darslar: <b>{total}</b>\n"
        f"✅ Keldi: <b>{present}</b>\n"
        f"❌ Kelmadi: <b>{absent}</b>\n"
        f"⏰ Kech qoldi: <b>{late}</b>\n"
        f"📋 Uzrli: <b>{excused}</b>\n"
        f"📈 Davomat: <b>{pct}%</b>",
        parse_mode="HTML",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Lesson rating (triggered by callback from lesson end)
# ─────────────────────────────────────────────────────────────────────────────


@router.callback_query(F.data.startswith("rate:"))
async def rate_lesson(callback: CallbackQuery, state: FSMContext) -> None:
    _, session_id, rating = callback.data.split(":")
    session_id, rating = int(session_id), int(rating)

    # Check not already rated
    async with async_session_factory() as session:
        repo = RatingRepository(session)
        existing = await repo.get(session_id, callback.from_user.id)

    if existing:
        await callback.answer("✅ Siz allaqachon baholagan edingiz.", show_alert=True)
        return

    await state.set_state(StudentRatingSG.waiting_comment)
    await state.update_data(session_id=session_id, rating=rating)

    stars = "⭐" * rating
    await callback.message.edit_text(
        f"Siz <b>{stars}</b> ({rating}/5) baho berdingiz.\n\n"
        "Izoh qoldirmoqchimisiz?",
        reply_markup=skip_comment_keyboard(session_id, rating),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(StudentRatingSG.waiting_comment, F.text)
async def rating_comment(message: Message, state: FSMContext, db_user) -> None:
    data = await state.get_data()
    await _save_rating(message.bot, db_user.id, data["session_id"], data["rating"], message.text)
    await state.clear()
    await message.answer("✅ Bahoyingiz saqlandi. Rahmat! 🙏", reply_markup=student_menu())


@router.callback_query(StudentRatingSG.waiting_comment, F.data.startswith("rate_skip:"))
async def rating_skip_comment(callback: CallbackQuery, state: FSMContext, db_user) -> None:
    _, session_id, rating = callback.data.split(":")
    await _save_rating(callback.bot, db_user.id, int(session_id), int(rating), None)
    await state.clear()
    await callback.message.edit_text("✅ Bahoyingiz saqlandi. Rahmat! 🙏")
    await callback.answer()


@router.message(F.text == "⭐ Baholar")
async def my_ratings(message: Message, db_user) -> None:
    # Show last 5 ratings given by the student
    async with async_session_factory() as session:
        from sqlalchemy import select
        from database.models import LessonRating, LessonSession, Schedule

        result = await session.execute(
            select(LessonRating)
            .where(LessonRating.student_id == db_user.id)
            .order_by(LessonRating.created_at.desc())
            .limit(5)
        )
        ratings = result.scalars().all()

    if not ratings:
        await message.answer("📭 Hali baholagan darslaringiz yo'q.")
        return

    lines = ["⭐ <b>So'nggi baholaringiz:</b>\n"]
    for r in ratings:
        lines.append(
            f"{'⭐' * r.rating} ({r.rating}/5)\n"
            f"  {r.created_at.strftime('%d.%m.%Y')}"
            + (f"\n  💬 {r.comment}" if r.comment else "")
        )
    await message.answer("\n\n".join(lines), parse_mode="HTML")


async def _save_rating(bot, student_id: int, session_id: int, rating: int, comment) -> None:
    async with async_session_factory() as session:
        repo = RatingRepository(session)
        await repo.create(
            lesson_session_id=session_id,
            student_id=student_id,
            rating=rating,
            comment=comment,
        )
        await session.commit()

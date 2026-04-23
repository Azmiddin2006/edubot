"""
handlers/teacher.py
Teacher panel: start/end/cancel lessons, attendance management.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.keyboards.inline_kb import (
    attendance_status_keyboard,
    attendance_student_list_keyboard,
    schedule_selection_keyboard,
    session_selection_keyboard,
)
from bot.keyboards.main_menus import location_request_keyboard, teacher_menu
from bot.middlewares.role_middleware import RoleFilter
from bot.states import (
    TeacherAttendanceSG,
    TeacherCancelLessonSG,
    TeacherEndLessonSG,
    TeacherStartLessonSG,
)
from database.engine import async_session_factory
from database.models import LessonSessionStatus, UserRole
from database.repositories import AttendanceRepository, LessonSessionRepository
from services.lesson_service import (
    GeofenceError,
    LessonService,
    NoActiveScheduleError,
    SessionAlreadyActiveError,
)
from utils.notifications import location_outside_msg
from utils.time_utils import now_local, today_weekday

router = Router(name="teacher")
router.message.filter(RoleFilter(UserRole.teacher))
router.callback_query.filter(RoleFilter(UserRole.teacher))


# ─────────────────────────────────────────────────────────────────────────────
# Today's lessons
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "📋 Bugungi darslar")
async def today_lessons(message: Message, db_user) -> None:
    async with async_session_factory() as session:
        from database.repositories import ScheduleRepository
        repo = ScheduleRepository(session)
        schedules = await repo.get_teacher_schedules_for_weekday(db_user.id, today_weekday())

    if not schedules:
        await message.answer("📭 Bugun dars yo'q.")
        return

    lines = ["📋 <b>Bugungi darslaringiz:</b>\n"]
    for s in schedules:
        lines.append(
            f"• <b>{s.group.name}</b> — {s.start_time.strftime('%H:%M')}-{s.end_time.strftime('%H:%M')}\n"
            f"  🏢 {s.branch.name}"
        )
    await message.answer("\n".join(lines), parse_mode="HTML")


# ─────────────────────────────────────────────────────────────────────────────
# Start lesson
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text.in_(["▶️ Darsni boshlash", "⏰ Kech boshlash"]))
async def start_lesson_pick_schedule(message: Message, state: FSMContext, db_user) -> None:
    is_late = message.text == "⏰ Kech boshlash"
    await state.update_data(is_late=is_late)

    async with async_session_factory() as session:
        from database.repositories import ScheduleRepository
        repo = ScheduleRepository(session)
        schedules = await repo.get_teacher_schedules_for_weekday(db_user.id, today_weekday())

    if not schedules:
        await message.answer("📭 Bugun o'qitiladigan dars jadvali topilmadi.")
        return

    await state.set_state(TeacherStartLessonSG.choosing_schedule)
    await message.answer(
        "Qaysi darsni boshlayapsiz?",
        reply_markup=schedule_selection_keyboard(schedules),
    )


@router.callback_query(TeacherStartLessonSG.choosing_schedule, F.data.startswith("sched_sel:"))
async def start_lesson_sched_chosen(callback: CallbackQuery, state: FSMContext) -> None:
    schedule_id = int(callback.data.split(":")[1])
    await state.update_data(schedule_id=schedule_id)
    await state.set_state(TeacherStartLessonSG.waiting_location)
    await callback.message.answer(
        "📍 Joylashuvingizni yuboring:",
        reply_markup=location_request_keyboard(),
    )
    await callback.answer()


@router.message(TeacherStartLessonSG.waiting_location, F.location)
async def start_lesson_location(message: Message, state: FSMContext, db_user) -> None:
    data = await state.get_data()
    schedule_id = data["schedule_id"]
    is_late = data.get("is_late", False)

    lat = message.location.latitude
    lng = message.location.longitude

    try:
        async with async_session_factory() as session:
            svc = LessonService(session, message.bot)
            lesson_session = await svc.start_lesson(
                db_user, schedule_id, lat, lng, late=is_late
            )

        await state.clear()
        status_label = "⏰ Kech boshlandi" if is_late else "✅ Dars boshlandi"
        await message.answer(
            f"{status_label}\n\n"
            f"📚 Guruh: <b>{lesson_session.schedule.group.name}</b>\n"
            f"🏢 Filial: <b>{lesson_session.schedule.branch.name}</b>\n"
            f"📍 Joylashuv: tasdiqlandi ✅\n\n"
            "O'quvchilar va ota-onalar xabardor qilindi. 🔔",
            reply_markup=teacher_menu(),
            parse_mode="HTML",
        )
    except GeofenceError as e:
        await state.clear()
        await message.answer(
            location_outside_msg(e.distance, e.radius),
            reply_markup=teacher_menu(),
            parse_mode="HTML",
        )
    except SessionAlreadyActiveError:
        await state.clear()
        await message.answer(
            "⚠️ Bu dars allaqachon boshlangan.",
            reply_markup=teacher_menu(),
        )
    except Exception as e:
        await state.clear()
        await message.answer(f"❌ Xatolik yuz berdi: {e}", reply_markup=teacher_menu())


@router.message(TeacherStartLessonSG.waiting_location)
async def start_lesson_no_location(message: Message) -> None:
    await message.answer(
        "❗ Iltimos, joylashuvingizni yuboring (tugmani bosing).",
        reply_markup=location_request_keyboard(),
    )


# ─────────────────────────────────────────────────────────────────────────────
# End lesson
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "⏹ Darsni yakunlash")
async def end_lesson_pick_session(message: Message, state: FSMContext, db_user) -> None:
    today = now_local().date()
    async with async_session_factory() as session:
        repo = LessonSessionRepository(session)
        sessions = await repo.list_for_teacher_today(db_user.id, today)

    active = [s for s in sessions if s.status in (
        LessonSessionStatus.started, LessonSessionStatus.late_started
    )]

    if not active:
        await message.answer("📭 Yakunlanishi kerak bo'lgan faol dars yo'q.")
        return

    await state.set_state(TeacherEndLessonSG.choosing_session)
    await message.answer(
        "Qaysi darsni yakunlayapsiz?",
        reply_markup=session_selection_keyboard(active, prefix="end_sess"),
    )


@router.callback_query(TeacherEndLessonSG.choosing_session, F.data.startswith("end_sess:"))
async def end_lesson_confirm(callback: CallbackQuery, state: FSMContext, db_user) -> None:
    session_id = int(callback.data.split(":")[1])
    try:
        async with async_session_factory() as session:
            svc = LessonService(session, callback.bot)
            lesson_session = await svc.end_lesson(db_user, session_id)

        await state.clear()
        await callback.message.edit_text(
            f"✅ <b>Dars yakunlandi!</b>\n\n"
            f"📚 Guruh: <b>{lesson_session.schedule.group.name}</b>\n"
            f"O'quvchilarga baholash so'rovi yuborildi. ⭐",
            parse_mode="HTML",
        )
    except Exception as e:
        await state.clear()
        await callback.message.edit_text(f"❌ Xatolik: {e}")
    await callback.answer()


# ─────────────────────────────────────────────────────────────────────────────
# Cancel lesson
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "❌ Darsni bekor qilish")
async def cancel_lesson_pick(message: Message, state: FSMContext, db_user) -> None:
    today = now_local().date()
    async with async_session_factory() as session:
        repo = LessonSessionRepository(session)
        sessions = await repo.list_for_teacher_today(db_user.id, today)

    cancellable = [s for s in sessions if s.status not in (
        LessonSessionStatus.completed, LessonSessionStatus.cancelled
    )]

    if not cancellable:
        await message.answer("📭 Bekor qilish uchun dars topilmadi.")
        return

    await state.set_state(TeacherCancelLessonSG.choosing_session)
    await message.answer(
        "Qaysi darsni bekor qilasiz?",
        reply_markup=session_selection_keyboard(cancellable, prefix="cancel_sess"),
    )


@router.callback_query(TeacherCancelLessonSG.choosing_session, F.data.startswith("cancel_sess:"))
async def cancel_lesson_reason(callback: CallbackQuery, state: FSMContext) -> None:
    session_id = int(callback.data.split(":")[1])
    await state.update_data(session_id=session_id)
    await state.set_state(TeacherCancelLessonSG.waiting_reason)
    await callback.message.edit_text(
        "Bekor qilish sababini kiriting (yoki /skip):"
    )
    await callback.answer()


@router.message(TeacherCancelLessonSG.waiting_reason)
async def cancel_lesson_do(message: Message, state: FSMContext, db_user) -> None:
    reason = None if message.text == "/skip" else message.text.strip()
    data = await state.get_data()
    async with async_session_factory() as session:
        svc = LessonService(session, message.bot)
        await svc.cancel_lesson(db_user, data["session_id"], notes=reason)
    await state.clear()
    await message.answer("✅ Dars bekor qilindi.", reply_markup=teacher_menu())


# ─────────────────────────────────────────────────────────────────────────────
# Manual attendance
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "📝 Davomat")
async def attendance_pick_session(message: Message, state: FSMContext, db_user) -> None:
    today = now_local().date()
    async with async_session_factory() as session:
        repo = LessonSessionRepository(session)
        sessions = await repo.list_for_teacher_today(db_user.id, today)

    if not sessions:
        await message.answer("📭 Bugun uchun dars sessiyasi topilmadi.")
        return

    await state.set_state(TeacherAttendanceSG.choosing_session)
    await message.answer(
        "Qaysi dars davomatini ko'rish/tahrirlash?",
        reply_markup=session_selection_keyboard(sessions, prefix="att_sess"),
    )


@router.callback_query(TeacherAttendanceSG.choosing_session, F.data.startswith("att_sess:"))
async def attendance_list(callback: CallbackQuery, state: FSMContext) -> None:
    session_id = int(callback.data.split(":")[1])
    await state.update_data(session_id=session_id)

    async with async_session_factory() as session:
        repo = AttendanceRepository(session)
        attendances = await repo.list_for_session(session_id)

    if not attendances:
        await callback.message.edit_text("📭 Hozircha davomat yozuvlari yo'q.")
        await callback.answer()
        return

    await state.set_state(TeacherAttendanceSG.choosing_student)
    await callback.message.edit_text(
        "O'quvchini tanlang (statusini o'zgartirish uchun):",
        reply_markup=attendance_student_list_keyboard(attendances, session_id),
    )
    await callback.answer()


@router.callback_query(TeacherAttendanceSG.choosing_student, F.data.startswith("att_student:"))
async def attendance_pick_status(callback: CallbackQuery, state: FSMContext) -> None:
    _, session_id, student_id = callback.data.split(":")
    await state.update_data(student_id=int(student_id))
    await state.set_state(TeacherAttendanceSG.choosing_status)
    await callback.message.edit_text(
        "Yangi statusni tanlang:",
        reply_markup=attendance_status_keyboard(int(session_id), int(student_id)),
    )
    await callback.answer()


@router.callback_query(TeacherAttendanceSG.choosing_status, F.data.startswith("att_set:"))
async def attendance_set(callback: CallbackQuery, state: FSMContext, db_user) -> None:
    _, session_id, student_id, status_val = callback.data.split(":")
    from database.models import AttendanceStatus

    async with async_session_factory() as session:
        repo = AttendanceRepository(session)
        await repo.upsert(
            lesson_session_id=int(session_id),
            student_id=int(student_id),
            status=AttendanceStatus(status_val),
            marked_by=db_user.id,
        )
        await session.commit()

    await state.clear()
    await callback.message.edit_text(
        f"✅ Davomat yangilandi: <b>{status_val}</b>", parse_mode="HTML"
    )
    await callback.answer()

"""
handlers/admin.py
Full admin panel: approve users, manage branches/groups/schedules,
assign students/parents, payments, and reports.
"""
from __future__ import annotations

import io
from datetime import date

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot.keyboards.inline_kb import (
    approve_reject_keyboard,
    branches_keyboard,
    groups_keyboard,
    pending_users_keyboard,
    report_month_keyboard,
    schedule_selection_keyboard,
    students_keyboard,
    teachers_keyboard,
    weekday_keyboard,
)
from bot.keyboards.main_menus import admin_menu
from bot.middlewares.role_middleware import RoleFilter
from bot.states import (
    AdminApproveSG,
    AdminAssignParentSG,
    AdminAssignStudentSG,
    AdminBranchSG,
    AdminGroupSG,
    AdminPaymentSG,
    AdminScheduleSG,
)
from config import settings
from database.engine import async_session_factory
from database.models import UserRole, UserStatus
from database.repositories import (
    BranchRepository,
    GroupRepository,
    PaymentRepository,
    ScheduleRepository,
    UserRepository,
)
from services.report_service import ReportService
from utils.time_utils import now_local

router = Router(name="admin")
router.message.filter(RoleFilter(UserRole.admin))
router.callback_query.filter(RoleFilter(UserRole.admin))


# ─────────────────────────────────────────────────────────────────────────────
# Main menu dispatcher
# ─────────────────────────────────────────────────────────────────────────────


@router.message(F.text == "👥 Foydalanuvchilar")
async def menu_users(message: Message) -> None:
    async with async_session_factory() as session:
        repo = UserRepository(session)
        pending = await repo.list_pending()
    if not pending:
        await message.answer("✅ Kutilayotgan ariza yo'q.")
        return
    await message.answer(
        f"📋 <b>{len(pending)} ta ariza ko'rib chiqilishini kutmoqda:</b>",
        reply_markup=pending_users_keyboard(pending),
        parse_mode="HTML",
    )


@router.message(F.text == "🏢 Filiallar")
async def menu_branches(message: Message, state: FSMContext) -> None:
    await state.set_state(AdminBranchSG.waiting_name)
    await message.answer(
        "🏢 Yangi filial qo'shish uchun <b>filial nomini</b> kiriting\n"
        "yoki /cancel — bekor qilish:",
        parse_mode="HTML",
    )


@router.message(F.text == "📚 Guruhlar")
async def menu_groups(message: Message, state: FSMContext) -> None:
    await state.set_state(AdminGroupSG.waiting_name)
    await message.answer(
        "📚 Yangi guruh nomini kiriting\nyoki /cancel — bekor qilish:"
    )


@router.message(F.text == "📅 Jadvallar")
async def menu_schedules(message: Message, state: FSMContext) -> None:
    async with async_session_factory() as session:
        repo = GroupRepository(session)
        groups = await repo.list_active()
    if not groups:
        await message.answer("❗ Avval guruh yarating.")
        return
    await state.set_state(AdminScheduleSG.waiting_group)
    await message.answer(
        "📅 Yangi jadval uchun guruhni tanlang:",
        reply_markup=groups_keyboard(groups, "sched_group"),
    )


@router.message(F.text == "📊 Hisobotlar")
async def menu_reports(message: Message) -> None:
    await message.answer(
        "📊 Hisobot oyini tanlang:",
        reply_markup=report_month_keyboard(),
    )


@router.message(F.text == "💰 To'lovlar")
async def menu_payments(message: Message, state: FSMContext) -> None:
    async with async_session_factory() as session:
        repo = UserRepository(session)
        students = await repo.list_by_role(UserRole.student)
    if not students:
        await message.answer("❗ Faol o'quvchilar yo'q.")
        return
    await state.set_state(AdminPaymentSG.waiting_student)
    await message.answer(
        "💰 To'lov qo'shish uchun o'quvchini tanlang:",
        reply_markup=students_keyboard(students, "pay_student"),
    )


@router.message(F.text == "🎓 O'quvchilar")
async def menu_assign_students(message: Message, state: FSMContext) -> None:
    async with async_session_factory() as session:
        repo = UserRepository(session)
        students = await repo.list_by_role(UserRole.student)
    if not students:
        await message.answer("❗ Faol o'quvchilar yo'q.")
        return
    await state.set_state(AdminAssignStudentSG.waiting_student)
    await message.answer(
        "🎓 Guruhga qo'shish uchun o'quvchini tanlang:",
        reply_markup=students_keyboard(students, "asgn_student"),
    )


@router.message(F.text == "👨‍👩‍👧 Ota-onalar")
async def menu_assign_parents(message: Message, state: FSMContext) -> None:
    async with async_session_factory() as session:
        repo = UserRepository(session)
        parents = await repo.list_by_role(UserRole.parent)
    if not parents:
        await message.answer("❗ Faol ota-onalar yo'q.")
        return
    await state.set_state(AdminAssignParentSG.waiting_parent)
    await message.answer(
        "👨‍👩‍👧 O'quvchiga bog'lash uchun ota-onani tanlang:",
        reply_markup=students_keyboard(parents, "asgn_parent"),
    )


# ─────────────────────────────────────────────────────────────────────────────
# User approval
# ─────────────────────────────────────────────────────────────────────────────


@router.callback_query(F.data.startswith("approve_view:"))
async def cb_approve_view(callback: CallbackQuery) -> None:
    user_id = int(callback.data.split(":")[1])
    async with async_session_factory() as session:
        repo = UserRepository(session)
        user = await repo.get_by_id(user_id)
    if not user:
        await callback.answer("Foydalanuvchi topilmadi.", show_alert=True)
        return
    text = (
        f"👤 <b>{user.full_name}</b>\n"
        f"📱 {user.phone or '—'}\n"
        f"🎭 Rol: <b>{user.role.value}</b>\n"
        f"🆔 Telegram ID: <code>{user.telegram_id}</code>\n"
        f"📅 Ariza: {user.created_at.strftime('%d.%m.%Y %H:%M')}"
    )
    await callback.message.edit_text(
        text,
        reply_markup=approve_reject_keyboard(user_id),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("approve:"))
async def cb_approve(callback: CallbackQuery) -> None:
    user_id = int(callback.data.split(":")[1])
    async with async_session_factory() as session:
        repo = UserRepository(session)
        await repo.update_status(user_id, UserStatus.active)
        user = await repo.get_by_id(user_id)
        await session.commit()

    await callback.message.edit_text(
        f"✅ <b>{user.full_name}</b> tasdiqlandi.", parse_mode="HTML"
    )
    await callback.answer("Tasdiqlandi ✅")

    # Notify the user
    from bot.keyboards.main_menus import (
        admin_menu,
        parent_menu,
        student_menu,
        teacher_menu,
    )
    role_menus = {
        UserRole.admin: admin_menu(),
        UserRole.teacher: teacher_menu(),
        UserRole.student: student_menu(),
        UserRole.parent: parent_menu(),
    }
    try:
        await callback.bot.send_message(
            chat_id=user.telegram_id,
            text=(
                "✅ <b>Arizangiz tasdiqlandi!</b>\n\n"
                f"Siz endi {user.role.value} sifatida tizimga kirdingiz. Xush kelibsiz! 🎉"
            ),
            reply_markup=role_menus.get(user.role),
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("reject:"))
async def cb_reject(callback: CallbackQuery) -> None:
    user_id = int(callback.data.split(":")[1])
    async with async_session_factory() as session:
        repo = UserRepository(session)
        await repo.update_status(user_id, UserStatus.rejected)
        user = await repo.get_by_id(user_id)
        await session.commit()

    await callback.message.edit_text(
        f"❌ <b>{user.full_name}</b> rad etildi.", parse_mode="HTML"
    )
    await callback.answer("Rad etildi ❌")
    try:
        await callback.bot.send_message(
            chat_id=user.telegram_id,
            text="❌ Arizangiz rad etildi. Qo'shimcha ma'lumot uchun admin bilan bog'laning.",
        )
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────────────────────
# Branch creation FSM
# ─────────────────────────────────────────────────────────────────────────────


@router.message(AdminBranchSG.waiting_name, F.text)
async def branch_name(message: Message, state: FSMContext) -> None:
    await state.update_data(name=message.text.strip())
    await state.set_state(AdminBranchSG.waiting_address)
    await message.answer("Filial manzilini kiriting:")


@router.message(AdminBranchSG.waiting_address, F.text)
async def branch_address(message: Message, state: FSMContext) -> None:
    await state.update_data(address=message.text.strip())
    await state.set_state(AdminBranchSG.waiting_latitude)
    await message.answer(
        "📍 Filialning <b>kenglik (latitude)</b> koordinatasini kiriting:\n"
        "<i>Misol: 41.2995</i>",
        parse_mode="HTML",
    )


@router.message(AdminBranchSG.waiting_latitude, F.text)
async def branch_lat(message: Message, state: FSMContext) -> None:
    try:
        lat = float(message.text.replace(",", "."))
        assert -90 <= lat <= 90
    except (ValueError, AssertionError):
        await message.answer("❗ Noto'g'ri qiymat. Kenglikni to'g'ri kiriting (masalan: 41.2995)")
        return
    await state.update_data(latitude=lat)
    await state.set_state(AdminBranchSG.waiting_longitude)
    await message.answer(
        "📍 Filialning <b>uzunlik (longitude)</b> koordinatasini kiriting:\n"
        "<i>Misol: 69.2401</i>",
        parse_mode="HTML",
    )


@router.message(AdminBranchSG.waiting_longitude, F.text)
async def branch_lng(message: Message, state: FSMContext) -> None:
    try:
        lng = float(message.text.replace(",", "."))
        assert -180 <= lng <= 180
    except (ValueError, AssertionError):
        await message.answer("❗ Noto'g'ri qiymat. Uzunlikni to'g'ri kiriting.")
        return
    await state.update_data(longitude=lng)
    await state.set_state(AdminBranchSG.waiting_radius)
    await message.answer(
        f"📏 Geofence radiusini metrda kiriting (standart: {settings.default_geofence_radius}m):\n"
        "<i>Faqat raqam kiriting, masalan: 100</i>",
        parse_mode="HTML",
    )


@router.message(AdminBranchSG.waiting_radius, F.text)
async def branch_radius(message: Message, state: FSMContext) -> None:
    try:
        radius = int(message.text.strip())
        assert 10 <= radius <= 5000
    except (ValueError, AssertionError):
        await message.answer("❗ Radius 10 dan 5000 gacha bo'lishi kerak.")
        return

    data = await state.get_data()
    async with async_session_factory() as session:
        repo = BranchRepository(session)
        branch = await repo.create(
            name=data["name"],
            address=data.get("address"),
            latitude=data["latitude"],
            longitude=data["longitude"],
            radius_meters=radius,
        )
        await session.commit()

    await state.clear()
    await message.answer(
        f"✅ <b>{branch.name}</b> filiali yaratildi!\n"
        f"📍 {branch.latitude}, {branch.longitude}\n"
        f"📏 Radius: {branch.radius_meters}m",
        reply_markup=admin_menu(),
        parse_mode="HTML",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Group creation FSM
# ─────────────────────────────────────────────────────────────────────────────


@router.message(AdminGroupSG.waiting_name, F.text)
async def group_name(message: Message, state: FSMContext) -> None:
    await state.update_data(name=message.text.strip())
    async with async_session_factory() as session:
        repo = BranchRepository(session)
        branches = await repo.list_active()
    if not branches:
        await message.answer("❗ Avval filial yarating.")
        await state.clear()
        return
    await state.set_state(AdminGroupSG.waiting_branch)
    await message.answer(
        "Guruh qaysi filialga tegishli?",
        reply_markup=branches_keyboard(branches),
    )


@router.callback_query(AdminGroupSG.waiting_branch, F.data.startswith("branch_sel:"))
async def group_branch(callback: CallbackQuery, state: FSMContext) -> None:
    branch_id = int(callback.data.split(":")[1])
    data = await state.get_data()
    async with async_session_factory() as session:
        repo = GroupRepository(session)
        group = await repo.create(name=data["name"], branch_id=branch_id)
        await session.commit()
    await state.clear()
    await callback.message.edit_text(
        f"✅ <b>{group.name}</b> guruhi yaratildi!", parse_mode="HTML"
    )
    await callback.answer()


# ─────────────────────────────────────────────────────────────────────────────
# Schedule creation FSM
# ─────────────────────────────────────────────────────────────────────────────


@router.callback_query(AdminScheduleSG.waiting_group, F.data.startswith("sched_group:"))
async def sched_group(callback: CallbackQuery, state: FSMContext) -> None:
    group_id = int(callback.data.split(":")[1])
    await state.update_data(group_id=group_id)
    async with async_session_factory() as session:
        repo = BranchRepository(session)
        branches = await repo.list_active()
    await state.set_state(AdminScheduleSG.waiting_branch)
    await callback.message.edit_text(
        "Dars o'tiladigan filialni tanlang:", reply_markup=branches_keyboard(branches)
    )
    await callback.answer()


@router.callback_query(AdminScheduleSG.waiting_branch, F.data.startswith("branch_sel:"))
async def sched_branch(callback: CallbackQuery, state: FSMContext) -> None:
    branch_id = int(callback.data.split(":")[1])
    await state.update_data(branch_id=branch_id)
    async with async_session_factory() as session:
        repo = UserRepository(session)
        teachers = await repo.list_by_role(UserRole.teacher)
    await state.set_state(AdminScheduleSG.waiting_teacher)
    await callback.message.edit_text(
        "O'qituvchini tanlang:", reply_markup=teachers_keyboard(teachers)
    )
    await callback.answer()


@router.callback_query(AdminScheduleSG.waiting_teacher, F.data.startswith("teacher_sel:"))
async def sched_teacher(callback: CallbackQuery, state: FSMContext) -> None:
    teacher_id = int(callback.data.split(":")[1])
    await state.update_data(teacher_id=teacher_id)
    await state.set_state(AdminScheduleSG.waiting_weekday)
    await callback.message.edit_text(
        "Dars kunini tanlang:", reply_markup=weekday_keyboard()
    )
    await callback.answer()


@router.callback_query(AdminScheduleSG.waiting_weekday, F.data.startswith("weekday:"))
async def sched_weekday(callback: CallbackQuery, state: FSMContext) -> None:
    weekday = int(callback.data.split(":")[1])
    await state.update_data(weekday=weekday)
    await state.set_state(AdminScheduleSG.waiting_start_time)
    await callback.message.edit_text("Dars boshlanish vaqtini kiriting (HH:MM, masalan: 09:00):")
    await callback.answer()


@router.message(AdminScheduleSG.waiting_start_time, F.text)
async def sched_start_time(message: Message, state: FSMContext) -> None:
    from datetime import time as dt_time
    try:
        h, m = message.text.strip().split(":")
        t = dt_time(int(h), int(m))
    except Exception:
        await message.answer("❗ Noto'g'ri format. HH:MM ko'rinishida kiriting.")
        return
    await state.update_data(start_time=t.strftime("%H:%M"))
    await state.set_state(AdminScheduleSG.waiting_end_time)
    await message.answer("Dars tugash vaqtini kiriting (HH:MM):")


@router.message(AdminScheduleSG.waiting_end_time, F.text)
async def sched_end_time(message: Message, state: FSMContext) -> None:
    from datetime import time as dt_time
    try:
        h, m = message.text.strip().split(":")
        t = dt_time(int(h), int(m))
    except Exception:
        await message.answer("❗ Noto'g'ri format. HH:MM ko'rinishida kiriting.")
        return

    data = await state.get_data()
    start = dt_time(*map(int, data["start_time"].split(":")))
    if t <= start:
        await message.answer("❗ Tugash vaqti boshlanish vaqtidan keyin bo'lishi kerak.")
        return

    days = ["Dushanba","Seshanba","Chorshanba","Payshanba","Juma","Shanba","Yakshanba"]

    async with async_session_factory() as session:
        repo = ScheduleRepository(session)
        sched = await repo.create(
            group_id=data["group_id"],
            branch_id=data["branch_id"],
            teacher_id=data["teacher_id"],
            weekday=data["weekday"],
            start_time=start,
            end_time=t,
        )
        await session.commit()

    await state.clear()
    await message.answer(
        f"✅ <b>Jadval yaratildi!</b>\n\n"
        f"📅 Kun: {days[data['weekday']]}\n"
        f"⏰ Vaqt: {data['start_time']} – {t.strftime('%H:%M')}",
        reply_markup=admin_menu(),
        parse_mode="HTML",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Assign student to group
# ─────────────────────────────────────────────────────────────────────────────


@router.callback_query(AdminAssignStudentSG.waiting_student, F.data.startswith("asgn_student:"))
async def assign_student_chosen(callback: CallbackQuery, state: FSMContext) -> None:
    student_id = int(callback.data.split(":")[1])
    await state.update_data(student_id=student_id)
    async with async_session_factory() as session:
        repo = GroupRepository(session)
        groups = await repo.list_active()
    await state.set_state(AdminAssignStudentSG.waiting_group)
    await callback.message.edit_text(
        "Qaysi guruhga qo'shilsin?",
        reply_markup=groups_keyboard(groups, "asgn_group"),
    )
    await callback.answer()


@router.callback_query(AdminAssignStudentSG.waiting_group, F.data.startswith("asgn_group:"))
async def assign_student_group(callback: CallbackQuery, state: FSMContext) -> None:
    group_id = int(callback.data.split(":")[1])
    data = await state.get_data()
    async with async_session_factory() as session:
        g_repo = GroupRepository(session)
        u_repo = UserRepository(session)
        await g_repo.add_student(data["student_id"], group_id)
        student = await u_repo.get_by_id(data["student_id"])
        group = await g_repo.get_by_id(group_id)
        await session.commit()
    await state.clear()
    await callback.message.edit_text(
        f"✅ <b>{student.full_name}</b> → <b>{group.name}</b> guruhiga qo'shildi!",
        parse_mode="HTML",
    )
    await callback.answer()


# ─────────────────────────────────────────────────────────────────────────────
# Assign parent to student
# ─────────────────────────────────────────────────────────────────────────────


@router.callback_query(AdminAssignParentSG.waiting_parent, F.data.startswith("asgn_parent:"))
async def assign_parent_chosen(callback: CallbackQuery, state: FSMContext) -> None:
    parent_id = int(callback.data.split(":")[1])
    await state.update_data(parent_id=parent_id)
    async with async_session_factory() as session:
        repo = UserRepository(session)
        students = await repo.list_by_role(UserRole.student)
    await state.set_state(AdminAssignParentSG.waiting_student)
    await callback.message.edit_text(
        "Qaysi o'quvchiga bog'lansin?",
        reply_markup=students_keyboard(students, "asgn_ps"),
    )
    await callback.answer()


@router.callback_query(AdminAssignParentSG.waiting_student, F.data.startswith("asgn_ps:"))
async def assign_parent_student(callback: CallbackQuery, state: FSMContext) -> None:
    student_id = int(callback.data.split(":")[1])
    data = await state.get_data()
    async with async_session_factory() as session:
        g_repo = GroupRepository(session)
        u_repo = UserRepository(session)
        await g_repo.link_parent_student(data["parent_id"], student_id)
        parent = await u_repo.get_by_id(data["parent_id"])
        student = await u_repo.get_by_id(student_id)
        await session.commit()
    await state.clear()
    await callback.message.edit_text(
        f"✅ <b>{parent.full_name}</b> ↔ <b>{student.full_name}</b> bog'landi!",
        parse_mode="HTML",
    )
    await callback.answer()


# ─────────────────────────────────────────────────────────────────────────────
# Payment creation
# ─────────────────────────────────────────────────────────────────────────────


@router.callback_query(AdminPaymentSG.waiting_student, F.data.startswith("pay_student:"))
async def pay_student(callback: CallbackQuery, state: FSMContext) -> None:
    student_id = int(callback.data.split(":")[1])
    await state.update_data(student_id=student_id)
    await state.set_state(AdminPaymentSG.waiting_amount)
    await callback.message.edit_text("To'lov summasini kiriting (UZS):")
    await callback.answer()


@router.message(AdminPaymentSG.waiting_amount, F.text)
async def pay_amount(message: Message, state: FSMContext) -> None:
    try:
        amount = float(message.text.replace(" ", "").replace(",", ""))
        assert amount > 0
    except (ValueError, AssertionError):
        await message.answer("❗ Noto'g'ri summa.")
        return
    await state.update_data(amount=amount)
    await state.set_state(AdminPaymentSG.waiting_due_date)
    await message.answer("To'lov muddatini kiriting (KK.OO.YYYY, masalan: 31.05.2025):")


@router.message(AdminPaymentSG.waiting_due_date, F.text)
async def pay_due_date(message: Message, state: FSMContext) -> None:
    from datetime import datetime as dt
    try:
        due = dt.strptime(message.text.strip(), "%d.%m.%Y").date()
    except ValueError:
        await message.answer("❗ Noto'g'ri format. KK.OO.YYYY ko'rinishida kiriting.")
        return
    await state.update_data(due_date=due.isoformat())
    await state.set_state(AdminPaymentSG.waiting_description)
    await message.answer("To'lov uchun izoh kiriting (yoki /skip):")


@router.message(AdminPaymentSG.waiting_description)
async def pay_description(message: Message, state: FSMContext) -> None:
    description = None if message.text == "/skip" else message.text.strip()
    data = await state.get_data()
    async with async_session_factory() as session:
        pay_repo = PaymentRepository(session)
        u_repo = UserRepository(session)
        payment = await pay_repo.create(
            student_id=data["student_id"],
            amount=data["amount"],
            due_date=date.fromisoformat(data["due_date"]),
            description=description,
        )
        student = await u_repo.get_by_id(data["student_id"])
        await session.commit()

    await state.clear()
    await message.answer(
        f"✅ To'lov yaratildi!\n\n"
        f"👤 {student.full_name}\n"
        f"💰 {data['amount']:,.0f} UZS\n"
        f"📅 Muddat: {data['due_date']}",
        reply_markup=admin_menu(),
        parse_mode="HTML",
    )

    # Notify parent(s)
    async with async_session_factory() as session:
        u_repo = UserRepository(session)
        parents = await u_repo.get_parents_of_student(data["student_id"])
    from utils.notifications import payment_reminder_msg
    for parent in parents:
        try:
            await message.bot.send_message(
                chat_id=parent.telegram_id,
                text=payment_reminder_msg(
                    data["amount"], "UZS", date.fromisoformat(data["due_date"]), 0
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# Excel report
# ─────────────────────────────────────────────────────────────────────────────


@router.callback_query(F.data.startswith("report:"))
async def cb_report(callback: CallbackQuery) -> None:
    _, year, month = callback.data.split(":")
    year, month = int(year), int(month)

    await callback.message.answer("⏳ Hisobot tayyorlanmoqda...")
    await callback.answer()

    async with async_session_factory() as session:
        svc = ReportService(session)
        xlsx_bytes = await svc.generate_monthly_report(year, month)

    month_label = date(year, month, 1).strftime("%B_%Y")
    doc = BufferedInputFile(xlsx_bytes, filename=f"hisobot_{month_label}.xlsx")
    await callback.message.answer_document(
        doc,
        caption=f"📊 <b>{month_label} davomatchilik hisoboti</b>",
        parse_mode="HTML",
    )

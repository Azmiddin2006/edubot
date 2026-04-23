"""
handlers/registration.py
Handles /start for new users and the full registration FSM.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Contact, Message

from bot.keyboards.main_menus import (
    admin_menu,
    location_request_keyboard,
    parent_menu,
    phone_request_keyboard,
    role_selection_keyboard,
    student_menu,
    teacher_menu,
)
from bot.states import RegistrationSG
from config import settings
from database.engine import async_session_factory
from database.models import User, UserRole, UserStatus
from database.repositories import UserRepository

router = Router(name="registration")

ROLE_MAP = {
    "👨‍🏫 O'qituvchi": UserRole.teacher,
    "🎓 O'quvchi": UserRole.student,
    "👨‍👩‍👧 Ota-ona": UserRole.parent,
}


# ─────────────────────────────────────────────────────────────────────────────
# /start entry point
# ─────────────────────────────────────────────────────────────────────────────


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, db_user: User | None) -> None:
    if db_user:
        if db_user.status == UserStatus.pending:
            await message.answer(
                "⏳ Sizning arizangiz ko'rib chiqilmoqda.\n"
                "Admin tasdiqlashini kuting."
            )
            return
        if db_user.status == UserStatus.rejected:
            await message.answer("❌ Sizning arizangiz rad etildi. Admin bilan bog'laning.")
            return
        if db_user.status == UserStatus.blocked:
            await message.answer("🚫 Siz bloklangansiz.")
            return
        # Active user — show their menu
        await send_role_menu(message, db_user)
        return

    # Bootstrap admin accounts
    if message.from_user.id in settings.admin_ids:
        async with async_session_factory() as session:
            repo = UserRepository(session)
            existing = await repo.get_by_telegram_id(message.from_user.id)
            if not existing:
                await repo.create(
                    id=message.from_user.id,
                    telegram_id=message.from_user.id,
                    username=message.from_user.username,
                    first_name=message.from_user.first_name or "Admin",
                    last_name=message.from_user.last_name,
                    role=UserRole.admin,
                    status=UserStatus.active,
                )
                await session.commit()
        await message.answer(
            "👑 <b>Admin paneliga xush kelibsiz!</b>",
            reply_markup=admin_menu(),
            parse_mode="HTML",
        )
        return

    # New user — start registration
    await state.set_state(RegistrationSG.waiting_first_name)
    await message.answer(
        "👋 <b>EduBot'ga xush kelibsiz!</b>\n\n"
        "Ro'yxatdan o'tish uchun bir necha savollarga javob bering.\n\n"
        "Ismingizni kiriting:",
        parse_mode="HTML",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Step 1 – First name
# ─────────────────────────────────────────────────────────────────────────────


@router.message(RegistrationSG.waiting_first_name, F.text)
async def reg_first_name(message: Message, state: FSMContext) -> None:
    name = message.text.strip()
    if len(name) < 2 or len(name) > 64:
        await message.answer("❗ Ism kamida 2 ta harfdan iborat bo'lishi kerak.")
        return
    await state.update_data(first_name=name)
    await state.set_state(RegistrationSG.waiting_last_name)
    await message.answer("Familiyangizni kiriting:")


# ─────────────────────────────────────────────────────────────────────────────
# Step 2 – Last name
# ─────────────────────────────────────────────────────────────────────────────


@router.message(RegistrationSG.waiting_last_name, F.text)
async def reg_last_name(message: Message, state: FSMContext) -> None:
    name = message.text.strip()
    if len(name) < 2 or len(name) > 64:
        await message.answer("❗ Familiya kamida 2 ta harfdan iborat bo'lishi kerak.")
        return
    await state.update_data(last_name=name)
    await state.set_state(RegistrationSG.waiting_role)
    await message.answer("Rolingizni tanlang:", reply_markup=role_selection_keyboard())


# ─────────────────────────────────────────────────────────────────────────────
# Step 3 – Role selection
# ─────────────────────────────────────────────────────────────────────────────


@router.message(RegistrationSG.waiting_role, F.text.in_(ROLE_MAP))
async def reg_role(message: Message, state: FSMContext) -> None:
    role = ROLE_MAP[message.text]
    await state.update_data(role=role.value)
    await state.set_state(RegistrationSG.waiting_phone)
    await message.answer(
        "📱 Telefon raqamingizni ulashing:\n\n"
        "<i>Pastdagi tugmani bosing — raqamni qo'lda kiritmang.</i>",
        reply_markup=phone_request_keyboard(),
        parse_mode="HTML",
    )


@router.message(RegistrationSG.waiting_role)
async def reg_role_invalid(message: Message) -> None:
    await message.answer("❗ Iltimos, tugmadan rolni tanlang.", reply_markup=role_selection_keyboard())


# ─────────────────────────────────────────────────────────────────────────────
# Step 4 – Phone (must be via contact share)
# ─────────────────────────────────────────────────────────────────────────────


@router.message(RegistrationSG.waiting_phone, F.contact)
async def reg_phone(message: Message, state: FSMContext) -> None:
    contact: Contact = message.contact
    # Security: ensure the contact belongs to the sender
    if contact.user_id != message.from_user.id:
        await message.answer("❗ Iltimos, o'z telefon raqamingizni ulashing.")
        return

    data = await state.get_data()
    phone = contact.phone_number
    if not phone.startswith("+"):
        phone = "+" + phone

    async with async_session_factory() as session:
        repo = UserRepository(session)
        await repo.create(
            id=message.from_user.id,
            telegram_id=message.from_user.id,
            username=message.from_user.username,
            first_name=data["first_name"],
            last_name=data["last_name"],
            phone=phone,
            role=UserRole(data["role"]),
            status=UserStatus.pending,
            language_code=message.from_user.language_code or "uz",
        )
        await session.commit()

    await state.clear()
    await message.answer(
        "✅ <b>Arizangiz qabul qilindi!</b>\n\n"
        "Admin ko'rib chiqib, tez orada javob beradi.\n"
        "Tasdiqlangandan so'ng siz xabardor qilinasiz. 🔔",
        parse_mode="HTML",
    )

    # Notify all admins
    from bot.utils import notify_admins
    await notify_admins(
        message.bot,
        f"🆕 <b>Yangi ariza</b>\n\n"
        f"👤 {data['first_name']} {data['last_name']}\n"
        f"📱 {phone}\n"
        f"🎭 Rol: {data['role']}\n"
        f"🆔 ID: <code>{message.from_user.id}</code>",
    )


@router.message(RegistrationSG.waiting_phone)
async def reg_phone_invalid(message: Message) -> None:
    await message.answer(
        "❗ Iltimos, telefon raqamingizni tugma orqali ulashing.",
        reply_markup=phone_request_keyboard(),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


async def send_role_menu(message: Message, user: User) -> None:
    menus = {
        UserRole.admin: (admin_menu(), "👑 Admin paneli"),
        UserRole.teacher: (teacher_menu(), "👨‍🏫 O'qituvchi paneli"),
        UserRole.student: (student_menu(), "🎓 O'quvchi paneli"),
        UserRole.parent: (parent_menu(), "👨‍👩‍👧 Ota-ona paneli"),
    }
    keyboard, greeting = menus[user.role]
    await message.answer(
        f"<b>{greeting}ga xush kelibsiz, {user.first_name}!</b>",
        reply_markup=keyboard,
        parse_mode="HTML",
    )

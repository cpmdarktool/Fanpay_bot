from datetime import datetime
from typing import Dict
import random
import string
import asyncio
import os

import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ================= КОНФИГУРАЦИЯ =================
BOT_TOKEN = os.getenv("BOT_TOKEN") 
ADMIN_ID = 8850701296 
SELF_URL = "https://fanpay-bot-73h9.onrender.com"

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не задан! Добавь его в Environment Variables на Render.")

SUPPORT_LINK = "https://t.me/funpayrepleyer"
NFT_GIFT_ACCOUNT = "funpayrepleyer" # Без @ для ссылки tg://

# Курсы для админского начисления
CURRENCY_RATES = {
    "rub": 1.0,
    "usdt": 90.0,
    "ton": 500.0,
    "stars": 1.3,
}

active_deals: Dict[str, Dict] = {}
user_balances: Dict[int, float] = {}

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

class Form(StatesGroup):
    main_menu = State()
    topup_amount = State()
    creating_deal_nft_link = State()
    creating_deal_description = State()
    creating_deal_price = State()
    entering_deal_code = State()
    
    # Админ-начисление
    admin_choose_currency = State()
    admin_enter_user_id = State()
    admin_enter_amount = State()
    admin_confirm = State()
    
    # Вывод средств
    withdraw_choose_currency = State()
    withdraw_enter_wallet = State()
    withdraw_enter_bank = State()
    withdraw_enter_phone = State()
    withdraw_enter_stars_code = State()
    withdraw_enter_amount = State()

# ================= КЛАВИАТУРЫ =================

def get_main_keyboard(user_id: int):
    balance = user_balances.get(user_id, 0.0)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔒 Создать сделку", callback_data="create_deal"))
    builder.row(InlineKeyboardButton(text=f"💰 Мой баланс: {balance:.2f} ₽", callback_data="my_balance"))
    builder.row(InlineKeyboardButton(text="🏧 Вывести средства", callback_data="withdraw_menu"))
    builder.row(
        InlineKeyboardButton(text="💼 Мои сделки", callback_data="my_deals"),
        InlineKeyboardButton(text="💎 Рефералы", callback_data="referrals")
    )
    builder.row(
        InlineKeyboardButton(text="ℹ️ Подробнее", callback_data="details"),
        InlineKeyboardButton(text="📩 Реквизиты", callback_data="requisites")
    )
    builder.row(
        InlineKeyboardButton(text="👋 Поддержка", url=SUPPORT_LINK),
        InlineKeyboardButton(text="🌍 Язык / Lang", callback_data="lang")
    )
    if user_id == ADMIN_ID:
        builder.row(InlineKeyboardButton(text="👑 Админ: Начислить", callback_data="admin_topup"))
    return builder.as_markup()

def get_balance_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="💳 Пополнить баланс", callback_data="topup_menu"))
    builder.row(InlineKeyboardButton(text="🏧 Вывести средства", callback_data="withdraw_menu"))
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    return builder.as_markup()

def get_topup_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="💎 CryptoBot (USDT/GRAM)", callback_data="topup_crypto"))
    builder.row(InlineKeyboardButton(text="⭐️ Звёзды (+15% комиссия)", callback_data="topup_stars"))
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="my_balance"))
    return builder.as_markup()

def get_withdraw_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="💎 USDT", callback_data="wd:usdt"),
        InlineKeyboardButton(text="💠 GRAM", callback_data="wd:gram")
    )
    builder.row(
        InlineKeyboardButton(text="⭐️ STARS", callback_data="wd:stars"),
        InlineKeyboardButton(text="₽ RUB", callback_data="wd:rub")
    )
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="my_balance"))
    return builder.as_markup()

def get_admin_currency_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="₽ RUB", callback_data="adm_cur:rub"),
        InlineKeyboardButton(text="💎 USDT", callback_data="adm_cur:usdt")
    )
    builder.row(
        InlineKeyboardButton(text="💠 TON", callback_data="adm_cur:ton"),
        InlineKeyboardButton(text="⭐️ STARS", callback_data="adm_cur:stars")
    )
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    return builder.as_markup()

def generate_deal_code() -> str:
    characters = string.ascii_letters + string.digits
    return ''.join(random.choice(characters) for _ in range(10)).upper()

# ================= ГЛАВНОЕ МЕНЮ =================

@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    await state.set_state(Form.main_menu)
    text = (
        "Добро пожаловать 👋\n\n"
        "💼 <b>FunPay</b> — Мы специализированный сервис по обеспечению безопасности вне биржевых сделок.\n\n"
        "✨ Автоматизированный алгоритм исполнения.\n"
        "⚡️ Скорость и автоматизация.\n"
        "💸 Удобный и быстрый вывод средств.\n\n"
        "┌ Комиссия сервиса: <b>3%</b>\n"
        "├ Режим работы: <b>24/7</b>\n"
        "└ Поддержка: @funpayrepleyer\n\n"
        "🔐 Выберите нужный раздел ниже:"
    )
    await message.answer(text, reply_markup=get_main_keyboard(message.from_user.id), parse_mode="HTML")

@dp.callback_query(F.data == "back_to_menu")
async def cmd_back(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(Form.main_menu)
    text = (
        "Добро пожаловать 👋\n\n"
        "💼 <b>FunPay</b> — Мы специализированный сервис по обеспечению безопасности вне биржевых сделок.\n\n"
        "🔐 Выберите нужный раздел ниже:"
    )
    await callback.message.edit_text(text, reply_markup=get_main_keyboard(callback.from_user.id), parse_mode="HTML")

# ================= БАЛАНС =================

@dp.callback_query(F.data == "my_balance")
async def show_balance(callback: types.CallbackQuery):
    balance = user_balances.get(callback.from_user.id, 0.0)
    text = (
        f"💰 <b>Ваш баланс:</b> {balance:.2f} ₽\n\n"
        "Вы можете пополнить баланс или вывести средства:"
    )
    await callback.message.edit_text(text, reply_markup=get_balance_keyboard(), parse_mode="HTML")

# ================= ПОПОЛНЕНИЕ =================

@dp.callback_query(F.data == "topup_menu")
async def show_topup_menu(callback: types.CallbackQuery):
    text = (
        "💳 <b>Пополнение баланса</b>\n\n"
        "Выберите удобный способ оплаты:\n\n"
        "💎 <b>CryptoBot</b> — USDT или GRAM (зачисление 1 к 1)\n"
        "⭐️ <b>Звёзды</b> — оплата звёздами Telegram (комиссия 15%)"
    )
    await callback.message.edit_text(text, reply_markup=get_topup_keyboard(), parse_mode="HTML")

@dp.callback_query(F.data == "topup_crypto")
async def topup_crypto(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(Form.topup_amount)
    await state.update_data(topup_method="crypto")
    await callback.message.edit_text(
        "💎 <b>CryptoBot</b>\n\nВведите сумму в рублях:\n<i>(В тестовом режиме баланс зачислится автоматически)</i>",
        parse_mode="HTML"
    )

@dp.callback_query(F.data == "topup_stars")
async def topup_stars(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(Form.topup_amount)
    await state.update_data(topup_method="stars")
    await callback.message.edit_text(
        "⭐️ <b>Звёзды</b>\n\nВведите сумму в рублях (к зачислению).\nКомиссия 15% (для зачисления 100₽ нужно оплатить 115⭐️):",
        parse_mode="HTML"
    )

@dp.message(Form.topup_amount)
async def process_topup_amount(message: types.Message, state: FSMContext):
    try:
        amount = float(message.text.replace(',', '.'))
        if amount < 10: raise ValueError
    except ValueError:
        await message.answer("❌ Введите корректную сумму (минимум 10):")
        return

    data = await state.get_data()
    method = data.get("topup_method")
    user_balances[message.from_user.id] = user_balances.get(message.from_user.id, 0.0) + amount
    
    if method == "stars":
        stars = int(amount * 1.15)
        msg = f"✅ Баланс пополнен на {amount:.2f} ₽ (Списано {stars} ⭐️)."
    else:
        msg = f"✅ Баланс пополнен на {amount:.2f} ₽ через CryptoBot!"

    await message.answer(msg, reply_markup=get_main_keyboard(message.from_user.id))
    await state.set_state(Form.main_menu)

# ================= ВЫВОД СРЕДСТВ =================

@dp.callback_query(F.data == "withdraw_menu")
async def show_withdraw_menu(callback: types.CallbackQuery, state: FSMContext):
    balance = user_balances.get(callback.from_user.id, 0.0)
    if balance <= 0:
        await callback.answer("❌ У вас нет средств для вывода!", show_alert=True)
        return
        
    await state.set_state(Form.withdraw_choose_currency)
    await callback.message.edit_text(
        f"🏧 <b>Вывод средств</b>\n\n"
        f"💰 Ваш баланс: {balance:.2f} ₽\n\n"
        f"Выберите валюту для вывода:",
        reply_markup=get_withdraw_keyboard(), parse_mode="HTML"
    )

@dp.callback_query(F.data.startswith("wd:"))
async def withdraw_choose_currency(callback: types.CallbackQuery, state: FSMContext):
    currency = callback.data.split(":")[1]
    await state.update_data(wd_currency=currency)
    
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="back_to_menu"))

    if currency in ["usdt", "gram"]:
        await state.set_state(Form.withdraw_enter_wallet)
        text = f"💎 <b>Вывод {currency.upper()}</b>\n\nОтправьте адрес кошелька (Tonkeeper, Trust Wallet и т.д.):"
    elif currency == "stars":
        await state.set_state(Form.withdraw_enter_stars_code)
        text = f"⭐️ <b>Вывод Звёзд</b>\n\nОтправьте код для получения звёзд (например, из Fragment):"
    elif currency == "rub":
        await state.set_state(Form.withdraw_enter_bank)
        text = f"₽ <b>Вывод рублей</b>\n\nВведите название вашего банка (например, Сбербанк, Тинькофф):"
        
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")

@dp.message(Form.withdraw_enter_wallet)
async def withdraw_wallet(message: types.Message, state: FSMContext):
    await state.update_data(wd_wallet=message.text.strip())
    await state.set_state(Form.withdraw_enter_amount)
    await message.answer("💵 Теперь введите сумму в рублях, которую хотите вывести:")

@dp.message(Form.withdraw_enter_stars_code)
async def withdraw_stars_code(message: types.Message, state: FSMContext):
    await state.update_data(wd_wallet=message.text.strip())
    await state.set_state(Form.withdraw_enter_amount)
    await message.answer("💵 Теперь введите сумму в рублях, которую хотите вывести:")

@dp.message(Form.withdraw_enter_bank)
async def withdraw_bank(message: types.Message, state: FSMContext):
    await state.update_data(wd_bank=message.text.strip())
    await state.set_state(Form.withdraw_enter_phone)
    await message.answer("📱 Теперь введите номер телефона или номер карты (для перевода):")

@dp.message(Form.withdraw_enter_phone)
async def withdraw_phone(message: types.Message, state: FSMContext):
    await state.update_data(wd_phone=message.text.strip())
    await state.set_state(Form.withdraw_enter_amount)
    await message.answer("💵 Введите сумму в рублях, которую хотите вывести:")

@dp.message(Form.withdraw_enter_amount)
async def withdraw_amount(message: types.Message, state: FSMContext):
    try:
        amount = float(message.text.replace(',', '.'))
        if amount <= 0: raise ValueError
    except ValueError:
        await message.answer("❌ Введите корректную сумму:")
        return
        
    data = await state.get_data()
    balance = user_balances.get(message.from_user.id, 0.0)
    
    if amount > balance:
        await message.answer(f"❌ Недостаточно средств!\nВаш баланс: {balance:.2f} ₽")
        return

    user_balances[message.from_user.id] -= amount
    
    currency = data.get("wd_currency").upper()
    wallet = data.get("wd_wallet", "-")
    bank = data.get("wd_bank", "-")
    phone = data.get("wd_phone", "-")
    
    admin_text = (
        f"🏧 <b>Новая заявка на вывод!</b>\n\n"
        f"👤 Пользователь: @{message.from_user.username} (ID: {message.from_user.id})\n"
        f"💵 Сумма: <b>{amount:.2f} ₽</b>\n"
        f"💎 Валюта: {currency}\n\n"
    )
    if currency in ["USDT", "GRAM"]:
        admin_text += f"🏦 Кошелек: <code>{wallet}</code>"
    elif currency == "STARS":
        admin_text += f"🎁 Код: <code>{wallet}</code>"
    elif currency == "RUB":
        admin_text += f"🏦 Банк: {bank}\n📱 Реквизит: <code>{phone}</code>"

    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Выплачено", callback_data=f"wd_approve:{message.from_user.id}:{amount}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"wd_reject:{message.from_user.id}:{amount}")
    )

    try:
        await bot.send_message(ADMIN_ID, admin_text, reply_markup=builder.as_markup(), parse_mode="HTML")
    except Exception as e:
        print(f"Ошибка отправки админу: {e}")

    await message.answer(
        "⏳ <b>Заявка на вывод создана!</b>\n\n"
        "Ждите подтверждения от администратора. Средства временно заморожены.",
        reply_markup=get_main_keyboard(message.from_user.id), parse_mode="HTML"
    )
    await state.set_state(Form.main_menu)

@dp.callback_query(F.data.startswith("wd_approve:"))
async def admin_approve_withdraw(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID: return
    _, user_id, amount = callback.data.split(":")
    user_id, amount = int(user_id), float(amount)
    
    await bot.send_message(user_id, f"✅ <b>Вывод одобрен!</b>\n\nСумма {amount:.2f} ₽ успешно выплачена.")
    await callback.message.edit_text(f"✅ Выплата {amount:.2f} ₽ пользователю {user_id} подтверждена.")

@dp.callback_query(F.data.startswith("wd_reject:"))
async def admin_reject_withdraw(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID: return
    _, user_id, amount = callback.data.split(":")
    user_id, amount = int(user_id), float(amount)
    
    user_balances[user_id] = user_balances.get(user_id, 0.0) + amount
    await bot.send_message(user_id, f"❌ <b>Вывод отклонен!</b>\n\nСумма {amount:.2f} ₽ возвращена на ваш баланс.")
    await callback.message.edit_text(f"❌ Заявка пользователя {user_id} на {amount:.2f} ₽ отклонена. Средства возвращены.")

# ================= АДМИН: НАЧИСЛЕНИЕ =================

@dp.callback_query(F.data == "admin_topup")
async def admin_topup_start(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID: return
    
    await state.set_state(Form.admin_choose_currency)
    await callback.message.edit_text(
        "👑 <b>Админ-панель: Начисление баланса</b>\n\nШаг 1 из 3. Выберите валюту:",
        reply_markup=get_admin_currency_keyboard(), parse_mode="HTML"
    )

@dp.callback_query(F.data.startswith("adm_cur:"))
async def admin_choose_currency(callback: types.CallbackQuery, state: FSMContext):
    currency = callback.data.split(":")[1]
    await state.update_data(adm_currency=currency)
    await state.set_state(Form.admin_enter_user_id)
    
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="👤 Начислить себе (тест)", callback_data="adm_self"))
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_topup"))
    
    await callback.message.edit_text(
        f"👑 <b>Валюта:</b> {currency.upper()}\n\nШаг 2 из 3. Введите <b>ID пользователя</b> или нажмите «Начислить себе»:",
        reply_markup=builder.as_markup(), parse_mode="HTML"
    )

@dp.callback_query(F.data == "adm_self")
async def admin_self_balance(callback: types.CallbackQuery, state: FSMContext):
    await state.update_data(adm_user_id=callback.from_user.id)
    await state.set_state(Form.admin_enter_amount)
    data = await state.get_data()
    await callback.message.edit_text(f"👑 <b>Начисление себе</b>\n\nШаг 3 из 3. Введите <b>сумму</b> (в {data.get('adm_currency').upper()}):")

@dp.message(Form.admin_enter_user_id)
async def admin_enter_user_id(message: types.Message, state: FSMContext):
    text = message.text.strip()
    if not text.isdigit():
        await message.answer("❌ Введите корректный ID пользователя:")
        return
    
    await state.update_data(adm_user_id=int(text))
    await state.set_state(Form.admin_enter_amount)
    data = await state.get_data()
    
    await message.answer(f"👑 <b>ID:</b> <code>{text}</code>\nВалюта: {data.get('adm_currency').upper()}\n\nШаг 3 из 3. Введите <b>сумму</b>:", parse_mode="HTML")

@dp.message(Form.admin_enter_amount)
async def admin_enter_amount(message: types.Message, state: FSMContext):
    try:
        amount = float(message.text.replace(',', '.'))
        if amount <= 0: raise ValueError
    except ValueError:
        await message.answer("❌ Введите корректную сумму:")
        return
    
    data = await state.get_data()
    currency = data.get("adm_currency")
    user_id = data.get("adm_user_id")
    rate = CURRENCY_RATES.get(currency, 1.0)
    rub_amount = amount * rate
    
    await state.update_data(adm_amount=amount, adm_rub_amount=rub_amount)
    await state.set_state(Form.admin_confirm)
    
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Подтвердить", callback_data="adm_confirm_yes"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="back_to_menu")
    )
    
    await message.answer(
        f"👑 <b>Проверьте данные:</b>\n\n"
        f"👤 ID: <code>{user_id}</code>\n"
        f"💵 Сумма: {amount:.2f} {currency.upper()}\n"
        f"💰 К зачислению: <b>{rub_amount:.2f} ₽</b>\n\nПодтвердить?",
        reply_markup=builder.as_markup(), parse_mode="HTML"
    )

@dp.callback_query(F.data == "adm_confirm_yes")
async def admin_confirm_topup(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID: return
    
    data = await state.get_data()
    user_id = data.get("adm_user_id")
    rub_amount = data.get("adm_rub_amount")
    
    user_balances[user_id] = user_balances.get(user_id, 0.0) + rub_amount
    
    try:
        await bot.send_message(user_id, f"💰 <b>Вам зачислен баланс!</b>\n\nСумма: <b>{rub_amount:.2f} ₽</b>\nТекущий баланс: {user_balances[user_id]:.2f} ₽", parse_mode="HTML")
    except Exception: pass
    
    await callback.message.edit_text(f"✅ <b>Начислено {rub_amount:.2f} ₽</b> пользователю {user_id}.\nЕго баланс: {user_balances[user_id]:.2f} ₽", parse_mode="HTML")
    await state.clear()

# ================= ДОП. РАЗДЕЛЫ =================

@dp.callback_query(F.data == "details")
async def cmd_details(callback: types.CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="💬 Написать в поддержку", url=SUPPORT_LINK))
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await callback.message.edit_text(
        "ℹ️ <b>Подробнее о сервисе</b>\n\nМы гарант. Наша задача — обезопасить вашу сделку.\n"
        "Покупатель переводит средства гаранту, продавец передает товар, и только после подтверждения средства уходят продавцу.\n\n"
        "По всем вопросам: @funpayrepleyer",
        reply_markup=builder.as_markup(), parse_mode="HTML"
    )

@dp.callback_query(F.data == "requisites")
async def cmd_requisites(callback: types.CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await callback.message.edit_text("📩 <b>По всем вопросам писать:</b>\n\n👤 @funpayrepleyer", reply_markup=builder.as_markup(), parse_mode="HTML")

@dp.callback_query(F.data.in_(["referrals", "lang", "my_deals"]))
async def cmd_stub(callback: types.CallbackQuery):
    await callback.answer("🛠 Раздел в разработке", show_alert=True)

# ================= СОЗДАНИЕ СДЕЛКИ =================

@dp.callback_query(F.data == "create_deal")
async def create_deal_start(callback: types.CallbackQuery, state: FSMContext):
    balance = user_balances.get(callback.from_user.id, 0.0)
    if balance <= 0:
        await callback.answer("❌ У вас недостаточно средств! Пополните баланс.", show_alert=True)
        return

    await state.set_state(Form.creating_deal_nft_link)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="back_to_menu"))
    await callback.message.edit_text(
        "🖼 <b>Шаг 1 из 3</b>\n\nОтправьте ссылку на NFT:\nНапример: <code>https://t.me/nft/PlushPepe-123</code>",
        reply_markup=builder.as_markup(), parse_mode="HTML"
    )

@dp.message(Form.creating_deal_nft_link)
async def process_nft_link(message: types.Message, state: FSMContext):
    if "t.me/" not in message.text and "fragment.com" not in message.text:
        await message.answer("❌ Пожалуйста, отправьте корректную ссылку на NFT:")
        return
    
    await state.update_data(nft_link=message.text)
    await state.set_state(Form.creating_deal_description)
    await message.answer("📝 <b>Шаг 2 из 3</b>\n\nВведите описание сделки:", parse_mode="HTML")

@dp.message(Form.creating_deal_description)
async def process_description(message: types.Message, state: FSMContext):
    await state.update_data(description=message.text)
    await state.set_state(Form.creating_deal_price)
    await message.answer("💰 <b>Шаг 3 из 3</b>\n\nВведите цену в рублях (без учета комиссии 3%):", parse_mode="HTML")

@dp.message(Form.creating_deal_price)
async def process_price(message: types.Message, state: FSMContext):
    try:
        price = float(message.text.replace(',', '.'))
        if price <= 0: raise ValueError
    except ValueError:
        await message.answer("❌ Введите корректную цену:")
        return

    balance = user_balances.get(message.from_user.id, 0.0)
    if balance < price:
        await message.answer(f"❌ Недостаточно средств!\nБаланс: {balance:.2f} ₽\nНужно: {price:.2f} ₽", reply_markup=get_main_keyboard(message.from_user.id))
        await state.clear()
        return

    data = await state.get_data()
    deal_code = generate_deal_code()
    
    active_deals[deal_code] = {
        "buyer_id": message.from_user.id,
        "seller_id": None,
        "nft_link": data["nft_link"],
        "description": data["description"],
        "price": price,
        "status": "waiting_seller",
        "created_at": datetime.now()
    }
    
    await message.answer(
        f"✅ <b>Сделка создана!</b>\n\n🔑 Код: <code>{deal_code}</code>\n💵 Цена: {price:.2f} ₽\n\n"
        f"Передайте код продавцу. Он должен ввести /enter_code",
        parse_mode="HTML", reply_markup=get_main_keyboard(message.from_user.id)
    )
    await state.set_state(Form.main_menu)

# ================= ПРИНЯТИЕ СДЕЛКИ =================

@dp.message(Command("enter_code"))
async def enter_code_start(message: types.Message, state: FSMContext):
    await message.answer("Введите код сделки:")
    await state.set_state(Form.entering_deal_code)

@dp.message(Form.entering_deal_code)
async def seller_enter_code(message: types.Message, state: FSMContext):
    deal_code = message.text.strip().upper()
    deal = active_deals.get(deal_code)
    
    if not deal or deal["status"] != "waiting_seller":
        await message.answer("❌ Сделка не найдена или уже принята.")
        await state.clear()
        return

    if deal["buyer_id"] == message.from_user.id:
        await message.answer("❌ Вы не можете быть продавцом в своей же сделке.")
        await state.clear()
        return

    deal["seller_id"] = message.from_user.id
    deal["status"] = "pending_seller_accept"

    text = (
        f"📦 <b>Новый заказ!</b>\n\n🔗 {deal['nft_link']}\n"
        f"📝 Описание: {deal['description']}\n💵 Цена: {deal['price']:.2f} ₽\n\nВы хотите принять заказ?"
    )
    
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Принять", callback_data=f"accept_deal:{deal_code}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data="back_to_menu")
    )
    
    await message.answer(text, reply_markup=builder.as_markup(), parse_mode="HTML", link_preview_options=LinkPreviewOptions(url=deal["nft_link"]))
    await state.clear()

@dp.callback_query(F.data.startswith("accept_deal:"))
async def seller_accept_deal(callback: types.CallbackQuery, state: FSMContext):
    deal_code = callback.data.split(":")[1]
    deal = active_deals.get(deal_code)
    
    if deal["status"] != "pending_seller_accept":
        await callback.answer("❌ Сделка уже обработана.")
        return

    deal["status"] = "waiting_payment"
    await callback.message.edit_text("✅ Вы приняли заказ. Ожидайте оплаты от покупателя...")
    
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="💳 Оплатить с баланса", callback_data=f"pay_deal:{deal_code}"))
    
    await bot.send_message(
        chat_id=deal["buyer_id"],
        text=f"🔔 <b>Продавец принял ваш заказ!</b>\n\n🔗 {deal['nft_link']}\n💵 К оплате: {deal['price']:.2f} ₽\n\nНажмите кнопку ниже, чтобы оплатить:",
        reply_markup=builder.as_markup(), parse_mode="HTML"
    )

@dp.callback_query(F.data.startswith("pay_deal:"))
async def buyer_pay_deal(callback: types.CallbackQuery, state: FSMContext):
    deal_code = callback.data.split(":")[1]
    deal = active_deals.get(deal_code)
    
    balance = user_balances.get(callback.from_user.id, 0.0)
    price = deal["price"]
    
    if balance < price:
        await callback.answer("❌ Недостаточно средств! Пополните баланс.", show_alert=True)
        return

    user_balances[callback.from_user.id] -= price
    deal["status"] = "paid"

    await callback.message.edit_text("✅ Вы оплатили заказ! Ожидайте передачи NFT.")

    text = (
        f"💰 <b>Покупатель оплатил заказ!</b>\n\n"
        f"🔗 Ссылка: {deal['nft_link']}\n"
        f"💵 Цена: {price:.2f} ₽\n\n"
        f"📌 <b>Инструкция:</b> Нажмите кнопку ниже, чтобы перейти к передаче подарка пользователю <b>@{NFT_GIFT_ACCOUNT}</b>. "
        f"После отправки вернитесь в бота и нажмите «Я передал NFT»."
    )
    
    builder = InlineKeyboardBuilder()
    # Глубокая ссылка для передачи подарка конкретному пользователю
    builder.row(InlineKeyboardButton(text="🎁 Передать NFT", url=f"tg://send_gift?to={NFT_GIFT_ACCOUNT}"))
    builder.row(InlineKeyboardButton(text="✅ Я передал NFT", callback_data=f"confirm_nft_sent:{deal_code}"))
    
    await bot.send_message(
        deal["seller_id"], 
        text, 
        reply_markup=builder.as_markup(), 
        parse_mode="HTML",
        link_preview_options=LinkPreviewOptions(url=deal["nft_link"])
    )

@dp.callback_query(F.data.startswith("confirm_nft_sent:"))
async def seller_confirm_nft(callback: types.CallbackQuery, state: FSMContext):
    deal_code = callback.data.split(":")[1]
    deal = active_deals.get(deal_code)

    await callback.message.edit_text("✅ Вы подтвердили отправку NFT. Ожидайте проверки гарантом.")
    
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"admin_complete:{deal_code}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"admin_reject_deal:{deal_code}")
    )
    
    await bot.send_message(
        ADMIN_ID,
        f"⚖️ <b>Требуется проверка сделки</b> #{deal_code}\n\n"
        f"🔗 NFT: {deal['nft_link']}\n💵 Сумма: {deal['price']:.2f} ₽\n"
        f"👤 Продавец: {deal['seller_id']}\n👥 Покупатель: {deal['buyer_id']}",
        reply_markup=builder.as_markup(), parse_mode="HTML"
    )

@dp.callback_query(F.data.startswith("admin_complete:"))
async def admin_complete_deal(callback: types.CallbackQuery):
    deal_code = callback.data.split(":")[1]
    deal = active_deals.get(deal_code)
    if not deal: return

    payout = deal["price"] * 0.97
    user_balances[deal["seller_id"]] = user_balances.get(deal["seller_id"], 0.0) + payout
    
    await bot.send_message(deal["buyer_id"], "✅ Сделка завершена! NFT передан.", reply_markup=get_main_keyboard(deal["buyer_id"]))
    await bot.send_message(deal["seller_id"], f"✅ Сделка завершена! На ваш баланс зачислено {payout:.2f} ₽", reply_markup=get_main_keyboard(deal["seller_id"]))
    
    await callback.message.edit_text(f"✅ Сделка #{deal_code} успешно завершена.")
    del active_deals[deal_code]

# ================= ВЕБ-СЕРВЕР =================

async def health_check(request):
    return web.Response(text="Bot is running")

async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health_check)
    app.router.add_get("/health", health_check)
    port = int(os.environ.get("PORT", 10000))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

async def self_ping():
    ping_url = f"{SELF_URL.rstrip('/')}/health"
    await asyncio.sleep(30)
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                async with session.get(ping_url, timeout=10) as resp: pass
            except Exception: pass
            await asyncio.sleep(600)

async def main():
    await start_web_server()
    asyncio.create_task(self_ping())
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())

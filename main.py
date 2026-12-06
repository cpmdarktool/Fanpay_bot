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
NFT_GIFT_ACCOUNT = "@funpayrepleyer"

# Курсы для админского начисления (можно менять)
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

# ================= КЛАВИАТУРЫ =================

def get_main_keyboard(user_id: int):
    balance = user_balances.get(user_id, 0.0)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔒 Создать сделку", callback_data="create_deal"))
    builder.row(InlineKeyboardButton(text=f"💰 Мой баланс: {balance:.2f} ₽", callback_data="my_balance"))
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
    # Кнопка админа
    if user_id == ADMIN_ID:
        builder.row(InlineKeyboardButton(text="👑 Админ: Начислить", callback_data="admin_topup"))
    return builder.as_markup()

def get_balance_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="💳 Пополнить баланс", callback_data="topup_menu"))
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    return builder.as_markup()

def get_topup_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="💎 CryptoBot (USDT/GRAM)", callback_data="topup_crypto"))
    builder.row(InlineKeyboardButton(text="⭐️ Звёзды (+15% комиссия)", callback_data="topup_stars"))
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

def get_deal_keyboard(deal_code: str):
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="❌ Выйти из сделки", callback_data=f"exit_deal:{deal_code}"))
    builder.adjust(1)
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
        "💼 <b>FunPay</b> - Мы специализированный сервис по обеспечению безопасности вне биржевых сделок.\n\n"
        "✨ Автоматизированый алгоритм исполнения.\n"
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
        "💼 <b>FunPay</b> - Мы специализированный сервис по обеспечению безопасности вне биржевых сделок.\n\n"
        "🔐 Выберите нужный раздел ниже:"
    )
    await callback.message.edit_text(text, reply_markup=get_main_keyboard(callback.from_user.id), parse_mode="HTML")

# ================= БАЛАНС =================

@dp.callback_query(F.data == "my_balance")
async def show_balance(callback: types.CallbackQuery):
    balance = user_balances.get(callback.from_user.id, 0.0)
    text = (
        f"💰 <b>Ваш баланс:</b> {balance:.2f} ₽\n\n"
        "Вы можете пополнить баланс удобным способом:"
    )
    await callback.message.edit_text(text, reply_markup=get_balance_keyboard(), parse_mode="HTML")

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
        "💎 <b>CryptoBot</b>\n\n"
        "Введите сумму в рублях, на которую хотите пополнить баланс:\n"
        "<i>(В тестовом режиме баланс зачислится автоматически)</i>",
        parse_mode="HTML"
    )

@dp.callback_query(F.data == "topup_stars")
async def topup_stars(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(Form.topup_amount)
    await state.update_data(topup_method="stars")
    await callback.message.edit_text(
        "⭐️ <b>Звёзды</b>\n\n"
        "Введите сумму в рублях (к зачислению).\n"
        "Комиссия 15% (для зачисления 100₽ нужно оплатить 115⭐️):",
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

# ================= АДМИН: НАЧИСЛЕНИЕ БАЛАНСА =================

@dp.callback_query(F.data == "admin_topup")
async def admin_topup_start(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ Доступ только для администратора", show_alert=True)
        return
    
    await state.set_state(Form.admin_choose_currency)
    await callback.message.edit_text(
        "👑 <b>Админ-панель: Начисление баланса</b>\n\n"
        "Шаг 1 из 3. Выберите валюту для начисления:",
        reply_markup=get_admin_currency_keyboard(),
        parse_mode="HTML"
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
        f"👑 <b>Выбрана валюта:</b> {currency.upper()}\n\n"
        f"Шаг 2 из 3. Введите <b>ID пользователя</b>, которому хотите начислить, "
        f"или нажмите «Начислить себе» для теста:",
        reply_markup=builder.as_markup(),
        parse_mode="HTML"
    )

@dp.callback_query(F.data == "adm_self")
async def admin_self_balance(callback: types.CallbackQuery, state: FSMContext):
    await state.update_data(adm_user_id=callback.from_user.id)
    await state.set_state(Form.admin_enter_amount)
    
    data = await state.get_data()
    currency = data.get("adm_currency")
    
    await callback.message.edit_text(
        f"👑 <b>Начисление себе</b>\n\n"
        f"Валюта: {currency.upper()}\n"
        f"Шаг 3 из 3. Введите <b>сумму</b> (в {currency.upper()}):",
        parse_mode="HTML"
    )

@dp.message(Form.admin_enter_user_id)
async def admin_enter_user_id(message: types.Message, state: FSMContext):
    text = message.text.strip()
    if not text.isdigit():
        await message.answer("❌ Введите корректный числовой ID пользователя:")
        return
    
    await state.update_data(adm_user_id=int(text))
    await state.set_state(Form.admin_enter_amount)
    
    data = await state.get_data()
    currency = data.get("adm_currency")
    
    await message.answer(
        f"👑 <b>ID получателя:</b> <code>{text}</code>\n"
        f"Валюта: {currency.upper()}\n\n"
        f"Шаг 3 из 3. Введите <b>сумму</b> (в {currency.upper()}):",
        parse_mode="HTML"
    )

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
        f"👤 ID получателя: <code>{user_id}</code>\n"
        f"💵 Сумма: {amount:.2f} {currency.upper()}\n"
        f"💰 К зачислению: <b>{rub_amount:.2f} ₽</b>\n"
        f"📊 Курс: 1 {currency.upper()} = {rate} ₽\n\n"
        f"Подтвердить начисление?",
        reply_markup=builder.as_markup(),
        parse_mode="HTML"
    )

@dp.callback_query(F.data == "adm_confirm_yes")
async def admin_confirm_topup(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("❌ Доступ запрещён", show_alert=True)
        return
    
    data = await state.get_data()
    user_id = data.get("adm_user_id")
    rub_amount = data.get("adm_rub_amount")
    amount = data.get("adm_amount")
    currency = data.get("adm_currency")
    
    # Зачисляем баланс
    user_balances[user_id] = user_balances.get(user_id, 0.0) + rub_amount
    
    # Уведомляем получателя
    try:
        await bot.send_message(
            user_id,
            f"💰 <b>Вам зачислен баланс!</b>\n\n"
            f"Сумма: <b>{rub_amount:.2f} ₽</b>\n"
            f"(эквивалент {amount:.2f} {currency.upper()})\n\n"
            f"Текущий баланс: {user_balances[user_id]:.2f} ₽",
            parse_mode="HTML"
        )
    except Exception as e:
        print(f"Не удалось уведомить {user_id}: {e}")
    
    await callback.message.edit_text(
        f"✅ <b>Начисление выполнено!</b>\n\n"
        f"👤 Пользователь: <code>{user_id}</code>\n"
        f"💰 Зачислено: <b>{rub_amount:.2f} ₽</b>\n"
        f"📊 Новый баланс: {user_balances[user_id]:.2f} ₽",
        parse_mode="HTML"
    )
    await state.clear()
    await state.set_state(Form.main_menu)

# ================= ДОП. РАЗДЕЛЫ =================

@dp.callback_query(F.data == "details")
async def cmd_details(callback: types.CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="💬 Написать в поддержку", url=SUPPORT_LINK))
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await callback.message.edit_text(
        "ℹ️ <b>Подробнее о сервисе</b>\n\n"
        "Мы гарант. Наша задача — обезопасить вашу сделку.\n"
        "Покупатель переводит средства гаранту, продавец передает товар, и только после подтверждения средства уходят продавцу.\n\n"
        "По всем вопросам: @funpayrepleyer",
        reply_markup=builder.as_markup(), parse_mode="HTML"
    )

@dp.callback_query(F.data == "requisites")
async def cmd_requisites(callback: types.CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await callback.message.edit_text(
        "📩 <b>По всем вопросам писать:</b>\n\n"
        f"👤 @funpayrepleyer",
        reply_markup=builder.as_markup(), parse_mode="HTML"
    )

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
        "🖼 <b>Шаг 1 из 3</b>\n\n"
        "Отправьте ссылку на NFT, которую вы покупаете.\n"
        "Например: <code>https://t.me/nft/PlushPepe-123</code>",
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
        await message.answer(f"❌ Недостаточно средств!\nВаш баланс: {balance:.2f} ₽\nНужно: {price:.2f} ₽", reply_markup=get_main_keyboard(message.from_user.id))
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
        f"✅ <b>Сделка создана!</b>\n\n"
        f"🔑 Код: <code>{deal_code}</code>\n"
        f"💵 Цена: {price:.2f} ₽\n\n"
        f"Передайте этот код продавцу. Он должен ввести команду /enter_code",
        parse_mode="HTML", reply_markup=get_main_keyboard(message.from_user.id)
    )
    await state.set_state(Form.main_menu)

# ================= ПРИНЯТИЕ СДЕЛКИ ПРОДАВЦОМ =================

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
        f"📦 <b>Новый заказ!</b>\n\n"
        f"🔗 Ссылка: {deal['nft_link']}\n"
        f"📝 Описание: {deal['description']}\n"
        f"💵 Цена: {deal['price']:.2f} ₽\n\n"
        f"Вы хотите принять заказ?"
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
        text=f"🔔 <b>Продавец принял ваш заказ!</b>\n\n"
             f"🔗 {deal['nft_link']}\n"
             f"💵 К оплате: {deal['price']:.2f} ₽\n\n"
             f"Нажмите кнопку ниже, чтобы оплатить:",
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
        f"🔗 {deal['nft_link']}\n"
        f"💵 Цена: {price:.2f} ₽\n\n"
        f"📌 <b>Инструкция:</b> Подарите NFT аккаунту <b>{NFT_GIFT_ACCOUNT}</b> и нажмите кнопку ниже."
    )
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🎁 Я передал NFT", callback_data=f"confirm_nft_sent:{deal_code}"))
    
    await bot.send_message(deal["seller_id"], text, reply_markup=builder.as_markup(), parse_mode="HTML")

@dp.callback_query(F.data.startswith("confirm_nft_sent:"))
async def seller_confirm_nft(callback: types.CallbackQuery, state: FSMContext):
    deal_code = callback.data.split(":")[1]
    deal = active_deals.get(deal_code)

    await callback.message.edit_text("✅ Вы подтвердили отправку NFT. Ожидайте проверки гарантом.")
    
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"admin_complete:{deal_code}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data="back_to_menu")
    )
    
    await bot.send_message(
        ADMIN_ID,
        f"⚖️ <b>Требуется проверка сделки</b> #{deal_code}\n\n"
        f"🔗 NFT: {deal['nft_link']}\n"
        f"💵 Сумма: {deal['price']:.2f} ₽\n"
        f"👤 Продавец: {deal['seller_id']}\n"
        f"👥 Покупатель: {deal['buyer_id']}",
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
    
    await callback.message.edit_text(f"✅ Сделка #{deal_code} успешно завершена. Средства зачислены продавцу.")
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

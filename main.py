from datetime import datetime, timedelta
from typing import Dict, Optional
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
from aiogram.fsm.storage.base import StorageKey
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ================= КОНФИГУРАЦИЯ =================
BOT_TOKEN = os.getenv("BOT_TOKEN") 
ADMIN_ID = 8850701296 
SELF_URL = "https://fanpay-bot-73h9.onrender.com"
CRYPTOBOT_TOKEN = os.getenv("CRYPTOBOT_TOKEN", "") # Токен от @CryptoBot, если будешь подключать

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не задан!")

SUPPORT_LINK = "https://t.me/FunPay_Manager"
NFT_GIFT_ACCOUNT = "@funpayrepleyer" # Аккаунт, куда дарить NFT

active_deals: Dict[str, Dict] = {}
user_balances: Dict[int, float] = {} # {user_id: balance_rub}

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

class Form(StatesGroup):
    main_menu = State()
    topup_amount = State()
    
    # Создание сделки
    creating_deal_nft_link = State()
    creating_deal_description = State()
    creating_deal_price = State()
    
    # Сделки
    deal_in_progress = State()

# ================= КЛАВИАТУРЫ =================

def get_main_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="💳 Пополнить баланс", callback_data="topup_menu"))
    builder.row(
        InlineKeyboardButton(text="💼 Мои сделки", callback_data="my_deals"),
        InlineKeyboardButton(text="💎 Рефералы", callback_data="referrals")
    )
    builder.row(
        InlineKeyboardButton(text="ℹ️ Подробнее", callback_data="details"),
        InlineKeyboardButton(text="📩 Реквизиты", callback_data="requisites")
    )
    builder.row(
        InlineKeyboardButton(text="🌍 Язык / Lang", callback_data="lang"),
        InlineKeyboardButton(text="👋 Поддержка", url=SUPPORT_LINK)
    )
    return builder.as_markup()

def get_topup_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="💎 CryptoBot (USDT/GRAM)", callback_data="topup_crypto"))
    builder.row(InlineKeyboardButton(text="⭐️ Звёзды (+15% комиссия)", callback_data="topup_stars"))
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
    
    balance = user_balances.get(message.from_user.id, 0.0)
    
    text = (
        "Добро пожаловать 👋\n\n"
        "💼 FunPay - Мы специализированный сервис по обеспечению безопасности вне биржевых сделок.\n\n"
        "✨ Автоматизированый алгоритм исполнения.\n"
        "⚡️ Скорость и автоматизация.\n"
        "💸 Удобный и быстрый вывод средств.\n\n"
        f"💰 <b>Ваш баланс:</b> {balance:.2f} ₽\n\n"
        "┌ Комиссия сервиса: 3%\n"
        "├ Режим работы: 24/7\n"
        f"└ Техническая поддержка: {SUPPORT_LINK.replace('https://t.me/', '@')}\n\n"
        "🔐 Выберите нужный раздел ниже:"
    )
    
    await message.answer(text, reply_markup=get_main_keyboard(), parse_mode="HTML")

@dp.callback_query(F.data == "back_to_menu")
async def cmd_back(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(Form.main_menu)
    balance = user_balances.get(callback.from_user.id, 0.0)
    text = (
        "Добро пожаловать 👋\n\n"
        "💼 FunPay - Мы специализированный сервис по обеспечению безопасности вне биржевых сделок.\n\n"
        f"💰 <b>Ваш баланс:</b> {balance:.2f} ₽\n\n"
        "🔐 Выберите нужный раздел ниже:"
    )
    await callback.message.edit_text(text, reply_markup=get_main_keyboard(), parse_mode="HTML")

# ================= ПОПОЛНЕНИЕ БАЛАНСА =================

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
    # ЗДЕСЬ В БУДУЩЕМ БУДЕТ ИНТЕГРАЦИЯ С CRYPTOBOT API
    text = (
        "💎 <b>Пополнение через CryptoBot</b>\n\n"
        "Введите сумму в рублях (или эквивалент в USDT), на которую хотите пополнить баланс.\n"
        "Например: <code>500</code>\n\n"
        "<i>(В тестовом режиме баланс зачислится автоматически)</i>"
    )
    await state.set_state(Form.topup_amount)
    await state.update_data(topup_method="crypto")
    await callback.message.edit_text(text, parse_mode="HTML")

@dp.callback_query(F.data == "topup_stars")
async def topup_stars(callback: types.CallbackQuery, state: FSMContext):
    text = (
        "⭐️ <b>Пополнение звёздами</b>\n\n"
        "Введите сумму в рублях, на которую хотите пополнить баланс.\n"
        "Учтите комиссию 15% (например, для зачисления 100₽ нужно оплатить 115⭐️).\n\n"
        "Введите желаемую сумму к зачислению (в рублях):"
    )
    await state.set_state(Form.topup_amount)
    await state.update_data(topup_method="stars")
    await callback.message.edit_text(text, parse_mode="HTML")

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

    if method == "crypto":
        # Эмуляция оплаты CryptoBot
        user_balances[message.from_user.id] = user_balances.get(message.from_user.id, 0.0) + amount
        await message.answer(
            f"✅ Баланс успешно пополнен на {amount:.2f} ₽ через CryptoBot!\n"
            f"Текущий баланс: {user_balances[message.from_user.id]:.2f} ₽",
            reply_markup=get_main_keyboard()
        )
        await state.set_state(Form.main_menu)

    elif method == "stars":
        stars_to_pay = int(amount * 1.15) # 15% комиссия
        # В реальности здесь нужно вызывать bot.send_invoice
        # Для теста просто зачисляем
        user_balances[message.from_user.id] = user_balances.get(message.from_user.id, 0.0) + amount
        await message.answer(
            f"⭐️ Вы должны оплатить <b>{stars_to_pay} звёзд</b> для зачисления {amount:.2f} ₽\n"
            f"(В тестовом режиме звезды не списываются, баланс уже пополнен!)\n"
            f"Текущий баланс: {user_balances[message.from_user.id]:.2f} ₽",
            reply_markup=get_main_keyboard(), parse_mode="HTML"
        )
        await state.set_state(Form.main_menu)

# ================= СОЗДАНИЕ СДЕЛКИ =================

@dp.callback_query(F.data == "my_deals") # Перенаправляем "Создать сделку" сюда
@dp.callback_query(F.data == "create_deal")
async def create_deal_start(callback: types.CallbackQuery, state: FSMContext):
    balance = user_balances.get(callback.from_user.id, 0.0)
    if balance <= 0:
        await callback.answer("❌ У вас недостаточно средств на балансе! Пополните его.", show_alert=True)
        return

    await state.set_state(Form.creating_deal_nft_link)
    await callback.message.edit_text(
        "🖼 <b>Шаг 1 из 3</b>\n\n"
        "Отправьте ссылку на NFT, которую вы покупаете.\n"
        "Например: <code>https://t.me/nft/PlushPepe-123</code>",
        parse_mode="HTML"
    )

@dp.message(Form.creating_deal_nft_link)
async def process_nft_link(message: types.Message, state: FSMContext):
    if "t.me/" not in message.text and "fragment.com" not in message.text:
        await message.answer("❌ Пожалуйста, отправьте корректную ссылку на NFT (Telegram или Fragment):")
        return
    
    await state.update_data(nft_link=message.text)
    await state.set_state(Form.creating_deal_description)
    await message.answer("📝 <b>Шаг 2 из 3</b>\n\nВведите описание сделки (что именно покупаете, условия):", parse_mode="HTML")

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
        await message.answer(f"❌ Недостаточно средств!\nВаш баланс: {balance:.2f} ₽\nНужно: {price:.2f} ₽", reply_markup=get_main_keyboard())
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
        f"Передайте этот код продавцу.",
        parse_mode="HTML", reply_markup=get_main_keyboard()
    )
    await state.set_state(Form.main_menu)

# ================= ПРИНЯТИЕ СДЕЛКИ ПРОДАВЦОМ =================

@dp.message(Command("enter_code"))
async def enter_code_start(message: types.Message, state: FSMContext):
    await message.answer("Введите код сделки:")
    await state.set_state(Form.deal_in_progress) # Используем как ожидание кода

@dp.message(Form.deal_in_progress)
async def seller_enter_code(message: types.Message, state: FSMContext):
    deal_code = message.text.strip().upper()
    deal = active_deals.get(deal_code)
    
    if not deal or deal["status"] != "waiting_seller":
        await message.answer("❌ Сделка не найдена или уже принята.")
        return

    if deal["buyer_id"] == message.from_user.id:
        await message.answer("❌ Вы не можете быть продавцом в своей же сделке.")
        return

    deal["seller_id"] = message.from_user.id
    deal["status"] = "pending_seller_accept"

    # Отправляем продавцу карточку с NFT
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
    
    # Отправляем с превью ссылки (чтобы подтянулась картинка NFT)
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
    
    # Уведомляем покупателя и просим оплатить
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

    # Списываем средства (они замораживаются на балансе бота)
    user_balances[callback.from_user.id] -= price
    deal["status"] = "paid"

    await callback.message.edit_text("✅ Вы оплатили заказ! Ожидайте передачи NFT.")

    # Уведомляем продавца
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
    
    # Уведомляем Админа (Гаранта) для проверки
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Подтвердить получение", callback_data=f"admin_complete:{deal_code}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"admin_reject:{deal_code}")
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

# ================= ЗАВЕРШЕНИЕ АДМИНОМ =================

@dp.callback_query(F.data.startswith("admin_complete:"))
async def admin_complete_deal(callback: types.CallbackQuery):
    deal_code = callback.data.split(":")[1]
    deal = active_deals.get(deal_code)
    if not deal: return

    # Выплата продавцу (минус 3%)
    payout = deal["price"] * 0.97
    user_balances[deal["seller_id"]] = user_balances.get(deal["seller_id"], 0.0) + payout
    
    await bot.send_message(deal["buyer_id"], "✅ Сделка завершена! NFT передан, спасибо за использование сервиса.", reply_markup=get_main_keyboard())
    await bot.send_message(deal["seller_id"], f"✅ Сделка завершена! На ваш баланс зачислено {payout:.2f} ₽", reply_markup=get_main_keyboard())
    
    await callback.message.edit_text(f"✅ Сделка #{deal_code} успешно завершена. Средства зачислены продавцу.")
    del active_deals[deal_code]

# ================= ВЕБ-СЕРВЕР И ЗАПУСК =================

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

from datetime import datetime
import random
import string
import asyncio
import os
import sqlite3
import logging

import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, FSInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.exceptions import TelegramBadRequest

# Настройка логирования
logging.basicConfig(level=logging.INFO)

# ================= КОНФИГУРАЦИЯ =================
BOT_TOKEN = os.getenv("BOT_TOKEN") 
ADMIN_ID = 8850701296
SELF_URL = "https://fanpay-bot-h13n.onrender.com"
DB_FILE = "bot_data.db"

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не задан!")

SUPPORT_LINK = "https://t.me/funpayrepleyer"
NFT_GIFT_ACCOUNT = "funpayrepleyer"

# ================= БАЗА ДАННЫХ =================
def init_db():
    conn = sqlite3.connect(DB_FILE, timeout=20)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY, username TEXT, balance REAL DEFAULT 0.0,
            role TEXT DEFAULT 'user', is_blocked INTEGER DEFAULT 0, reg_date TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS deals (
            deal_code TEXT PRIMARY KEY, buyer_id INTEGER, seller_id INTEGER,
            nft_link TEXT, description TEXT, price REAL, status TEXT, created_at TEXT
        )
    """)
    cursor.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    cursor.execute("CREATE TABLE IF NOT EXISTS mandatory_channels (channel_id TEXT PRIMARY KEY, channel_link TEXT, title TEXT)")
    conn.commit()
    conn.close()

init_db()

def db_exec(query, params=(), fetchone=False, fetchall=False):
    conn = sqlite3.connect(DB_FILE, timeout=20)
    cursor = conn.cursor()
    try:
        cursor.execute(query, params)
        result = None
        if fetchone: result = cursor.fetchone()
        elif fetchall: result = cursor.fetchall()
        conn.commit()
        return result
    except Exception as e:
        logging.error(f"DB Error: {e}")
        return None
    finally:
        conn.close()

def get_user(user_id):
    row = db_exec("SELECT user_id, username, balance, role, is_blocked FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    if row: return {"user_id": row[0], "username": row[1], "balance": row[2], "role": row[3], "is_blocked": row[4]}
    return {"user_id": user_id, "username": "", "balance": 0.0, "role": "user", "is_blocked": 0}

def create_user(user_id, username):
    db_exec("INSERT OR IGNORE INTO users (user_id, username, reg_date) VALUES (?, ?, ?)", (user_id, username, datetime.now().isoformat()))
    if user_id == ADMIN_ID:
        db_exec("UPDATE users SET role = 'admin' WHERE user_id = ?", (user_id,))

def update_user_role(user_id, role): db_exec("UPDATE users SET role = ? WHERE user_id = ?", (role, user_id))
def update_user_block(user_id, blocked): db_exec("UPDATE users SET is_blocked = ? WHERE user_id = ?", (blocked, user_id))
def update_balance(user_id, amount):
    db_exec("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (user_id,))
    db_exec("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
def get_all_users(): return db_exec("SELECT user_id, username, balance, role, is_blocked FROM users", fetchall=True) or []
def get_setting(key):
    row = db_exec("SELECT value FROM settings WHERE key = ?", (key,), fetchone=True)
    return row[0] if row else None
def set_setting(key, value): db_exec("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
def get_channels(): return db_exec("SELECT channel_id, channel_link, title FROM mandatory_channels", fetchall=True) or []
def add_channel(channel_id, link, title): db_exec("INSERT OR REPLACE INTO mandatory_channels (channel_id, channel_link, title) VALUES (?, ?, ?)", (channel_id, link, title))
def remove_channel(channel_id): db_exec("DELETE FROM mandatory_channels WHERE channel_id = ?", (channel_id,))
def save_deal(deal_code, deal):
    db_exec("INSERT OR REPLACE INTO deals (deal_code, buyer_id, seller_id, nft_link, description, price, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (deal_code, deal["buyer_id"], deal.get("seller_id"), deal["nft_link"], deal["description"], deal["price"], deal["status"], deal["created_at"]))
def get_deal(deal_code):
    row = db_exec("SELECT * FROM deals WHERE deal_code = ?", (deal_code,), fetchone=True)
    if row: return {"buyer_id": row[1], "seller_id": row[2], "nft_link": row[3], "description": row[4], "price": row[5], "status": row[6], "created_at": row[7]}
    return None
def delete_deal(deal_code): db_exec("DELETE FROM deals WHERE deal_code = ?", (deal_code,))

# ================= БОТ =================
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

class Form(StatesGroup):
    main_menu = State(); check_subscriptions = State(); creating_deal_nft_link = State()
    creating_deal_description = State(); creating_deal_price = State(); entering_deal_code = State()
    topup_amount = State(); withdraw_choose_currency = State(); withdraw_enter_wallet = State()
    withdraw_enter_bank = State(); withdraw_enter_phone = State(); withdraw_enter_stars_code = State()
    withdraw_enter_amount = State(); admin_enter_amount = State(); admin_add_channel = State()
    admin_broadcast = State(); admin_waiting_banner = State(); admin_waiting_db = State()

# ================= КЛАВИАТУРЫ =================

def get_main_keyboard(user_id: int):
    user = get_user(user_id)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔒 Создать сделку", callback_data="create_deal"))
    builder.row(InlineKeyboardButton(text=f"💰 Мой баланс: {user['balance']:.2f} ₽", callback_data="my_balance"))
    builder.row(InlineKeyboardButton(text="🏧 Вывести средства", callback_data="withdraw_menu"))
    builder.row(InlineKeyboardButton(text="💼 Мои сделки", callback_data="my_deals"), InlineKeyboardButton(text="💎 Рефералы", callback_data="referrals"))
    builder.row(InlineKeyboardButton(text="ℹ️ Подробнее", callback_data="details"), InlineKeyboardButton(text="📩 Реквизиты", callback_data="requisites"))
    builder.row(InlineKeyboardButton(text="👋 Поддержка", url=SUPPORT_LINK), InlineKeyboardButton(text="🌍 Язык", callback_data="lang"))
    if user["role"] == "admin" or user_id == ADMIN_ID:
        builder.row(InlineKeyboardButton(text="👑 Админ-панель", callback_data="admin_panel"))
    elif user["role"] == "moder":
        builder.row(InlineKeyboardButton(text="🛡 Модер: Начислить", callback_data="moder_topup"))
    return builder.as_markup()

def get_admin_panel_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="👥 Пользователи", callback_data="admin_users_list:0"))
    builder.row(InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast"))
    builder.row(InlineKeyboardButton(text="📺 Подписки", callback_data="admin_subs"))
    builder.row(InlineKeyboardButton(text="🖼 Видео-баннер", callback_data="admin_set_banner"))
    builder.row(InlineKeyboardButton(text="💾 Скачать БД", callback_data="admin_download_db"), InlineKeyboardButton(text="📤 Загрузить БД", callback_data="admin_upload_db"))
    builder.row(InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_panel"))
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    return builder.as_markup()

def get_subs_admin_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="➕ Добавить канал", callback_data="admin_add_channel"))
    for ch in get_channels(): builder.row(InlineKeyboardButton(text=f"❌ Удалить {ch[2]}", callback_data=f"admin_del_channel:{ch[0]}"))
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_panel"))
    return builder.as_markup()

async def check_user_subscriptions(user_id: int) -> bool:
    channels = get_channels()
    if not channels: return True
    for ch_id, _, _ in channels:
        try:
            member = await bot.get_chat_member(chat_id=ch_id, user_id=user_id)
            if member.status in ["left", "kicked"]: return False
        except: continue
    return True

async def send_subscription_message(message: types.Message, state: FSMContext):
    channels = get_channels()
    if not channels: return False
    builder = InlineKeyboardBuilder()
    for ch_id, link, title in channels: builder.row(InlineKeyboardButton(text=f"📢 {title}", url=link))
    builder.row(InlineKeyboardButton(text="✅ Я подписался", callback_data="check_subs_done"))
    await message.answer("⚠️ <b>Для использования бота подпишитесь на каналы:</b>", reply_markup=builder.as_markup(), parse_mode="HTML")
    await state.set_state(Form.check_subscriptions)
    return True

# ================= СТАРТ =================

@dp.message(Command("restart"))
async def cmd_restart(message: types.Message):
    if message.from_user.id != ADMIN_ID: return
    await message.answer("🔄 Бот перезапускается...")
    os._exit(0)

@dp.message(Command("admin"))
async def cmd_admin_panel(message: types.Message):
    if message.from_user.id != ADMIN_ID: return
    await message.answer("👑 <b>Админ-панель</b>", reply_markup=get_admin_panel_keyboard(), parse_mode="HTML")

@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    try:
        await state.clear()
        create_user(message.from_user.id, message.from_user.username or "")
        user = get_user(message.from_user.id)
        if user["is_blocked"]: return await message.answer("⛔ Вы заблокированы.")
        if not await check_user_subscriptions(message.from_user.id): return await send_subscription_message(message, state)
        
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
        banner_id = get_setting("banner_video_id")
        keyboard = get_main_keyboard(message.from_user.id)
        
        if banner_id:
            try: 
                await message.answer_video(video=banner_id, caption=text, reply_markup=keyboard, parse_mode="HTML")
            except Exception as e:
                logging.error(f"Ошибка баннера: {e}")
                await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
        else:
            await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
    except Exception as e:
        logging.error(f"Start error: {e}")
        await message.answer(f"Ошибка: {e}")

@dp.callback_query(F.data == "check_subs_done")
async def check_subs_done(callback: types.CallbackQuery, state: FSMContext):
    if await check_user_subscriptions(callback.from_user.id):
        await callback.message.delete()
        await cmd_start(callback.message, state)
    else: await callback.answer("❌ Вы подписались не на все каналы!", show_alert=True)

@dp.callback_query(F.data == "back_to_menu")
async def cmd_back(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(Form.main_menu)
    text = "Добро пожаловать 👋\n\n💼 <b>FunPay</b> — Мы специализированный сервис по обеспечению безопасности вне биржевых сделок.\n\n🔐 Выберите нужный раздел ниже:"
    banner_id = get_setting("banner_video_id")
    try: await callback.message.delete()
    except: pass
    if banner_id:
        try: await bot.send_video(callback.from_user.id, video=banner_id)
        except: pass
    await bot.send_message(callback.from_user.id, text, reply_markup=get_main_keyboard(callback.from_user.id), parse_mode="HTML")
    await callback.answer()

# ================= АДМИН ПАНЕЛЬ =================

@dp.callback_query(F.data == "admin_panel")
async def show_admin_panel(callback: types.CallbackQuery):
    try:
        # ИСПРАВЛЕНИЕ: Пропускаем, если это главный админ, даже если в БД роль "user"
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": 
            return await callback.answer("❌ Нет доступа", show_alert=True)
            
        await callback.message.edit_text("👑 <b>Админ-панель</b>\n\nУправление ботом:", reply_markup=get_admin_panel_keyboard(), parse_mode="HTML")
        await callback.answer()
    except TelegramBadRequest:
        await callback.answer("Обновлено")
    except Exception as e:
        await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data == "admin_set_banner")
async def admin_set_banner(callback: types.CallbackQuery, state: FSMContext):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        await state.set_state(Form.admin_waiting_banner)
        await callback.message.edit_text("🖼 <b>Видео-баннер</b>\n\nОтправьте видео.", parse_mode="HTML", reply_markup=InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_panel")).as_markup())
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.message(Form.admin_waiting_banner, F.video)
async def admin_save_banner(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID and get_user(message.from_user.id)["role"] != "admin": return
    set_setting("banner_video_id", message.video.file_id)
    await message.answer("✅ Видео-баннер установлен!", reply_markup=get_main_keyboard(message.from_user.id))
    await state.set_state(Form.main_menu)

@dp.callback_query(F.data == "admin_subs")
async def admin_subs_menu(callback: types.CallbackQuery):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        await callback.message.edit_text("📺 <b>Обязательные подписки</b>\n\n⚠️ <i>Бот должен быть админом в канале!</i>", reply_markup=get_subs_admin_keyboard(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data == "admin_add_channel")
async def admin_add_channel_start(callback: types.CallbackQuery, state: FSMContext):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        await state.set_state(Form.admin_add_channel)
        await callback.message.edit_text("➕ Отправьте <b>@username</b> или <b>ID</b> канала:", parse_mode="HTML", reply_markup=InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_subs")).as_markup())
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.message(Form.admin_add_channel)
async def admin_add_channel_process(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID and get_user(message.from_user.id)["role"] != "admin": return
    try:
        chat = await bot.get_chat(message.text.strip())
        bot_member = await bot.get_chat_member(chat.id, bot.id)
        if bot_member.status not in ["administrator", "creator"]: return await message.answer("❌ Бот не админ в этом канале!")
        link = chat.invite_link or f"https://t.me/{chat.username}" if chat.username else "Нет ссылки"
        add_channel(str(chat.id), link, chat.title)
        await message.answer(f"✅ Канал <b>{chat.title}</b> добавлен!", reply_markup=get_main_keyboard(message.from_user.id), parse_mode="HTML")
        await state.set_state(Form.main_menu)
    except Exception as e: await message.answer(f"❌ Ошибка: {e}")

@dp.callback_query(F.data.startswith("admin_del_channel:"))
async def admin_del_channel(callback: types.CallbackQuery):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        remove_channel(callback.data.split(":")[1])
        await callback.message.edit_text("✅ Канал удален.", reply_markup=get_subs_admin_keyboard())
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_start(callback: types.CallbackQuery, state: FSMContext):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        await state.set_state(Form.admin_broadcast)
        await callback.message.edit_text("📢 <b>Рассылка</b>\n\nОтправьте сообщение:", parse_mode="HTML", reply_markup=InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_panel")).as_markup())
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.message(Form.admin_broadcast)
async def admin_broadcast_process(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID and get_user(message.from_user.id)["role"] != "admin": return
    users = get_all_users(); success, failed = 0, 0
    await message.answer(f"⏳ Рассылка на {len(users)} польз...")
    for u in users:
        try:
            await message.copy_to(chat_id=u[0]); success += 1; await asyncio.sleep(0.05)
        except: failed += 1
    await message.answer(f"✅ Рассылка завершена!\nУспешно: {success}\nОшибок: {failed}", reply_markup=get_main_keyboard(message.from_user.id))
    await state.set_state(Form.main_menu)

# ================= СКАЧИВАНИЕ / ЗАГРУЗКА БД =================

@dp.callback_query(F.data == "admin_download_db")
async def admin_download_db(callback: types.CallbackQuery):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        if not os.path.exists(DB_FILE): return await callback.answer("❌ Файл не найден!", show_alert=True)
        await callback.message.answer_document(FSInputFile(DB_FILE, filename="bot_data.db"), caption="💾 <b>Резервная копия БД</b>", parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data == "admin_upload_db")
async def admin_upload_db_prompt(callback: types.CallbackQuery, state: FSMContext):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        await state.set_state(Form.admin_waiting_db)
        await callback.message.edit_text("📤 Отправьте файл <code>bot_data.db</code>:", parse_mode="HTML", reply_markup=InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_panel")).as_markup())
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.message(Form.admin_waiting_db, F.document)
async def admin_upload_db_process(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID and get_user(message.from_user.id)["role"] != "admin": return
    if message.document.file_name != "bot_data.db": return await message.answer("❌ Ожидается <code>bot_data.db</code>", parse_mode="HTML")
    file = await bot.get_file(message.document.file_id)
    await bot.download_file(file.file_path, DB_FILE)
    await message.answer("✅ <b>БД восстановлена!</b>", parse_mode="HTML", reply_markup=get_main_keyboard(message.from_user.id))
    await state.set_state(Form.main_menu)

# ================= УПРАВЛЕНИЕ ПОЛЬЗОВАТЕЛЯМИ =================

@dp.callback_query(F.data.startswith("admin_users_list:"))
async def admin_users_list(callback: types.CallbackQuery):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        page = int(callback.data.split(":")[1]); users = get_all_users()
        builder = InlineKeyboardBuilder()
        for u in users[(page*10):(page*10)+10]:
            u_id, u_name, u_bal, u_role, u_block = u
            status = "🔴" if u_block else ("👑" if u_role == "admin" else "🛡" if u_role == "moder" else "👤")
            builder.row(InlineKeyboardButton(text=f"{status} @{u_name or 'None'} | {u_bal:.0f}₽", callback_data=f"admin_user_info:{u_id}"))
        nav = InlineKeyboardBuilder()
        if page > 0: nav.button(text="⬅️ Назад", callback_data=f"admin_users_list:{page-1}")
        if (page+1)*10 < len(users): nav.button(text="Вперед ➡️", callback_data=f"admin_users_list:{page+1}")
        nav.row(InlineKeyboardButton(text="⬅️ В админку", callback_data="admin_panel"))
        builder.attach(nav)
        await callback.message.edit_text(f"👥 <b>Пользователи</b> (Стр. {page+1})\nВсего: {len(users)}\n\nВыберите:", reply_markup=builder.as_markup(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("admin_user_info:"))
async def admin_user_info(callback: types.CallbackQuery):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        u_id = int(callback.data.split(":")[1]); user = get_user(u_id)
        deals_count = db_exec("SELECT COUNT(*) FROM deals WHERE buyer_id = ? OR seller_id = ?", (u_id, u_id), fetchone=True)[0]
        role_text = "👑 Админ" if user["role"] == "admin" else "🛡 Модер" if user["role"] == "moder" else "👤 Юзер"
        block_text = "🔴 Заблокирован" if user["is_blocked"] else "🟢 Активен"
        text = f"👤 <b>Информация</b>\n\n🆔 ID: <code>{user['user_id']}</code>\n🌐 @{user['username'] or 'Нет'}\n💰 Баланс: <b>{user['balance']:.2f} ₽</b>\n📊 Сделок: {deals_count}\n🛡 Роль: {role_text}\n📝 Статус: {block_text}\n"
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="💸 Изменить баланс", callback_data=f"admin_edit_balance:{u_id}"))
        if user["role"] != "admin":
            builder.row(InlineKeyboardButton(text="👑 Сделать админом", callback_data=f"admin_set_role:{u_id}:admin"))
            if user["role"] == "moder": builder.row(InlineKeyboardButton(text="👤 Снять модера", callback_data=f"admin_set_role:{u_id}:user"))
            else: builder.row(InlineKeyboardButton(text="🛡 Сделать модером", callback_data=f"admin_set_role:{u_id}:moder"))
        if user["is_blocked"]: builder.row(InlineKeyboardButton(text="🟢 Разблокировать", callback_data=f"admin_block:{u_id}:0"))
        else: builder.row(InlineKeyboardButton(text="🔴 Заблокировать", callback_data=f"admin_block:{u_id}:1"))
        builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_users_list:0"))
        await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("admin_set_role:"))
async def admin_set_role(callback: types.CallbackQuery):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        _, u_id, role = callback.data.split(":"); update_user_role(int(u_id), role); await admin_user_info(callback)
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("admin_block:"))
async def admin_block(callback: types.CallbackQuery):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        _, u_id, block_status = callback.data.split(":"); update_user_block(int(u_id), int(block_status)); await admin_user_info(callback)
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("admin_edit_balance:"))
async def admin_edit_balance_start(callback: types.CallbackQuery, state: FSMContext):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        u_id = int(callback.data.split(":")[1]); await state.update_data(adm_user_id=u_id); await state.set_state(Form.admin_enter_amount)
        await callback.message.edit_text(f"💸 <b>Изменение баланса</b> (ID: {u_id})\n\nВведите сумму:", parse_mode="HTML", reply_markup=InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"admin_user_info:{u_id}")).as_markup())
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

# ================= МОДЕР И АДМИН НАЧИСЛЕНИЕ =================

@dp.callback_query(F.data == "moder_topup")
async def moder_topup_start(callback: types.CallbackQuery, state: FSMContext):
    try:
        user = get_user(callback.from_user.id)
        if user["role"] not in ["moder", "admin"] and callback.from_user.id != ADMIN_ID: return await callback.answer("❌ Нет прав.", show_alert=True)
        await state.update_data(adm_user_id=callback.from_user.id); await state.set_state(Form.admin_enter_amount)
        await callback.message.edit_text("🛡 <b>Начисление себе</b>\n\nВведите сумму:", parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.message(Form.admin_enter_amount)
async def admin_enter_amount(message: types.Message, state: FSMContext):
    try:
        user = get_user(message.from_user.id); data = await state.get_data(); u_id = data.get("adm_user_id")
        if user["role"] == "moder" and u_id != message.from_user.id: return await message.answer("❌ Только себе!")
        try: amount = float(message.text.replace(',', '.'))
        except: return await message.answer("❌ Введите число:")
        update_balance(u_id, amount); new_bal = get_user(u_id)["balance"]
        await message.answer(f"✅ Баланс изменен на {amount:+.2f} ₽.\nНовый баланс: {new_bal:.2f} ₽", reply_markup=get_main_keyboard(message.from_user.id))
        await state.set_state(Form.main_menu)
    except Exception as e: await message.answer(f"Ошибка: {e}")

# ================= БАЛАНС =================

@dp.callback_query(F.data == "my_balance")
async def show_balance(callback: types.CallbackQuery):
    try:
        balance = get_user(callback.from_user.id)["balance"]
        builder = InlineKeyboardBuilder().row(InlineKeyboardButton(text="💳 Пополнить", callback_data="topup_menu")).row(InlineKeyboardButton(text="🏧 Вывести", callback_data="withdraw_menu")).row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
        await callback.message.edit_text(f"💰 <b>Ваш баланс:</b> {balance:.2f} ₽\n\nВы можете пополнить или вывести:", reply_markup=builder.as_markup(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data == "withdraw_menu")
async def show_withdraw_menu(callback: types.CallbackQuery, state: FSMContext):
    try:
        balance = get_user(callback.from_user.id)["balance"]
        if balance <= 0: return await callback.answer("❌ Нет средств!", show_alert=True)
        await state.set_state(Form.withdraw_choose_currency)
        builder = InlineKeyboardBuilder().row(InlineKeyboardButton(text="💎 USDT", callback_data="wd:usdt"), InlineKeyboardButton(text="💠 GRAM", callback_data="wd:gram")).row(InlineKeyboardButton(text="⭐️ STARS", callback_data="wd:stars"), InlineKeyboardButton(text="₽ RUB", callback_data="wd:rub")).row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
        await callback.message.edit_text(f"🏧 <b>Вывод</b>\n\n💰 Баланс: {balance:.2f} ₽\n\nВыберите валюту:", reply_markup=builder.as_markup(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("wd:"))
async def withdraw_choose_currency(callback: types.CallbackQuery, state: FSMContext):
    try:
        currency = callback.data.split(":")[1]; await state.update_data(wd_currency=currency)
        builder = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="back_to_menu"))
        if currency in ["usdt", "gram"]: await state.set_state(Form.withdraw_enter_wallet); text = f"💎 <b>Вывод {currency.upper()}</b>\n\nОтправьте адрес кошелька:"
        elif currency == "stars": await state.set_state(Form.withdraw_enter_stars_code); text = f"⭐️ <b>Вывод Звёзд</b>\n\nОтправьте код:"
        elif currency == "rub": await state.set_state(Form.withdraw_enter_bank); text = f"₽ <b>Вывод рублей</b>\n\nВведите название банка:"
        await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.message(Form.withdraw_enter_wallet)
async def withdraw_wallet(message: types.Message, state: FSMContext):
    await state.update_data(wd_wallet=message.text.strip())
    await state.set_state(Form.withdraw_enter_amount)
    await message.answer("💰 Введите сумму:")

@dp.message(Form.withdraw_enter_stars_code)
async def withdraw_stars_code(message: types.Message, state: FSMContext):
    await state.update_data(wd_wallet=message.text.strip())
    await state.set_state(Form.withdraw_enter_amount)
    await message.answer("💰 Введите сумму:")

@dp.message(Form.withdraw_enter_bank)
async def withdraw_bank(message: types.Message, state: FSMContext):
    await state.update_data(wd_bank=message.text.strip())
    await state.set_state(Form.withdraw_enter_phone)
    await message.answer("📱 Введите номер телефона/карты:")

@dp.message(Form.withdraw_enter_phone)
async def withdraw_phone(message: types.Message, state: FSMContext):
    await state.update_data(wd_phone=message.text.strip())
    await state.set_state(Form.withdraw_enter_amount)
    await message.answer("💰 Введите сумму:")

@dp.message(Form.withdraw_enter_amount)
async def withdraw_amount(message: types.Message, state: FSMContext):
    try: amount = float(message.text.replace(',', '.'))
    except: return await message.answer("❌ Введите сумму:")
    data = await state.get_data(); balance = get_user(message.from_user.id)["balance"]
    if amount > balance: return await message.answer(f"❌ Недостаточно средств! Баланс: {balance:.2f} ₽")
    update_balance(message.from_user.id, -amount)
    currency = data.get("wd_currency").upper(); wallet = data.get("wd_wallet", "-"); bank = data.get("wd_bank", "-"); phone = data.get("wd_phone", "-")
    admin_text = f"🏧 <b>Заявка на вывод!</b>\n\n👤 @{message.from_user.username} (ID: {message.from_user.id})\n💰 Сумма: <b>{amount:.2f} ₽</b>\n💎 Валюта: {currency}\n\n"
    if currency in ["USDT", "GRAM"]: admin_text += f"🏦 Кошелек: <code>{wallet}</code>"
    elif currency == "STARS": admin_text += f"🎁 Код: <code>{wallet}</code>"
    elif currency == "RUB": admin_text += f"🏦 Банк: {bank}\n📱 Реквизит: <code>{phone}</code>"
    builder = InlineKeyboardBuilder().row(InlineKeyboardButton(text="✅ Выплачено", callback_data=f"wd_approve:{message.from_user.id}:{amount}"), InlineKeyboardButton(text="❌ Отклонить", callback_data=f"wd_reject:{message.from_user.id}:{amount}"))
    await bot.send_message(ADMIN_ID, admin_text, reply_markup=builder.as_markup(), parse_mode="HTML")
    await message.answer("⏳ <b>Заявка на вывод создана!</b>", reply_markup=get_main_keyboard(message.from_user.id), parse_mode="HTML")
    await state.set_state(Form.main_menu)

@dp.callback_query(F.data.startswith("wd_approve:"))
async def admin_approve_withdraw(callback: types.CallbackQuery):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        _, u_id, amount = callback.data.split(":"); await bot.send_message(int(u_id), f"✅ <b>Вывод одобрен!</b>\n\nСумма {float(amount):.2f} ₽ выплачена."); await callback.message.edit_text(f"✅ Выплата {float(amount):.2f} ₽ подтверждена.")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("wd_reject:"))
async def admin_reject_withdraw(callback: types.CallbackQuery):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        _, u_id, amount = callback.data.split(":"); u_id, amount = int(u_id), float(amount); update_balance(u_id, amount); await bot.send_message(u_id, f"❌ <b>Вывод отклонен!</b>\n\nСумма {amount:.2f} ₽ возвращена."); await callback.message.edit_text(f"❌ Заявка пользователя {u_id} отклонена.")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

# ================= СДЕЛКИ =================

@dp.callback_query(F.data == "create_deal")
async def create_deal_start(callback: types.CallbackQuery, state: FSMContext):
    try:
        if get_user(callback.from_user.id)["balance"] <= 0: return await callback.answer("❌ Недостаточно средств!", show_alert=True)
        await state.set_state(Form.creating_deal_nft_link)
        await callback.message.edit_text("🖼 <b>Шаг 1 из 3</b>\n\nОтправьте ссылку на NFT:", reply_markup=InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="back_to_menu")).as_markup(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.message(Form.creating_deal_nft_link)
async def process_nft_link(message: types.Message, state: FSMContext):
    if "t.me/" not in message.text and "fragment.com" not in message.text: return await message.answer("❌ Отправьте корректную ссылку:")
    await state.update_data(nft_link=message.text)
    await state.set_state(Form.creating_deal_description)
    await message.answer("📝 <b>Шаг 2 из 3</b>\n\nВведите описание:", parse_mode="HTML")

@dp.message(Form.creating_deal_description)
async def process_description(message: types.Message, state: FSMContext):
    await state.update_data(description=message.text)
    await state.set_state(Form.creating_deal_price)
    await message.answer("💰 <b>Шаг 3 из 3</b>\n\nВведите цену (без учета комиссии 3%):", parse_mode="HTML")

@dp.message(Form.creating_deal_price)
async def process_price(message: types.Message, state: FSMContext):
    try: price = float(message.text.replace(',', '.'))
    except: return await message.answer("❌ Введите цену:")
    if get_user(message.from_user.id)["balance"] < price:
        await message.answer("❌ Недостаточно средств!", reply_markup=get_main_keyboard(message.from_user.id))
        await state.clear()
        return
    data = await state.get_data()
    deal_code = ''.join(random.choice(string.ascii_letters + string.digits) for _ in range(10)).upper()
    save_deal(deal_code, {"buyer_id": message.from_user.id, "seller_id": None, "nft_link": data["nft_link"], "description": data["description"], "price": price, "status": "waiting_seller", "created_at": datetime.now().isoformat()})
    await message.answer(f"✅ <b>Сделка создана!</b>\n\n🔑 Код: <code>{deal_code}</code>\n💰 Цена: {price:.2f} ₽\n\nПередайте код продавцу. Он должен ввести /enter_code", parse_mode="HTML", reply_markup=get_main_keyboard(message.from_user.id))
    await state.set_state(Form.main_menu)

@dp.message(Command("enter_code"))
async def enter_code_start(message: types.Message, state: FSMContext):
    await message.answer("Введите код сделки:")
    await state.set_state(Form.entering_deal_code)

@dp.message(Form.entering_deal_code)
async def seller_enter_code(message: types.Message, state: FSMContext):
    deal_code = message.text.strip().upper(); deal = get_deal(deal_code)
    if not deal or deal["status"] != "waiting_seller":
        await message.answer("❌ Сделка не найдена или принята.")
        await state.clear()
        return
    if deal["buyer_id"] == message.from_user.id:
        await message.answer("❌ Вы не можете быть продавцом.")
        await state.clear()
        return
    deal["seller_id"] = message.from_user.id; deal["status"] = "pending_seller_accept"; save_deal(deal_code, deal)
    text = f"📦 <b>Новый заказ!</b>\n\n🔗 {deal['nft_link']}\n📝 {deal['description']}\n💰 Цена: {deal['price']:.2f} ₽\n\nПринять заказ?"
    builder = InlineKeyboardBuilder().row(InlineKeyboardButton(text="✅ Принять", callback_data=f"accept_deal:{deal_code}"), InlineKeyboardButton(text="❌ Отклонить", callback_data="back_to_menu"))
    await message.answer(text, reply_markup=builder.as_markup(), parse_mode="HTML", link_preview_options=LinkPreviewOptions(url=deal["nft_link"]))
    await state.clear()

@dp.callback_query(F.data.startswith("accept_deal:"))
async def seller_accept_deal(callback: types.CallbackQuery, state: FSMContext):
    try:
        deal_code = callback.data.split(":")[1]; deal = get_deal(deal_code)
        if not deal or deal["status"] != "pending_seller_accept": return await callback.answer("❌ Обработано.")
        deal["status"] = "waiting_payment"; save_deal(deal_code, deal); await callback.message.edit_text("✅ Вы приняли заказ. Ожидайте оплаты.")
        builder = InlineKeyboardBuilder().row(InlineKeyboardButton(text="💳 Оплатить", callback_data=f"pay_deal:{deal_code}"))
        await bot.send_message(deal["buyer_id"], f"🔔 <b>Продавец принял заказ!</b>\n\n🔗 {deal['nft_link']}\n💰 К оплате: {deal['price']:.2f} ₽", reply_markup=builder.as_markup(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("pay_deal:"))
async def buyer_pay_deal(callback: types.CallbackQuery, state: FSMContext):
    try:
        deal_code = callback.data.split(":")[1]; deal = get_deal(deal_code)
        if get_user(callback.from_user.id)["balance"] < deal["price"]: return await callback.answer("❌ Недостаточно средств!", show_alert=True)
        update_balance(callback.from_user.id, -deal["price"]); deal["status"] = "paid"; save_deal(deal_code, deal); await callback.message.edit_text("✅ Вы оплатили! Ожидайте передачи NFT.")
        text = f"💰 <b>Покупатель оплатил!</b>\n\n🔗 {deal['nft_link']}\n💵 Цена: {deal['price']:.2f} ₽\n\n📌 Нажмите «Передать NFT», отправьте подарок <b>@{NFT_GIFT_ACCOUNT}</b>, затем нажмите «Я передал»."
        builder = InlineKeyboardBuilder().row(InlineKeyboardButton(text="🎁 Передать NFT", url=f"tg://send_gift?to={NFT_GIFT_ACCOUNT}"), InlineKeyboardButton(text="✅ Я передал NFT", callback_data=f"confirm_nft_sent:{deal_code}"))
        await bot.send_message(deal["seller_id"], text, reply_markup=builder.as_markup(), parse_mode="HTML", link_preview_options=LinkPreviewOptions(url=deal["nft_link"]))
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("confirm_nft_sent:"))
async def seller_confirm_nft(callback: types.CallbackQuery, state: FSMContext):
    try:
        deal_code = callback.data.split(":")[1]; deal = get_deal(deal_code); await callback.message.edit_text("✅ Вы подтвердили отправку. Ожидайте проверки.")
        builder = InlineKeyboardBuilder().row(InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"admin_complete:{deal_code}"), InlineKeyboardButton(text="❌ Отклонить", callback_data=f"admin_reject_deal:{deal_code}"))
        await bot.send_message(ADMIN_ID, f"⚖️ <b>Проверка сделки</b> #{deal_code}\n\n🔗 {deal['nft_link']}\n💵 {deal['price']:.2f} ₽\n👤 {deal['seller_id']}\n👥 {deal['buyer_id']}", reply_markup=builder.as_markup(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("admin_complete:"))
async def admin_complete_deal(callback: types.CallbackQuery):
    try:
        if callback.from_user.id != ADMIN_ID and get_user(callback.from_user.id)["role"] != "admin": return await callback.answer("Нет прав", show_alert=True)
        deal_code = callback.data.split(":")[1]; deal = get_deal(deal_code)
        if not deal: return
        payout = deal["price"] * 0.97; update_balance(deal["seller_id"], payout); delete_deal(deal_code)
        await bot.send_message(deal["buyer_id"], "✅ Сделка завершена! NFT передан.", reply_markup=get_main_keyboard(deal["buyer_id"]))
        await bot.send_message(deal["seller_id"], f"✅ Сделка завершена! На баланс зачислено {payout:.2f} ₽", reply_markup=get_main_keyboard(deal["seller_id"]))
        await callback.message.edit_text(f"✅ Сделка #{deal_code} завершена.")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

# ================= ПРОЧЕЕ =================

@dp.callback_query(F.data == "details")
async def cmd_details(callback: types.CallbackQuery):
    try:
        builder = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
        await callback.message.edit_text("ℹ️ <b>Подробнее</b>\n\nМы гарант. Покупатель переводит средства, продавец передает товар.\n\nПо всем вопросам: @funpayrepleyer", reply_markup=builder.as_markup(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data == "requisites")
async def cmd_requisites(callback: types.CallbackQuery):
    try:
        builder = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
        await callback.message.edit_text("📩 <b>По всем вопросам:</b>\n\n👤 @funpayrepleyer", reply_markup=builder.as_markup(), parse_mode="HTML")
        await callback.answer()
    except Exception as e: await callback.answer(f"Ошибка: {e}", show_alert=True)

@dp.callback_query(F.data.in_(["referrals", "lang", "my_deals"]))
async def cmd_stub(callback: types.CallbackQuery): await callback.answer("🛠 Раздел в разработке", show_alert=True)

# ================= ВЕБ-СЕРВЕР =================

async def health_check(request): return web.Response(text="Bot is running")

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
                async with session.get(ping_url, timeout=10) as resp:
                    pass
            except Exception:
                pass
            await asyncio.sleep(600)

async def main():
    await start_web_server()
    asyncio.create_task(self_ping())
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())

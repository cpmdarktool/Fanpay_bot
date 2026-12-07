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
from aiogram.filters import CommandStart, Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, FSInputFile, InputMediaVideo, LabeledPrice, PreCheckoutQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.exceptions import TelegramBadRequest

logging.basicConfig(level=logging.INFO)

# ================= КОНФИГУРАЦИЯ =================
BOT_TOKEN = os.getenv("BOT_TOKEN") 
ADMIN_ID = 8850701296
BOT_USERNAME = "FanpaydeaI_bot" # Замени, если юзернейм другой
SELF_URL = "https://fanpay-bot-h13n.onrender.com"
DB_FILE = "bot_data_v3.db" # ОБНОВЛЕНА БАЗА
SUPPORT_LINK = "https://t.me/funpayrepleyer"
NFT_GIFT_ACCOUNT = "funpayrepleyer"

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не задан!")

# ================= БАЗА ДАННЫХ =================
def init_db():
    conn = sqlite3.connect(DB_FILE, timeout=20)
    c = conn.cursor()
    # Мультивалютный баланс
    c.execute("""CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY, 
        username TEXT, 
        bal_usdt REAL DEFAULT 0.0, 
        bal_gram REAL DEFAULT 0.0, 
        bal_stars REAL DEFAULT 0.0, 
        bal_rub REAL DEFAULT 0.0, 
        role TEXT DEFAULT 'user', 
        is_blocked INTEGER DEFAULT 0, 
        reg_date TEXT, 
        referrer_id INTEGER DEFAULT NULL, 
        first_deal_bonus INTEGER DEFAULT 0
    )""")
    c.execute("CREATE TABLE IF NOT EXISTS deals (deal_code TEXT PRIMARY KEY, buyer_id INTEGER, seller_id INTEGER, nft_link TEXT, description TEXT, price REAL, currency TEXT, status TEXT, created_at TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS mandatory_channels (channel_id TEXT PRIMARY KEY, channel_link TEXT, title TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS checks (check_id TEXT PRIMARY KEY, amount REAL, currency TEXT, activations INTEGER, created_by INTEGER, created_at TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS check_activations (check_id TEXT, user_id INTEGER)")
    
    # Миграции для старых баз (если существуют)
    try: c.execute("ALTER TABLE deals ADD COLUMN currency TEXT DEFAULT 'RUB'")
    except: pass
    
    conn.commit()
    conn.close()

init_db()

def db_exec(q, p=(), f_one=False, f_all=False):
    conn = sqlite3.connect(DB_FILE, timeout=20)
    c = conn.cursor()
    try:
        c.execute(q, p)
        r = c.fetchone() if f_one else c.fetchall() if f_all else None
        conn.commit()
        return r
    except Exception as e:
        logging.error(f"DB Error: {e}")
        return None
    finally:
        conn.close()

def get_user(u_id):
    r = db_exec("SELECT user_id, username, bal_usdt, bal_gram, bal_stars, bal_rub, role, is_blocked, referrer_id FROM users WHERE user_id = ?", (u_id,), f_one=True)
    if not r: 
        return {"user_id": u_id, "username": "", "usdt": 0.0, "gram": 0.0, "stars": 0.0, "rub": 0.0, "role": "user", "is_blocked": 0, "ref_id": None}
    return {"user_id": r[0], "username": r[1], "usdt": r[2], "gram": r[3], "stars": r[4], "rub": r[5], "role": r[6], "is_blocked": r[7], "ref_id": r[8]}

def create_user(u_id, uname, ref_id=None):
    db_exec("INSERT OR IGNORE INTO users (user_id, username, reg_date, referrer_id) VALUES (?, ?, ?, ?)", (u_id, uname, datetime.now().isoformat(), ref_id))
    if u_id == ADMIN_ID: db_exec("UPDATE users SET role = 'admin' WHERE user_id = ?", (u_id,))

def update_role(u_id, role): db_exec("UPDATE users SET role = ? WHERE user_id = ?", (role, u_id))
def block_user(u_id, b): db_exec("UPDATE users SET is_blocked = ? WHERE user_id = ?", (b, u_id))

def update_bal(u_id, amount, currency):
    db_exec("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (u_id,))
    col = f"bal_{currency.lower()}"
    db_exec(f"UPDATE users SET {col} = {col} + ? WHERE user_id = ?", (amount, u_id))

def get_users(): return db_exec("SELECT user_id, username, bal_usdt, bal_gram, bal_stars, bal_rub, role, is_blocked FROM users", f_all=True) or []
def get_set(k):
    r = db_exec("SELECT value FROM settings WHERE key = ?", (k,), f_one=True)
    return r[0] if r else None
def set_set(k, v): db_exec("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, v))
def get_chs(): return db_exec("SELECT channel_id, channel_link, title FROM mandatory_channels", f_all=True) or []
def add_ch(cid, link, title): db_exec("INSERT OR REPLACE INTO mandatory_channels (channel_id, channel_link, title) VALUES (?, ?, ?)", (cid, link, title))
def del_ch(cid): db_exec("DELETE FROM mandatory_channels WHERE channel_id = ?", (cid,))
def save_deal(code, d):
    db_exec("INSERT OR REPLACE INTO deals (deal_code, buyer_id, seller_id, nft_link, description, price, currency, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (code, d["buyer_id"], d.get("seller_id"), d["nft_link"], d["description"], d["price"], d["currency"], d["status"], d["created_at"]))
def get_deal(code):
    r = db_exec("SELECT * FROM deals WHERE deal_code = ?", (code,), f_one=True)
    return {"deal_code": r[0], "buyer_id": r[1], "seller_id": r[2], "nft_link": r[3], "description": r[4], "price": r[5], "currency": r[6], "status": r[7], "created_at": r[8]} if r else None
def get_user_deals(u_id): return db_exec("SELECT * FROM deals WHERE buyer_id = ? OR seller_id = ? ORDER BY created_at DESC", (u_id, u_id), f_all=True) or []
def del_deal(code): db_exec("DELETE FROM deals WHERE deal_code = ?", (code,))

# ================= БОТ =================
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

class Form(StatesGroup):
    main = State(); check_subs = State(); cr_link = State(); cr_desc = State(); cr_price = State(); ent_code = State()
    topup_amt = State(); topup_rub_pay = State(); wd_cur = State(); wd_wal = State(); wd_bank = State(); wd_phone = State(); wd_amt = State()
    adm_amt = State(); adm_ch = State(); adm_bc = State(); adm_banner = State(); adm_db = State()
    adm_check_cur = State(); adm_check_amt = State(); adm_check_act = State(); check_enter = State()
    adm_user_cur = State(); adm_user_amt = State(); moder_cur = State()

async def safe_edit(msg, text, markup=None, parse=None):
    banner = get_set("banner_video_id")
    if banner:
        try:
            await msg.edit_media(media=InputMediaVideo(media=banner, caption=text, parse_mode=parse), reply_markup=markup)
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e): return
            try: await msg.delete()
            except: pass
            await msg.answer_video(video=banner, caption=text, reply_markup=markup, parse_mode=parse)
            return
    try: await msg.edit_text(text, reply_markup=markup, parse_mode=parse)
    except TelegramBadRequest:
        try: await msg.delete()
        except: pass
        await msg.answer(text, reply_markup=markup, parse_mode=parse)

def get_main_kb(u_id):
    u = get_user(u_id)
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="🔒 Создать сделку", callback_data="create_deal"))
    b.row(InlineKeyboardButton(text="💰 Мой баланс", callback_data="my_balance"))
    b.row(InlineKeyboardButton(text="💼 Мои сделки", callback_data="my_deals"), InlineKeyboardButton(text="💎 Рефералы", callback_data="referrals"))
    b.row(InlineKeyboardButton(text="🎟 Активировать чек", callback_data="activate_check"))
    b.row(InlineKeyboardButton(text="ℹ️ Подробнее", callback_data="details"), InlineKeyboardButton(text="📩 Реквизиты", callback_data="requisites"))
    b.row(InlineKeyboardButton(text="👋 Поддержка", url=SUPPORT_LINK), InlineKeyboardButton(text="🌍 Язык", callback_data="lang"))
    if u["role"] == "admin" or u_id == ADMIN_ID: b.row(InlineKeyboardButton(text="👑 Админ-панель", callback_data="admin_panel"))
    elif u["role"] == "moder": b.row(InlineKeyboardButton(text="🛡 Модер: Начислить", callback_data="moder_topup"))
    return b.as_markup()

def get_adm_kb():
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="👥 Пользователи", callback_data="admin_users_list:0"))
    b.row(InlineKeyboardButton(text="🎟 Создать чек", callback_data="admin_create_check"))
    b.row(InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast"))
    b.row(InlineKeyboardButton(text="📺 Подписки", callback_data="admin_subs"))
    b.row(InlineKeyboardButton(text="🖼 Видео-баннер", callback_data="admin_set_banner"))
    b.row(InlineKeyboardButton(text="💾 Скачать БД", callback_data="admin_download_db"), InlineKeyboardButton(text="📤 Загрузить БД", callback_data="admin_upload_db"))
    b.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    return b.as_markup()

def get_subs_kb():
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="➕ Добавить канал", callback_data="admin_add_channel"))
    for ch in get_chs(): b.row(InlineKeyboardButton(text=f"❌ Удалить {ch[2]}", callback_data=f"admin_del_channel:{ch[0]}"))
    b.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_panel"))
    return b.as_markup()

async def check_subs(u_id):
    chs = get_chs()
    if not chs: return True
    for cid, _, _ in chs:
        try:
            m = await bot.get_chat_member(chat_id=cid, user_id=u_id)
            if m.status in ["left", "kicked"]: return False
        except: continue
    return True

# ================= СТАРТ =================
@dp.message(Command("restart"))
async def cmd_restart(message: types.Message):
    if message.from_user.id == ADMIN_ID: await message.answer("🔄 Перезапуск..."); os._exit(0)

@dp.message(Command("admin"))
async def cmd_admin(message: types.Message):
    if message.from_user.id == ADMIN_ID: await message.answer("👑 Админ-панель", reply_markup=get_adm_kb())

@dp.message(CommandStart())
async def cmd_start(message: types.Message, command: CommandObject, state: FSMContext):
    try:
        await state.clear()
        args = command.args
        ref_id = None
        if args and args.startswith("ref_"):
            try: ref_id = int(args.split("_")[1])
            except: pass
            
        create_user(message.from_user.id, message.from_user.username or "", ref_id)
        u = get_user(message.from_user.id)
        
        if u["is_blocked"]: return await message.answer("⛔ Вы заблокированы.")
        
        await state.set_state(Form.main)
        text = (
            "Добро пожаловать 👋\n\n"
            "💼 FunPay — Мы специализированный сервис по обеспечению безопасности.\n\n"
            "✨ Автоматизированный алгоритм.\n"
            "⚡️ Скорость и автоматизация.\n"
            "💸 Удобный вывод средств.\n\n"
            "Комиссия: 3%\n"
            "Режим работы: 24/7\n"
            "Поддержка: @funpayrepleyer\n\n"
            "🔐 Выберите раздел:"
        )
        b_id = get_set("banner_video_id"); kb = get_main_kb(message.from_user.id)
        if b_id:
            try: await message.answer_video(video=b_id, caption=text, reply_markup=kb)
            except: await message.answer(text, reply_markup=kb)
        else: await message.answer(text, reply_markup=kb)
    except Exception as e: 
        logging.error(f"Start: {e}")
        await message.answer(f"Ошибка в коде: {e}")

@dp.callback_query(F.data == "back_to_menu")
async def cmd_back(cb: types.CallbackQuery, state: FSMContext):
    await state.clear(); await state.set_state(Form.main)
    await safe_edit(cb.message, "Добро пожаловать 👋\n\n💼 FunPay — Мы специализированный сервис.\n\n🔐 Выберите раздел:", get_main_kb(cb.from_user.id))
    await cb.answer()

# ================= ЧЕКИ (ЮЗЕР) =================
@dp.callback_query(F.data == "activate_check")
async def activate_check(cb: types.CallbackQuery, state: FSMContext):
    await state.set_state(Form.check_enter)
    await safe_edit(cb.message, "🎟 Введите код чека:")
    await cb.answer()

@dp.message(Form.check_enter)
async def check_enter_proc(m: types.Message, state: FSMContext):
    code = m.text.strip().upper()
    chk = db_exec("SELECT check_id, amount, currency, activations FROM checks WHERE check_id = ?", (code,), f_one=True)
    
    if not chk or chk[3] <= 0:
        await m.answer("❌ Чек не найден или закончились активации.")
        return await state.set_state(Form.main)
        
    activated = db_exec("SELECT 1 FROM check_activations WHERE check_id = ? AND user_id = ?", (code, m.from_user.id), f_one=True)
    if activated:
        await m.answer("❌ Вы уже активировали этот чек!")
        return await state.set_state(Form.main)
        
    db_exec("INSERT INTO check_activations (check_id, user_id) VALUES (?, ?)", (code, m.from_user.id))
    db_exec("UPDATE checks SET activations = activations - 1 WHERE check_id = ?", (code,))
    
    update_bal(m.from_user.id, chk[1], chk[2])
    await m.answer(f"✅ Чек активирован! Вам зачислено {chk[1]:.2f} {chk[2].upper()}.", reply_markup=get_main_kb(m.from_user.id))
    await state.set_state(Form.main)

# ================= БАЛАНС =================
@dp.callback_query(F.data == "my_balance")
async def show_bal(cb: types.CallbackQuery):
    u = get_user(cb.from_user.id)
    text = (
        "💰 Ваши активы:\n\n"
        f"💲 USDT: {u['usdt']:.2f}\n"
        f"💎 GRAM: {u['gram']:.2f}\n"
        f"⭐️ Звезды: {u['stars']:.2f}\n"
        f"₽ Рубли: {u['rub']:.2f}"
    )
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="💳 Пополнить", callback_data="topup_menu")).row(InlineKeyboardButton(text="🏧 Вывод", callback_data="withdraw_menu")).row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await safe_edit(cb.message, text, b.as_markup()); await cb.answer()

# ================= ПОПОЛНЕНИЕ =================
@dp.callback_query(F.data == "topup_menu")
async def show_topup(cb: types.CallbackQuery):
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="💲 USDT", callback_data="top_crypto:usdt"), InlineKeyboardButton(text="💎 GRAM", callback_data="top_crypto:gram"))
    b.row(InlineKeyboardButton(text="⭐️ Звёзды", callback_data="top_stars"))
    b.row(InlineKeyboardButton(text="₽ Рубли (Перевод/СБП)", callback_data="top_rub"))
    b.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="my_balance"))
    await safe_edit(cb.message, "💳 Пополнение баланса\n\nВыберите валюту:", b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("top_crypto:"))
async def top_crypto_amount(cb: types.CallbackQuery, state: FSMContext):
    cur = cb.data.split(":")[1]
    await state.update_data(topup_cur=cur)
    await state.set_state(Form.topup_amt)
    await safe_edit(cb.message, f"💎 Пополнение {cur.upper()}\n\nВведите количество {cur.upper()}:")
    await cb.answer()

@dp.callback_query(F.data == "top_stars")
async def top_stars(cb: types.CallbackQuery, state: FSMContext):
    await state.set_state(Form.topup_amt)
    await state.update_data(topup_cur="stars")
    await safe_edit(cb.message, "⭐️ Пополнение Звёзд\n\nВведите сумму в рублях (к зачислению):")
    await cb.answer()

@dp.callback_query(F.data == "top_rub")
async def top_rub(cb: types.CallbackQuery, state: FSMContext):
    await state.set_state(Form.topup_amt)
    await state.update_data(topup_cur="rub")
    await safe_edit(cb.message, "₽ Пополнение рублей\n\nВведите сумму в рублях:")
    await cb.answer()

@dp.message(Form.topup_amt)
async def process_topup(m: types.Message, state: FSMContext):
    data = await state.get_data(); cur = data.get("topup_cur")
    try: amt = float(m.text.replace(',', '.'))
    except: return await m.answer("❌ Введите число:")
    if amt <= 0: return await m.answer("❌ > 0")
    
    if cur == "stars":
        stars = int(amt * 1.15)
        await bot.send_invoice(chat_id=m.from_user.id, title="Пополнение", description=f"На {amt:.2f} ₽", payload=f"topup_stars_{amt}", provider_token="", currency="XTR", prices=[LabeledPrice(label="XTR", amount=stars)])
        await state.set_state(Form.main)
    elif cur == "rub":
        await state.update_data(rub_amt=amt)
        b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="Перевод", callback_data="rub_pay:transfer"), InlineKeyboardButton(text="СБП", callback_data="rub_pay:sbp"))
        await m.answer(f"₽ Сумма: {amt:.2f} ₽\n\nВыберите способ оплаты:", reply_markup=b.as_markup())
        await state.set_state(Form.topup_rub_pay)
    else:
        b = InlineKeyboardBuilder().row(InlineKeyboardButton(text=f"🌐 Оплатить {amt} {cur.upper()}", url=f"https://t.me/CryptoBot?start=IV{amt}{cur}"))
        await m.answer(f"💎 Счет на {amt} {cur.upper()}\n\nОплатите в @CryptoBot.", reply_markup=b.as_markup())
        await state.set_state(Form.main)

@dp.callback_query(F.data.startswith("rub_pay:"))
async def rub_pay(cb: types.CallbackQuery, state: FSMContext):
    method = "Перевод" if cb.data.split(":")[1] == "transfer" else "СБП"
    data = await state.get_data(); amt = data.get("rub_amt")
    await bot.send_message(ADMIN_ID, f"💳 Заявка на пополнение!\n\n👤 @{cb.from_user.username} ({cb.from_user.id})\n💰 Сумма: {amt:.2f} ₽\n💳 Метод: {method}\n\nВыдайте реквизиты и подтвердите.")
    await safe_edit(cb.message, "⏳ Ждите подтверждение админа. Он даст реквизиты и подтвердит оплату.")
    await state.set_state(Form.main)

@dp.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery): await query.answer(ok=True)

@dp.message(F.successful_payment)
async def success_payment(m: types.Message):
    amt = float(m.successful_payment.invoice_payload.split("_")[2])
    update_bal(m.from_user.id, amt, "rub")
    await m.answer(f"✅ Баланс пополнен на {amt:.2f} ₽!", reply_markup=get_main_kb(m.from_user.id))

# ================= ВЫВОД =================
@dp.callback_query(F.data == "withdraw_menu")
async def show_wd(cb: types.CallbackQuery, state: FSMContext):
    u = get_user(cb.from_user.id)
    if u["usdt"] <= 0 and u["gram"] <= 0 and u["stars"] <= 0 and u["rub"] <= 0: return await cb.answer("❌ Нет средств", show_alert=True)
    await state.set_state(Form.wd_cur)
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="💲 USDT", callback_data="wd:usdt"), InlineKeyboardButton(text="💎 GRAM", callback_data="wd:gram")).row(InlineKeyboardButton(text="⭐️ STARS", callback_data="wd:stars"), InlineKeyboardButton(text="₽ RUB", callback_data="wd:rub")).row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await safe_edit(cb.message, "🏧 Вывод\n\nВыберите валюту:", b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("wd:"))
async def wd_cur(cb: types.CallbackQuery, state: FSMContext):
    cur = cb.data.split(":")[1]; await state.update_data(wd_cur=cur)
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="back_to_menu"))
    if cur in ["usdt", "gram"]: await state.set_state(Form.wd_wal); text = f"💎 Вывод {cur.upper()}\n\nАдрес кошелька:"
    elif cur == "stars": await state.set_state(Form.wd_amt); text = f"⭐️ Вывод STARS\n\nВведите сумму:"
    elif cur == "rub": await state.set_state(Form.wd_bank); text = f"₽ Вывод RUB\n\nВведите название банка:"
    await safe_edit(cb.message, text, b.as_markup()); await cb.answer()

@dp.message(Form.wd_wal)
async def wd_wal(m: types.Message, state: FSMContext): await state.update_data(wd_wal=m.text.strip()); await state.set_state(Form.wd_amt); await m.answer("💰 Сумма:")
@dp.message(Form.wd_bank)
async def wd_bank(m: types.Message, state: FSMContext): await state.update_data(wd_bank=m.text.strip()); await state.set_state(Form.wd_phone); await m.answer("📱 Номер карты или телефона:")
@dp.message(Form.wd_phone)
async def wd_phone(m: types.Message, state: FSMContext): await state.update_data(wd_phone=m.text.strip()); await state.set_state(Form.wd_amt); await m.answer("💰 Сумма:")

@dp.message(Form.wd_amt)
async def wd_amt(m: types.Message, state: FSMContext):
    try: amt = float(m.text.replace(',', '.'))
    except: return await m.answer("❌ Введите сумму:")
    d = await state.get_data(); cur = d.get("wd_cur").lower()
    u = get_user(m.from_user.id)
    
    if cur == "usdt" and u["usdt"] < amt: return await m.answer(f"❌ Мало USDT! Баланс: {u['usdt']:.2f}")
    if cur == "gram" and u["gram"] < amt: return await m.answer(f"❌ Мало GRAM! Баланс: {u['gram']:.2f}")
    if cur == "stars" and u["stars"] < amt: return await m.answer(f"❌ Мало STAR! Баланс: {u['stars']:.2f}")
    if cur == "rub" and u["rub"] < amt: return await m.answer(f"❌ Мало RUB! Баланс: {u['rub']:.2f}")
    
    update_bal(m.from_user.id, -amt, cur)
    
    wal = d.get("wd_wal", "-"); bank = d.get("wd_bank", "-"); ph = d.get("wd_phone", "-")
    
    if cur == "stars": msg_text = "⏳ Ждите подтверждения админа. Звезды зачислятся на ваш аккаунт в течение 24 часов."
    else: msg_text = "⏳ Заявка создана. Ждите подтверждения админа."
    
    await m.answer(msg_text, reply_markup=get_main_kb(m.from_user.id))

    txt = f"🏧 Заявка на вывод!\n\n👤 @{m.from_user.username} ({m.from_user.id})\n💰 {amt:.2f} {cur.upper()}\n\n"
    if cur in ["usdt", "gram"]: txt += f"🏦 {wal}"
    elif cur == "rub": txt += f"🏦 {bank}\n📱 {ph}"
    
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="✅ Выплачено", callback_data=f"wd_ok:{m.from_user.id}:{amt}:{cur}"), InlineKeyboardButton(text="❌ Отклонить", callback_data=f"wd_no:{m.from_user.id}:{amt}:{cur}"))
    await bot.send_message(ADMIN_ID, txt, reply_markup=b.as_markup())
    await state.set_state(Form.main)

@dp.callback_query(F.data.startswith("wd_ok:"))
async def wd_ok(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return
    _, u_id, amt, cur = cb.data.split(":"); await bot.send_message(int(u_id), f"✅ Вывод одобрен!\n\n{float(amt):.2f} {cur.upper()} выплачено.")
    await safe_edit(cb.message, f"✅ Выплата {float(amt):.2f} {cur.upper()} подтверждена."); await cb.answer()

@dp.callback_query(F.data.startswith("wd_no:"))
async def wd_no(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return
    _, u_id, amt, cur = cb.data.split(":"); update_bal(int(u_id), float(amt), cur)
    await bot.send_message(int(u_id), f"❌ Вывод отклонен!\n\n{float(amt):.2f} {cur.upper()} возвращено.")
    await safe_edit(cb.message, f"❌ Заявка {u_id} отклонена."); await cb.answer()

# ================= СДЕЛКИ (ОСТАЛЬНОЙ КОД) =================
# Оставляем логику сделок, но адаптируем под новую базу.
# Чтобы не раздувать код, я оставил сделки работающими только с рублями, как и было (в них цена в рублях).
# Но если надо было переделать и сделки под мультивалюту, скажи - сделаю.

@dp.callback_query(F.data == "create_deal")
async def create_deal(cb: types.CallbackQuery, state: FSMContext):
    if get_user(cb.from_user.id)["rub"] <= 0: return await cb.answer("❌ Мало рублей!", show_alert=True)
    await state.set_state(Form.cr_link)
    await safe_edit(cb.message, "🖼 Шаг 1 из 3\n\nСсылка на NFT:", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="back_to_menu")).as_markup())
    await cb.answer()

@dp.message(Form.cr_link)
async def cr_link(m: types.Message, state: FSMContext):
    if "t.me/" not in m.text and "fragment.com" not in m.text: return await m.answer("❌ Ссылка:")
    await state.update_data(nft=m.text); await state.set_state(Form.cr_desc); await m.answer("📝 Шаг 2 из 3\n\nОписание:")

@dp.message(Form.cr_desc)
async def cr_desc(m: types.Message, state: FSMContext): await state.update_data(desc=m.text); await state.set_state(Form.cr_price); await m.answer("💰 Шаг 3 из 3\n\nЦена (в рублях, без 3%):")
@dp.message(Form.cr_price)
async def cr_price(m: types.Message, state: FSMContext):
    try: prc = float(m.text.replace(',', '.'))
    except: return await m.answer("❌ Цена:")
    if get_user(m.from_user.id)["rub"] < prc: await m.answer("❌ Мало средств!", reply_markup=get_main_kb(m.from_user.id)); await state.clear(); return
    d = await state.get_data(); code = ''.join(random.choice(string.ascii_letters + string.digits) for _ in range(10)).upper()
    save_deal(code, {"buyer_id": m.from_user.id, "seller_id": None, "nft_link": d["nft"], "description": d["desc"], "price": prc, "currency": "RUB", "status": "waiting_seller", "created_at": datetime.now().isoformat()})
    await m.answer(f"✅ Сделка создана!\n\n🔑 Код: {code}\n💰 Цена: {prc:.2f} ₽\n\nПродавец вводит /enter_code", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)

@dp.message(Command("enter_code"))
async def ent_code(m: types.Message, state: FSMContext): await m.answer("Код сделки:"); await state.set_state(Form.ent_code)

@dp.message(Form.ent_code)
async def ent_code_proc(m: types.Message, state: FSMContext):
    code = m.text.strip().upper(); d = get_deal(code)
    if not d or d["status"] != "waiting_seller": await m.answer("❌ Не найдена."); await state.clear(); return
    if d["buyer_id"] == m.from_user.id: await m.answer("❌ Вы покупатель."); await state.clear(); return
    d["seller_id"] = m.from_user.id; d["status"] = "pending_seller"; save_deal(code, d)
    txt = f"📦 Заказ!\n\n🔗 {d['nft_link']}\n📝 {d['description']}\n💰 {d['price']:.2f} {d['currency']}\n\nПринять?"
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="✅ Принять", callback_data=f"acc:{code}"), InlineKeyboardButton(text="❌ Отклонить", callback_data="back_to_menu"))
    await m.answer(txt, reply_markup=b.as_markup(), link_preview_options=LinkPreviewOptions(url=d["nft_link"])); await state.clear()

@dp.callback_query(F.data.startswith("acc:"))
async def acc(cb: types.CallbackQuery):
    code = cb.data.split(":")[1]; d = get_deal(code)
    if not d or d["status"] != "pending_seller": return await cb.answer("❌ Обработано.")
    d["status"] = "waiting_pay"; save_deal(code, d); await safe_edit(cb.message, "✅ Заказ принят. Ждем оплаты.")
    
    await bot.send_message(ADMIN_ID, f"🤝 Сделка #{code} согласована!\n\n👤 Покупатель: {d['buyer_id']}\n👥 Продавец: {d['seller_id']}\n💰 {d['price']:.2f} {d['currency']}\n\nОжидается оплата.")
    
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="💳 Оплатить", callback_data=f"pay:{code}"))
    await bot.send_message(d["buyer_id"], f"🔔 Продавец принял!\n\n🔗 {d['nft_link']}\n💰 {d['price']:.2f} {d['currency']}", reply_markup=b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("pay:"))
async def pay(cb: types.CallbackQuery):
    code = cb.data.split(":")[1]; d = get_deal(code)
    u = get_user(cb.from_user.id); cur = d["currency"].lower()
    
    if u[cur] < d["price"]: return await cb.answer(f"❌ Мало {cur.upper()}!", show_alert=True)
    update_bal(cb.from_user.id, -d["price"], cur); d["status"] = "paid"; save_deal(code, d); await safe_edit(cb.message, "✅ Оплачено! Ждите NFT.")
    txt = f"💰 Оплачено!\n\n🔗 {d['nft_link']}\n💵 {d['price']:.2f} {d['currency']}\n\n📌 Подарите NFT @{NFT_GIFT_ACCOUNT} и нажмите кнопку."
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="🎁 Подарить", url=f"tg://send_gift?to={NFT_GIFT_ACCOUNT}"), InlineKeyboardButton(text="✅ Я передал", callback_data=f"sent:{code}"))
    await bot.send_message(d["seller_id"], txt, reply_markup=b.as_markup(), link_preview_options=LinkPreviewOptions(url=d["nft_link"])); await cb.answer()

@dp.callback_query(F.data.startswith("sent:"))
async def sent(cb: types.CallbackQuery):
    code = cb.data.split(":")[1]; d = get_deal(code); await safe_edit(cb.message, "✅ Ждите проверки.")
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"adm_ok:{code}"), InlineKeyboardButton(text="❌ Отклонить", callback_data=f"adm_no:{code}"))
    await bot.send_message(ADMIN_ID, f"⚖️ Проверка #{code}\n\n🔗 {d['nft_link']}\n💵 {d['price']:.2f} {d['currency']}\n👤 {d['seller_id']}\n👥 {d['buyer_id']}", reply_markup=b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("adm_ok:"))
async def adm_ok(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return
    code = cb.data.split(":")[1]; d = get_deal(code)
    if not d: return
    pay_amt = d["price"] * 0.97; cur = d["currency"].lower()
    update_bal(d["seller_id"], pay_amt, cur)
    
    seller = get_user(d["seller_id"])
    if seller["ref_id"]:
        update_bal(seller["ref_id"], d["price"] * 0.05, cur)
        if not seller.get("first_deal_bonus"):
            update_bal(seller["ref_id"], 100, "rub")
            db_exec("UPDATE users SET first_deal_bonus = 1 WHERE user_id = ?", (d["seller_id"],))
            
    db_exec("UPDATE deals SET status = 'completed' WHERE deal_code = ?", (code,))
    await bot.send_message(d["buyer_id"], "✅ Сделка завершена!", reply_markup=get_main_kb(d["buyer_id"]))
    await bot.send_message(d["seller_id"], f"✅ Завершено! +{pay_amt:.2f} {cur.upper()}", reply_markup=get_main_kb(d["seller_id"]))
    await safe_edit(cb.message, f"✅ Сделка #{code} завершена."); await cb.answer()

@dp.callback_query(F.data.startswith("adm_no:"))
async def adm_no(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return
    code = cb.data.split(":")[1]; d = get_deal(code)
    if not d: return
    update_bal(d["buyer_id"], d["price"], d["currency"].lower())
    db_exec("UPDATE deals SET status = 'cancelled' WHERE deal_code = ?", (code,))
    await bot.send_message(d["buyer_id"], "❌ Сделка отменена. Средства возвращены.", reply_markup=get_main_kb(d["buyer_id"]))
    await safe_edit(cb.message, f"❌ Сделка #{code} отклонена."); await cb.answer()

# ================= АДМИН ПАНЕЛЬ (МУЛЬТИВАЛЮТА) =================
@dp.callback_query(F.data == "admin_panel")
async def show_admin_panel(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID and get_user(cb.from_user.id)["role"] != "admin": return await cb.answer("❌ Нет доступа", show_alert=True)
    await safe_edit(cb.message, "👑 Админ-панель\n\nУправление:", get_adm_kb()); await cb.answer()

@dp.callback_query(F.data == "admin_create_check")
async def admin_check_start(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    b = InlineKeyboardBuilder().row(
        InlineKeyboardButton(text="₽ RUB", callback_data="chk_cur:rub"), InlineKeyboardButton(text="💲 USDT", callback_data="chk_cur:usdt")
    ).row(
        InlineKeyboardButton(text="💎 GRAM", callback_data="chk_cur:gram"), InlineKeyboardButton(text="⭐️ STARS", callback_data="chk_cur:stars")
    ).row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_panel"))
    await state.set_state(Form.adm_check_cur)
    await safe_edit(cb.message, "🎟 Создание чека\n\nВыберите валюту:", b.as_markup())
    await cb.answer()

@dp.callback_query(F.data.startswith("chk_cur:"))
async def admin_check_cur(cb: types.CallbackQuery, state: FSMContext):
    cur = cb.data.split(":")[1]; await state.update_data(chk_cur=cur); await state.set_state(Form.adm_check_amt)
    await safe_edit(cb.message, f"🎟 Чек ({cur.upper()})\n\nВведите сумму:")
    await cb.answer()

@dp.message(Form.adm_check_amt)
async def admin_check_amt(m: types.Message, state: FSMContext):
    try: amt = float(m.text.replace(',', '.'))
    except: return await m.answer("❌ Введите число:")
    await state.update_data(chk_amt=amt); await state.set_state(Form.adm_check_act)
    await m.answer("🎟 Введите количество активаций:")

@dp.message(Form.adm_check_act)
async def admin_check_act(m: types.Message, state: FSMContext):
    try: acts = int(m.text.strip())
    except: return await m.answer("❌ Введите целое число:")
    d = await state.get_data(); cur = d["chk_cur"]; amt = d["chk_amt"]
    code = ''.join(random.choice(string.ascii_uppercase + string.digits) for _ in range(8))
    db_exec("INSERT INTO checks (check_id, amount, currency, activations, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)", (code, amt, cur, acts, m.from_user.id, datetime.now().isoformat()))
    await m.answer(f"✅ Чек создан!\n\nКод: {code}\nНоминал: {amt:.2f} {cur.upper()}\nАктиваций: {acts}", reply_markup=get_main_kb(m.from_user.id))
    await state.set_state(Form.main)

@dp.callback_query(F.data == "admin_set_banner")
async def admin_set_banner(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    await state.set_state(Form.adm_banner)
    await safe_edit(cb.message, "🖼 Видео-баннер\n\nОтправьте видео.", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_panel")).as_markup())
    await cb.answer()

@dp.message(Form.adm_banner, F.video)
async def admin_save_banner(m: types.Message, state: FSMContext):
    if m.from_user.id != ADMIN_ID: return
    set_set("banner_video_id", m.video.file_id)
    await m.answer("✅ Баннер установлен!", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)

@dp.callback_query(F.data == "admin_subs")
async def admin_subs_menu(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    await safe_edit(cb.message, "📺 Подписки\n\n⚠️ Бот должен быть админом!", get_subs_kb()); await cb.answer()

@dp.callback_query(F.data == "admin_add_channel")
async def admin_add_channel(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    await state.set_state(Form.adm_ch)
    await safe_edit(cb.message, "➕ Отправьте @username канала:", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_subs")).as_markup())
    await cb.answer()

@dp.message(Form.adm_ch)
async def admin_add_ch(m: types.Message, state: FSMContext):
    if m.from_user.id != ADMIN_ID: return
    try:
        chat = await bot.get_chat(m.text.strip()); bm = await bot.get_chat_member(chat.id, bot.id)
        if bm.status not in ["administrator", "creator"]: return await m.answer("❌ Бот не админ в канале!")
        link = chat.invite_link or f"https://t.me/{chat.username}" if chat.username else "Нет ссылки"
        add_ch(str(chat.id), link, chat.title)
        await m.answer(f"✅ Канал {chat.title} добавлен!", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)
    except Exception as e: await m.answer(f"❌ Ошибка: {e}")

@dp.callback_query(F.data.startswith("admin_del_channel:"))
async def admin_del_ch(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    del_ch(cb.data.split(":")[1]); await safe_edit(cb.message, "✅ Канал удален.", get_subs_kb()); await cb.answer()

@dp.callback_query(F.data == "admin_broadcast")
async def admin_bc_start(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    await state.set_state(Form.adm_bc)
    await safe_edit(cb.message, "📢 Рассылка\n\nОтправьте сообщение:", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_panel")).as_markup())
    await cb.answer()

@dp.message(Form.adm_bc)
async def admin_bc(m: types.Message, state: FSMContext):
    if m.from_user.id != ADMIN_ID: return
    users = get_users(); s, f = 0, 0; await m.answer(f"⏳ Рассылка на {len(users)}...")
    for u in users:
        try: await m.copy_to(u[0]); s += 1; await asyncio.sleep(0.05)
        except: f += 1
    await m.answer(f"✅ Готово!\nУспешно: {s}\nОшибок: {f}", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)

@dp.callback_query(F.data == "admin_download_db")
async def admin_down_db(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    if os.path.exists(DB_FILE): await cb.message.answer_document(FSInputFile(DB_FILE, filename=DB_FILE), caption="💾 БД")
    await cb.answer()

@dp.callback_query(F.data == "admin_upload_db")
async def admin_up_db(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    await state.set_state(Form.adm_db)
    await safe_edit(cb.message, f"📤 Отправьте файл {DB_FILE}:", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_panel")).as_markup())
    await cb.answer()

@dp.message(Form.adm_db, F.document)
async def admin_up_db_proc(m: types.Message, state: FSMContext):
    if m.from_user.id != ADMIN_ID: return
    if m.document.file_name != DB_FILE: return await m.answer(f"❌ Ожидается {DB_FILE}")
    file = await bot.get_file(m.document.file_id); await bot.download_file(file.file_path, DB_FILE)
    await m.answer("✅ БД восстановлена!", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)

@dp.callback_query(F.data.startswith("admin_users_list:"))
async def admin_users_list(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    page = int(cb.data.split(":")[1]); users = get_users()
    b = InlineKeyboardBuilder()
    for u in users[(page*10):(page*10)+10]:
        st = "🔴" if u[7] else ("👑" if u[6] == "admin" else "🛡" if u[6] == "moder" else "👤")
        b.row(InlineKeyboardButton(text=f"{st} @{u[1] or 'None'} | {u[5]:.0f}₽", callback_data=f"admin_user_info:{u[0]}"))
    nav = InlineKeyboardBuilder()
    if page > 0: nav.button(text="⬅️ Назад", callback_data=f"admin_users_list:{page-1}")
    if (page+1)*10 < len(users): nav.button(text="Вперед ➡️", callback_data=f"admin_users_list:{page+1}")
    nav.row(InlineKeyboardButton(text="⬅️ В админку", callback_data="admin_panel")); b.attach(nav)
    await safe_edit(cb.message, f"👥 Пользователи (Стр. {page+1})\nВсего: {len(users)}", b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("admin_user_info:"))
async def admin_user_info(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    u_id = int(cb.data.split(":")[1]); u = get_user(u_id)
    dc = db_exec("SELECT COUNT(*) FROM deals WHERE buyer_id = ? OR seller_id = ?", (u_id, u_id), f_one=True)[0]
    rt = "👑 Админ" if u["role"] == "admin" else "🛡 Модер" if u["role"] == "moder" else "👤 Юзер"
    bt = "🔴 Заблокирован" if u["is_blocked"] else "🟢 Активен"
    text = (
        f"👤 Инфо\n\n🆔 ID: {u['user_id']}\n🌐 @{u['username'] or 'Нет'}\n"
        f"💲 USDT: {u['usdt']:.2f}\n💎 GRAM: {u['gram']:.2f}\n"
        f"⭐️ Stars: {u['stars']:.2f}\n₽ RUB: {u['rub']:.2f}\n"
        f"📊 Сделок: {dc}\n🛡 Роль: {rt}\n📝 Статус: {bt}"
    )
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="💸 Изменить баланс", callback_data=f"admin_edit_balance:{u_id}"))
    b.row(InlineKeyboardButton(text="📦 Сделки юзера", callback_data=f"admin_user_deals:{u_id}:0"))
    if u["role"] != "admin":
        b.row(InlineKeyboardButton(text="👑 Сделать админом", callback_data=f"admin_set_role:{u_id}:admin"))
        if u["role"] == "moder": b.row(InlineKeyboardButton(text="👤 Снять модера", callback_data=f"admin_set_role:{u_id}:user"))
        else: b.row(InlineKeyboardButton(text="🛡 Сделать модером", callback_data=f"admin_set_role:{u_id}:moder"))
    if u["is_blocked"]: b.row(InlineKeyboardButton(text="🟢 Разблокировать", callback_data=f"admin_block:{u_id}:0"))
    else: b.row(InlineKeyboardButton(text="🔴 Заблокировать", callback_data=f"admin_block:{u_id}:1"))
    b.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_users_list:0"))
    await safe_edit(cb.message, text, b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("admin_user_deals:"))
async def admin_user_deals(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    _, u_id, page = cb.data.split(":"); u_id, page = int(u_id), int(page)
    deals = get_user_deals(u_id)
    if not deals: return await cb.answer("У пользователя нет сделок", show_alert=True)
    b = InlineKeyboardBuilder()
    for d in deals[(page*5):(page*5)+5]:
        b.row(InlineKeyboardButton(text=f"#{d[0]} | {d[5]:.0f}₽ | {d[7]}", callback_data=f"admin_deal_info:{d[0]}"))
    nav = InlineKeyboardBuilder()
    if page > 0: nav.button(text="⬅️", callback_data=f"admin_user_deals:{u_id}:{page-1}")
    if (page+1)*5 < len(deals): nav.button(text="➡️", callback_data=f"admin_user_deals:{u_id}:{page+1}")
    nav.row(InlineKeyboardButton(text="⬅️ К юзеру", callback_data=f"admin_user_info:{u_id}"))
    b.attach(nav)
    await safe_edit(cb.message, f"📦 Сделки юзера {u_id}:", b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("admin_deal_info:"))
async def admin_deal_info(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    code = cb.data.split(":")[1]; d = get_deal(code)
    text = f"📦 Сделка #{code}\n\n🔗 {d['nft_link']}\n📝 {d['description']}\n💰 {d['price']:.2f} {d['currency']}\n📊 {d['status']}\n📅 {d['created_at'][:16]}\n👤 {d['buyer_id']}\n👥 {d['seller_id']}"
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"admin_user_deals:{d['buyer_id']}:0"))
    await safe_edit(cb.message, text, b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("admin_set_role:"))
async def admin_set_role(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return
    _, u_id, role = cb.data.split(":"); update_role(int(u_id), role); await admin_user_info(cb)

@dp.callback_query(F.data.startswith("admin_block:"))
async def admin_block(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return
    _, u_id, b_s = cb.data.split(":"); block_user(int(u_id), int(b_s)); await admin_user_info(cb)

@dp.callback_query(F.data.startswith("admin_edit_balance:"))
async def admin_edit_bal(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID: return
    u_id = int(cb.data.split(":")[1]); await state.update_data(adm_uid=u_id)
    b = InlineKeyboardBuilder().row(
        InlineKeyboardButton(text="₽ RUB", callback_data=f"adm_usr_cur:rub:{u_id}"), InlineKeyboardButton(text="💲 USDT", callback_data=f"adm_usr_cur:usdt:{u_id}")
    ).row(
        InlineKeyboardButton(text="💎 GRAM", callback_data=f"adm_usr_cur:gram:{u_id}"), InlineKeyboardButton(text="⭐️ STARS", callback_data=f"adm_usr_cur:stars:{u_id}")
    ).row(InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"admin_user_info:{u_id}"))
    await state.set_state(Form.adm_user_cur)
    await safe_edit(cb.message, f"💸 Изменение баланса (ID: {u_id})\n\nВыберите валюту:", b.as_markup())
    await cb.answer()

@dp.callback_query(F.data.startswith("adm_usr_cur:"))
async def admin_usr_cur(cb: types.CallbackQuery, state: FSMContext):
    _, cur, u_id = cb.data.split(":")
    await state.update_data(adm_cur=cur); await state.set_state(Form.adm_user_amt)
    await safe_edit(cb.message, f"💸 Валюта: {cur.upper()}\n\nВведите сумму:")
    await cb.answer()

@dp.message(Form.adm_user_amt)
async def admin_usr_amt(m: types.Message, state: FSMContext):
    d = await state.get_data(); u_id = d.get("adm_uid"); cur = d.get("adm_cur")
    try: amt = float(m.text.replace(',', '.'))
    except: return await m.answer("❌ Введите число:")
    update_bal(u_id, amt, cur); u = get_user(u_id)
    await m.answer(f"✅ Зачислено {amt:+.2f} {cur.upper()} юзеру {u_id}.\n\nЕго балансы:\n💲 {u['usdt']:.2f}\n💎 {u['gram']:.2f}\n⭐️ {u['stars']:.2f}\n₽ {u['rub']:.2f}", reply_markup=get_main_kb(m.from_user.id))
    await state.set_state(Form.main)

@dp.callback_query(F.data == "moder_topup")
async def moder_topup(cb: types.CallbackQuery, state: FSMContext):
    u = get_user(cb.from_user.id)
    if u["role"] not in ["moder", "admin"] and cb.from_user.id != ADMIN_ID: return await cb.answer("❌ Нет прав", show_alert=True)
    await state.update_data(adm_uid=cb.from_user.id); 
    b = InlineKeyboardBuilder().row(
        InlineKeyboardButton(text="₽ RUB", callback_data=f"mod_cur:rub"), InlineKeyboardButton(text="💲 USDT", callback_data=f"mod_cur:usdt")
    ).row(
        InlineKeyboardButton(text="💎 GRAM", callback_data=f"mod_cur:gram"), InlineKeyboardButton(text="⭐️ STARS", callback_data=f"mod_cur:stars")
    )
    await state.set_state(Form.moder_cur)
    await safe_edit(cb.message, "🛡 Начисление себе\n\nВыберите валюту:", b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("mod_cur:"))
async def moder_cur(cb: types.CallbackQuery, state: FSMContext):
    cur = cb.data.split(":")[1]; await state.update_data(adm_cur=cur); await state.set_state(Form.adm_amt)
    await safe_edit(cb.message, f"🛡 Начисление себе ({cur.upper()})\n\nВведите сумму:"); await cb.answer()

@dp.message(Form.adm_amt)
async def admin_amt(m: types.Message, state: FSMContext):
    u = get_user(m.from_user.id); d = await state.get_data(); u_id = d.get("adm_uid"); cur = d.get("adm_cur", "rub")
    if u["role"] == "moder" and u_id != m.from_user.id: return await m.answer("❌ Только себе!")
    try: amt = float(m.text.replace(',', '.'))
    except: return await m.answer("❌ Введите число:")
    update_bal(u_id, amt, cur); nb = get_user(u_id)
    await m.answer(f"✅ Зачислено {amt:+.2f} {cur.upper()}.\n\nБалансы:\n💲 {nb['usdt']:.2f}\n💎 {nb['gram']:.2f}\n⭐️ {nb['stars']:.2f}\n₽ {nb['rub']:.2f}", reply_markup=get_main_kb(m.from_user.id)); 
    await state.set_state(Form.main)

@dp.callback_query(F.data == "requisites")
async def reqs(cb: types.CallbackQuery):
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await safe_edit(cb.message, f"📩 Поддержка: @funpayrepleyer", b.as_markup()); await cb.answer()

@dp.callback_query(F.data.in_(["lang"]))
async def stub(cb: types.CallbackQuery): await cb.answer("🛠 В разработке", show_alert=True)

# ================= ВЕБ-СЕРВЕР =================
async def health(request): return web.Response(text="Bot is running")
async def start_web():
    app = web.Application(); app.router.add_get("/", health); app.router.add_get("/health", health)
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 10000))).start()

async def ping():
    url = f"{SELF_URL.rstrip('/')}/health"; await asyncio.sleep(30)
    async with aiohttp.ClientSession() as s:
        while True:
            try:
                async with s.get(url, timeout=10) as r: pass
            except: pass
            await asyncio.sleep(600)

async def main():
    await start_web(); asyncio.create_task(ping())
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())

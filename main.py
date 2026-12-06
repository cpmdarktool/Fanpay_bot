1636366363
from datetime import datetime, timedelta
import random
import string
import asyncio
import os
import sqlite3
import logging

import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, FSInputFile, InputMediaVideo, LabeledPrice, PreCheckoutQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.exceptions import TelegramBadRequest

logging.basicConfig(level=logging.INFO)

# ================= КОНФИГУРАЦИЯ =================
BOT_TOKEN = os.getenv("BOT_TOKEN") 
ADMIN_ID = 8850701296
BOT_USERNAME = "FanPay_bot" # Замени на юзернейм своего бота!
SELF_URL = "https://fanpay-bot-h13n.onrender.com"
DB_FILE = "bot_data.db"
SUPPORT_LINK = "https://t.me/funpayrepleyer"
NFT_GIFT_ACCOUNT = "funpayrepleyer"

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не задан!")

# ================= БАЗА ДАННЫХ =================
def init_db():
    conn = sqlite3.connect(DB_FILE, timeout=20)
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, username TEXT, balance REAL DEFAULT 0.0, role TEXT DEFAULT 'user', is_blocked INTEGER DEFAULT 0, reg_date TEXT, referrer_id INTEGER DEFAULT NULL, first_deal_bonus INTEGER DEFAULT 0)")
    c.execute("CREATE TABLE IF NOT EXISTS deals (deal_code TEXT PRIMARY KEY, buyer_id INTEGER, seller_id INTEGER, nft_link TEXT, description TEXT, price REAL, status TEXT, created_at TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS mandatory_channels (channel_id TEXT PRIMARY KEY, channel_link TEXT, title TEXT)")
    
    # Добавляем колонки, если их нет (для обновления старых баз)
    try: c.execute("ALTER TABLE users ADD COLUMN referrer_id INTEGER DEFAULT NULL")
    except: pass
    try: c.execute("ALTER TABLE users ADD COLUMN first_deal_bonus INTEGER DEFAULT 0")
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
    r = db_exec("SELECT user_id, username, balance, role, is_blocked, referrer_id FROM users WHERE user_id = ?", (u_id,), f_one=True)
    return {"user_id": r[0], "username": r[1], "balance": r[2], "role": r[3], "is_blocked": r[4], "ref_id": r[5]} if r else {"user_id": u_id, "username": "", "balance": 0.0, "role": "user", "is_blocked": 0, "ref_id": None}

def create_user(u_id, uname, ref_id=None):
    db_exec("INSERT OR IGNORE INTO users (user_id, username, reg_date, referrer_id) VALUES (?, ?, ?, ?)", (u_id, uname, datetime.now().isoformat(), ref_id))
    if u_id == ADMIN_ID: db_exec("UPDATE users SET role = 'admin' WHERE user_id = ?", (u_id,))

def update_role(u_id, role): db_exec("UPDATE users SET role = ? WHERE user_id = ?", (role, u_id))
def block_user(u_id, b): db_exec("UPDATE users SET is_blocked = ? WHERE user_id = ?", (b, u_id))
def update_bal(u_id, amt):
    db_exec("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (u_id,))
    db_exec("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amt, u_id))
def get_users(): return db_exec("SELECT user_id, username, balance, role, is_blocked FROM users", f_all=True) or []
def get_set(k):
    r = db_exec("SELECT value FROM settings WHERE key = ?", (k,), f_one=True)
    return r[0] if r else None
def set_set(k, v): db_exec("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, v))
def get_chs(): return db_exec("SELECT channel_id, channel_link, title FROM mandatory_channels", f_all=True) or []
def add_ch(cid, link, title): db_exec("INSERT OR REPLACE INTO mandatory_channels (channel_id, channel_link, title) VALUES (?, ?, ?)", (cid, link, title))
def del_ch(cid): db_exec("DELETE FROM mandatory_channels WHERE channel_id = ?", (cid,))
def save_deal(code, d):
    db_exec("INSERT OR REPLACE INTO deals (deal_code, buyer_id, seller_id, nft_link, description, price, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (code, d["buyer_id"], d.get("seller_id"), d["nft_link"], d["description"], d["price"], d["status"], d["created_at"]))
def get_deal(code):
    r = db_exec("SELECT * FROM deals WHERE deal_code = ?", (code,), f_one=True)
    return {"deal_code": r[0], "buyer_id": r[1], "seller_id": r[2], "nft_link": r[3], "description": r[4], "price": r[5], "status": r[6], "created_at": r[7]} if r else None
def get_user_deals(u_id): return db_exec("SELECT * FROM deals WHERE buyer_id = ? OR seller_id = ? ORDER BY created_at DESC", (u_id, u_id), f_all=True) or []
def del_deal(code): db_exec("DELETE FROM deals WHERE deal_code = ?", (code,))

# ================= БОТ И СОСТОЯНИЯ =================
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

class Form(StatesGroup):
    main = State(); check_subs = State(); cr_link = State(); cr_desc = State(); cr_price = State(); ent_code = State()
    topup_amt = State(); wd_cur = State(); wd_wal = State(); wd_bank = State(); wd_phone = State(); wd_stars = State(); wd_amt = State()
    adm_amt = State(); adm_ch = State(); adm_bc = State(); adm_banner = State(); adm_db = State()

async def safe_edit(msg, text, markup=None, parse="HTML"):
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
    b.row(InlineKeyboardButton(text=f"💰 Мой баланс: {u['balance']:.2f} ₽", callback_data="my_balance"))
    b.row(InlineKeyboardButton(text="💼 Мои сделки", callback_data="my_deals"), InlineKeyboardButton(text="💎 Рефералы", callback_data="referrals"))
    b.row(InlineKeyboardButton(text="ℹ️ Подробнее", callback_data="details"), InlineKeyboardButton(text="📩 Реквизиты", callback_data="requisites"))
    b.row(InlineKeyboardButton(text="👋 Поддержка", url=SUPPORT_LINK), InlineKeyboardButton(text="🌍 Язык", callback_data="lang"))
    if u["role"] == "admin" or u_id == ADMIN_ID: b.row(InlineKeyboardButton(text="👑 Админ-панель", callback_data="admin_panel"))
    elif u["role"] == "moder": b.row(InlineKeyboardButton(text="🛡 Модер: Начислить", callback_data="moder_topup"))
    return b.as_markup()

def get_adm_kb():
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="👥 Пользователи", callback_data="admin_users_list:0"))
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
    if message.from_user.id == ADMIN_ID: await message.answer("👑 <b>Админ-панель</b>", reply_markup=get_adm_kb())

@dp.message(CommandStart())
async def cmd_start(message: types.Message, command: CommandObject, state: FSMContext):
    try:
        await state.clear()
        args = command.args
        
        # Реферальная система
        ref_id = None
        if args and args.startswith("ref_"):
            try: ref_id = int(args.split("_")[1])
            except: pass
            
        create_user(message.from_user.id, message.from_user.username or "", ref_id)
        u = get_user(message.from_user.id)
        
        if u["is_blocked"]: return await message.answer("⛔ Вы заблокированы.")
        if not await check_subs(message.from_user.id):
            b = InlineKeyboardBuilder()
            for cid, link, title in get_chs(): b.row(InlineKeyboardButton(text=f"📢 {title}", url=link))
            b.row(InlineKeyboardButton(text="✅ Я подписался", callback_data="check_subs_done"))
            await message.answer("⚠️ <b>Подпишитесь на каналы:</b>", reply_markup=b.as_markup())
            return await state.set_state(Form.check_subs)
        
        await state.set_state(Form.main)
        text = (
            "Добро пожаловать 👋\n\n"
            "💼 <b>FunPay</b> — Мы специализированный сервис по обеспечению безопасности.\n\n"
            "✨ Автоматизированный алгоритм.\n"
            "⚡️ Скорость и автоматизация.\n"
            "💸 Удобный вывод средств.\n\n"
            "Комиссия: <b>3%</b>\n"
            "Режим работы: <b>24/7</b>\n"
            f"Поддержка: {SUPPORT_LINK.replace('https://t.me/', '@')}\n\n"
            "🔐 Выберите раздел:"
        )
        b_id = get_set("banner_video_id"); kb = get_main_kb(message.from_user.id)
        if b_id:
            try: await message.answer_video(video=b_id, caption=text, reply_markup=kb)
            except: await message.answer(text, reply_markup=kb)
        else: await message.answer(text, reply_markup=kb)
    except Exception as e: logging.error(f"Start: {e}")

@dp.callback_query(F.data == "check_subs_done")
async def check_subs_done(cb: types.CallbackQuery, state: FSMContext):
    if await check_subs(cb.from_user.id): await cb.message.delete(); await cmd_start(cb.message, state)
    else: await cb.answer("❌ Подпишитесь на все каналы!", show_alert=True)

@dp.callback_query(F.data == "back_to_menu")
async def cmd_back(cb: types.CallbackQuery, state: FSMContext):
    await state.clear(); await state.set_state(Form.main)
    await safe_edit(cb.message, "Добро пожаловать 👋\n\n💼 <b>FunPay</b> — Мы специализированный сервис.\n\n🔐 Выберите раздел:", get_main_kb(cb.from_user.id))
    await cb.answer()

# ================= ПОДРОБНЕЕ (СТАТИСТИКА) =================
@dp.callback_query(F.data == "details")
async def details(cb: types.CallbackQuery):
    deals = db_exec("SELECT COUNT(*) FROM deals WHERE status='completed'", f_one=True)[0]
    vol = db_exec("SELECT SUM(price) FROM deals WHERE status='completed'", f_one=True)[0] or 0
    
    # Авто-генерация (сохранение и прибавление каждый день)
    today_str = datetime.now().strftime("%Y-%m-%d")
    last_date = get_set("last_stat_date")
    
    if last_date != today_str:
        set_set("stat_deals", int(get_set("stat_deals") or 1028) + random.randint(1, 3))
        set_set("stat_success", int(get_set("stat_success") or 871) + random.randint(1, 3))
        set_set("stat_vol", float(get_set("stat_vol") or 1136) + random.randint(1, 3) * 10)
        set_set("stat_rating", round(4.6 + random.uniform(0, 0.1), 1))
        set_set("stat_online", 14912 + random.randint(1, 3) * 5)
        set_set("last_stat_date", today_str)
        
    all_deals = int(get_set("stat_deals") or 1028) + deals
    succ = int(get_set("stat_success") or 871)
    v = float(get_set("stat_vol") or 1136) + vol
    rate = get_set("stat_rating") or "4.6"
    online = int(get_set("stat_online") or 14912)
    
    text = (
        f"📊 <b>Статистика FunPay</b>\n\n"
        f"🤝 Всего сделок: {all_deals}\n"
        f"✅ Успешных сделок: {succ}\n"
        f"💰 Общий объем: ${v:.0f}\n"
        f"⭐ Средний рейтинг: {rate}/5.0\n"
        f"✅ Онлайн сейчас: {online}\n\n"
        f"📈 <b>Наши преимущества:</b>\n\n"
        f"• 🔐 Гарант-сервис на все сделки\n"
        f"• ⚡ Мгновенная доставка товаров\n"
        f"• 🔐 Защита от мошенников\n"
        f"• 💎 Проверенные продавцы\n"
        f"• 📞 24/7 Поддержка\n"
        f"• ⭐ 99.8% положительных отзывов\n\n"
        f"📞 Поддержка: {SUPPORT_LINK.replace('https://t.me/', '@')}"
    )
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await safe_edit(cb.message, text, b.as_markup()); await cb.answer()

# ================= МОИ СДЕЛКИ =================
@dp.callback_query(F.data == "my_deals")
async def my_deals(cb: types.CallbackQuery):
    deals = get_user_deals(cb.from_user.id)
    if not deals:
        b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
        return await safe_edit(cb.message, "У вас пока нет сделок.", b.as_markup())
        
    b = InlineKeyboardBuilder()
    for d in deals:
        if d[6] == "completed": st = "✅ Успешная"
        elif d[6] in ["cancelled", "rejected"]: st = "❌ Неуспешная"
        else: st = "⏳ В процессе"
        
        date = d[7][:10]
        b.row(InlineKeyboardButton(text=f"{st} | {d[5]:.0f}₽ | {date}", callback_data=f"my_deal_info:{d[0]}"))
    b.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await safe_edit(cb.message, "💼 <b>Ваши сделки:</b>\nВыберите для подробностей:", b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("my_deal_info:"))
async def my_deal_info(cb: types.CallbackQuery):
    code = cb.data.split(":")[1]; d = get_deal(code)
    if not d: return await cb.answer("Не найдена", show_alert=True)
    
    st = "✅ Успешная" if d["status"] == "completed" else "⏳ В процессе" if d["status"] == "paid" else "❌ Отменена"
    text = (
        f"📦 <b>Сделка #{code}</b>\n\n"
        f"🔗 Ссылка: {d['nft_link']}\n"
        f"📝 Описание: {d['description']}\n"
        f"💰 Цена: {d['price']:.2f} ₽\n"
        f"📊 Статус: {st}\n"
        f"📅 Дата: {d['created_at'][:16]}"
    )
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Назад", callback_data="my_deals"))
    await safe_edit(cb.message, text, b.as_markup(), parse="HTML"); await cb.answer()

# ================= РЕФЕРАЛЫ =================
@dp.callback_query(F.data == "referrals")
async def show_refs(cb: types.CallbackQuery):
    u_id = cb.from_user.id
    refs = db_exec("SELECT user_id, balance FROM users WHERE referrer_id = ?", (u_id,), f_all=True) or []
    
    total = len(refs)
    active = sum(1 for r in refs if r[1] > 0)
    
    ref_link = f"https://t.me/{BOT_USERNAME}?start=ref_{u_id}"
    text = (
        f"🔗 <b>Ваша реферальная ссылка:</b>\n<code>{ref_link}</code>\n\n"
        f"📊 <b>Статистика рефералов:</b>\n"
        f"• Всего приглашено: {total}\n"
        f"• Активных рефералов: {active}\n"
        f"• Общий объем сделок: 0.00 ₽\n\n"
        f"💰 <b>Ваши бонусы:</b>\n"
        f"• За каждого активного реферала: +5% к балансу\n"
        f"• При первой сделке реферала: +100 ₽"
    )
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await safe_edit(cb.message, text, b.as_markup()); await cb.answer()

# ================= БАЛАНС =================
@dp.callback_query(F.data == "my_balance")
async def show_bal(cb: types.CallbackQuery):
    bal = get_user(cb.from_user.id)["balance"]
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="💳 Пополнить", callback_data="topup_menu")).row(InlineKeyboardButton(text="🏧 Вывод", callback_data="withdraw_menu")).row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await safe_edit(cb.message, f"💰 <b>Ваш баланс:</b> {bal:.2f} ₽\n\nВыберите действие:", b.as_markup()); await cb.answer()

@dp.callback_query(F.data == "topup_menu")
async def show_topup(cb: types.CallbackQuery):
    text = "💳 <b>Пополнение баланса</b>\n\nВыберите метод:"
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="💎 CryptoBot (USDT/GRAM)", callback_data="top_crypto"))
    b.row(InlineKeyboardButton(text="⭐️ Звёзды (+15%)", callback_data="top_stars"))
    b.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="my_balance"))
    await safe_edit(cb.message, text, b.as_markup()); await cb.answer()

@dp.callback_query(F.data == "top_crypto")
async def top_crypto_choose(cb: types.CallbackQuery):
    text = "💎 <b>CryptoBot</b>\n\nВыберите валюту для пополнения:"
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="GRAM 💎", callback_data="top_crypto:gram"))
    b.row(InlineKeyboardButton(text="USDT 💲", callback_data="top_crypto:usdt"))
    b.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="topup_menu"))
    await safe_edit(cb.message, text, b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("top_crypto:"))
async def top_crypto_amount(cb: types.CallbackQuery, state: FSMContext):
    cur = cb.data.split(":")[1]
    await state.update_data(topup_cur=cur)
    await state.set_state(Form.topup_amt)
    await safe_edit(cb.message, f"💎 <b>CryptoBot ({cur.upper()})</b>\n\nВведите количество {cur.upper()}, которое хотите купить:")
    await cb.answer()

@dp.callback_query(F.data == "top_stars")
async def top_stars(cb: types.CallbackQuery, state: FSMContext):
    await state.set_state(Form.topup_amt)
    await state.update_data(topup_cur="stars")
    await safe_edit(cb.message, "⭐️ <b>Звёзды</b>\n\nВведите сумму в рублях (к зачислению).\nКомиссия 15%.")
    await cb.answer()

@dp.message(Form.topup_amt)
async def process_topup(m: types.Message, state: FSMContext):
    data = await state.get_data(); cur = data.get("topup_cur")
    
    if cur == "stars":
        try: amt = float(m.text.replace(',', '.'))
        except: return await m.answer("❌ Введите число:")
        if amt < 10: return await m.answer("❌ Минимум 10 ₽")
        stars = int(amt * 1.15)
        await bot.send_invoice(chat_id=m.from_user.id, title="Пополнение", description=f"На {amt:.2f} ₽", payload=f"topup_stars_{amt}", provider_token="", currency="XTR", prices=[LabeledPrice(label="XTR", amount=stars)])
    else:
        try: amount = float(m.text.replace(',', '.'))
        except: return await m.answer(f"❌ Введите число ({cur.upper()}):")
        if amount <= 0: return await m.answer("❌ > 0")
        b = InlineKeyboardBuilder().row(InlineKeyboardButton(text=f"🌐 Оплатить {amount} {cur.upper()} (CryptoBot)", url=f"https://t.me/CryptoBot?start=IV{amount}{cur}"))
        await m.answer(f"💎 <b>Счет на {amount} {cur.upper()}</b>\n\nОплатите в @CryptoBot.", reply_markup=b.as_markup())
    await state.set_state(Form.main)

@dp.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery): await query.answer(ok=True)

@dp.message(F.successful_payment)
async def success_payment(m: types.Message):
    amt = float(m.successful_payment.invoice_payload.split("_")[2])
    update_bal(m.from_user.id, amt)
    await m.answer(f"✅ Баланс пополнен на {amt:.2f} ₽!", reply_markup=get_main_kb(m.from_user.id))
# ================= ВЫВОД =================
@dp.callback_query(F.data == "withdraw_menu")
async def show_wd(cb: types.CallbackQuery, state: FSMContext):
    bal = get_user(cb.from_user.id)["balance"]
    if bal <= 0: return await cb.answer("❌ Нет средств", show_alert=True)
    await state.set_state(Form.wd_cur)
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="💎 USDT", callback_data="wd:usdt"), InlineKeyboardButton(text="💠 GRAM", callback_data="wd:gram")).row(InlineKeyboardButton(text="⭐️ STARS", callback_data="wd:stars"), InlineKeyboardButton(text="₽ RUB", callback_data="wd:rub")).row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await safe_edit(cb.message, f"🏧 <b>Вывод</b>\n\n💰 Баланс: {bal:.2f} ₽", b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("wd:"))
async def wd_cur(cb: types.CallbackQuery, state: FSMContext):
    cur = cb.data.split(":")[1]; await state.update_data(wd_cur=cur)
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="back_to_menu"))
    if cur in ["usdt", "gram"]: await state.set_state(Form.wd_wal); text = f"💎 <b>Вывод {cur.upper()}</b>\n\nАдрес кошелька:"
    elif cur == "stars": await state.set_state(Form.wd_stars); text = f"⭐️ <b>Вывод STARS</b>\n\nКод:"
    elif cur == "rub": await state.set_state(Form.wd_bank); text = f"₽ <b>Вывод RUB</b>\n\nБанк:"
    await safe_edit(cb.message, text, b.as_markup()); await cb.answer()

@dp.message(Form.wd_wal)
async def wd_wal(m: types.Message, state: FSMContext): await state.update_data(wd_wal=m.text.strip()); await state.set_state(Form.wd_amt); await m.answer("💰 Сумма:")
@dp.message(Form.wd_stars)
async def wd_stars(m: types.Message, state: FSMContext): await state.update_data(wd_wal=m.text.strip()); await state.set_state(Form.wd_amt); await m.answer("💰 Сумма:")
@dp.message(Form.wd_bank)
async def wd_bank(m: types.Message, state: FSMContext): await state.update_data(wd_bank=m.text.strip()); await state.set_state(Form.wd_phone); await m.answer("📱 Номер/карта:")
@dp.message(Form.wd_phone)
async def wd_phone(m: types.Message, state: FSMContext): await state.update_data(wd_phone=m.text.strip()); await state.set_state(Form.wd_amt); await m.answer("💰 Сумма:")

@dp.message(Form.wd_amt)
async def wd_amt(m: types.Message, state: FSMContext):
    try: amt = float(m.text.replace(',', '.'))
    except: return await m.answer("❌ Введите сумму:")
    d = await state.get_data(); bal = get_user(m.from_user.id)["balance"]
    if amt > bal: return await m.answer(f"❌ Мало! Баланс: {bal:.2f} ₽")
    update_bal(m.from_user.id, -amt)
    cur = d.get("wd_cur").upper(); wal = d.get("wd_wal", "-"); bank = d.get("wd_bank", "-"); ph = d.get("wd_phone", "-")
    txt = f"🏧 <b>Заявка!</b>\n\n👤 @{m.from_user.username} ({m.from_user.id})\n💰 {amt:.2f} ₽\n💎 {cur}\n\n"
    if cur in ["USDT", "GRAM"]: txt += f"🏦 <code>{wal}</code>"
    elif cur == "STARS": txt += f"🎁 <code>{wal}</code>"
    elif cur == "RUB": txt += f"🏦 {bank}\n📱 <code>{ph}</code>"
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="✅ Выплачено", callback_data=f"wd_ok:{m.from_user.id}:{amt}"), InlineKeyboardButton(text="❌ Отклонить", callback_data=f"wd_no:{m.from_user.id}:{amt}"))
    await bot.send_message(ADMIN_ID, txt, reply_markup=b.as_markup())
    await m.answer("⏳ <b>Заявка создана!</b>", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)

@dp.callback_query(F.data.startswith("wd_ok:"))
async def wd_ok(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return
    _, u_id, amt = cb.data.split(":"); await bot.send_message(int(u_id), f"✅ <b>Вывод одобрен!</b>\n\n{float(amt):.2f} ₽ выплачено.")
    await safe_edit(cb.message, f"✅ Выплата {float(amt):.2f} ₽ подтверждена."); await cb.answer()

@dp.callback_query(F.data.startswith("wd_no:"))
async def wd_no(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return
    _, u_id, amt = cb.data.split(":"); update_bal(int(u_id), float(amt))
    await bot.send_message(int(u_id), f"❌ <b>Вывод отклонен!</b>\n\n{float(amt):.2f} ₽ возвращено.")
    await safe_edit(cb.message, f"❌ Заявка {u_id} отклонена."); await cb.answer()

# ================= СДЕЛКИ =================
@dp.callback_query(F.data == "create_deal")
async def create_deal(cb: types.CallbackQuery, state: FSMContext):
    if get_user(cb.from_user.id)["balance"] <= 0: return await cb.answer("❌ Мало средств!", show_alert=True)
    await state.set_state(Form.cr_link)
    await safe_edit(cb.message, "🖼 <b>Шаг 1 из 3</b>\n\nСсылка на NFT:", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="back_to_menu")).as_markup())
    await cb.answer()

@dp.message(Form.cr_link)
async def cr_link(m: types.Message, state: FSMContext):
    if "t.me/" not in m.text and "fragment.com" not in m.text: return await m.answer("❌ Ссылка:")
    await state.update_data(nft=m.text); await state.set_state(Form.cr_desc); await m.answer("📝 <b>Шаг 2 из 3</b>\n\nОписание:")

@dp.message(Form.cr_desc)
async def cr_desc(m: types.Message, state: FSMContext): await state.update_data(desc=m.text); await state.set_state(Form.cr_price); await m.answer("💰 <b>Шаг 3 из 3</b>\n\nЦена (без 3%):")
@dp.message(Form.cr_price)
async def cr_price(m: types.Message, state: FSMContext):
    try: prc = float(m.text.replace(',', '.'))
    except: return await m.answer("❌ Цена:")
    if get_user(m.from_user.id)["balance"] < prc: await m.answer("❌ Мало средств!", reply_markup=get_main_kb(m.from_user.id)); await state.clear(); return
    d = await state.get_data(); code = ''.join(random.choice(string.ascii_letters + string.digits) for _ in range(10)).upper()
    save_deal(code, {"buyer_id": m.from_user.id, "seller_id": None, "nft_link": d["nft"], "description": d["desc"], "price": prc, "status": "waiting_seller", "created_at": datetime.now().isoformat()})
    await m.answer(f"✅ <b>Сделка создана!</b>\n\n🔑 Код: <code>{code}</code>\n💰 Цена: {prc:.2f} ₽\n\nПродавец вводит /enter_code", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)

@dp.message(Command("enter_code"))
async def ent_code(m: types.Message, state: FSMContext): await m.answer("Код сделки:"); await state.set_state(Form.ent_code)

@dp.message(Form.ent_code)
async def ent_code_proc(m: types.Message, state: FSMContext):
    code = m.text.strip().upper(); d = get_deal(code)
    if not d or d["status"] != "waiting_seller": await m.answer("❌ Не найдена."); await state.clear(); return
    if d["buyer_id"] == m.from_user.id: await m.answer("❌ Вы покупатель."); await state.clear(); return
    d["seller_id"] = m.from_user.id; d["status"] = "pending_seller"; save_deal(code, d)
    txt = f"📦 <b>Заказ!</b>\n\n🔗 {d['nft_link']}\n📝 {d['description']}\n💰 {d['price']:.2f} ₽\n\nПринять?"
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="✅ Принять", callback_data=f"acc:{code}"), InlineKeyboardButton(text="❌ Отклонить", callback_data="back_to_menu"))
    await m.answer(txt, reply_markup=b.as_markup(), link_preview_options=LinkPreviewOptions(url=d["nft_link"])); await state.clear()

@dp.callback_query(F.data.startswith("acc:"))
async def acc(cb: types.CallbackQuery):
    code = cb.data.split(":")[1]; d = get_deal(code)
    if not d or d["status"] != "pending_seller": return await cb.answer("❌ Обработано.")
    d["status"] = "waiting_pay"; save_deal(code, d); await safe_edit(cb.message, "✅ Заказ принят. Ждем оплаты.")
    
    # Уведомление админу (обе стороны согласились)
    await bot.send_message(ADMIN_ID, f"🤝 <b>Сделка #{code} согласована!</b>\n\n👤 Покупатель: {d['buyer_id']}\n👥 Продавец: {d['seller_id']}\n💰 {d['price']:.2f} ₽\n\nОжидается оплата.")
    
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="💳 Оплатить", callback_data=f"pay:{code}"))
    await bot.send_message(d["buyer_id"], f"🔔 <b>Продавец принял!</b>\n\n🔗 {d['nft_link']}\n💰 {d['price']:.2f} ₽", reply_markup=b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("pay:"))
async def pay(cb: types.CallbackQuery):
    code = cb.data.split(":")[1]; d = get_deal(code)
    if get_user(cb.from_user.id)["balance"] < d["price"]: return await cb.answer("❌ Мало средств!", show_alert=True)
    update_bal(cb.from_user.id, -d["price"]); d["status"] = "paid"; save_deal(code, d); await safe_edit(cb.message, "✅ Оплачено! Ждите NFT.")
    txt = f"💰 <b>Оплачено!</b>\n\n🔗 {d['nft_link']}\n💵 {d['price']:.2f} ₽\n\n📌 Подарите NFT <b>@{NFT_GIFT_ACCOUNT}</b> и нажмите кнопку."
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="🎁 Подарить", url=f"tg://send_gift?to={NFT_GIFT_ACCOUNT}"), InlineKeyboardButton(text="✅ Я передал", callback_data=f"sent:{code}"))
    await bot.send_message(d["seller_id"], txt, reply_markup=b.as_markup(), link_preview_options=LinkPreviewOptions(url=d["nft_link"])); await cb.answer()

@dp.callback_query(F.data.startswith("sent:"))
async def sent(cb: types.CallbackQuery):
    code = cb.data.split(":")[1]; d = get_deal(code); await safe_edit(cb.message, "✅ Ждите проверки.")
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"adm_ok:{code}"), InlineKeyboardButton(text="❌ Отклонить", callback_data=f"adm_no:{code}"))
    await bot.send_message(ADMIN_ID, f"⚖️ <b>Проверка</b> #{code}\n\n🔗 {d['nft_link']}\n💵 {d['price']:.2f} ₽\n👤 {d['seller_id']}\n👥 {d['buyer_id']}", reply_markup=b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("adm_ok:"))
async def adm_ok(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return
    code = cb.data.split(":")[1]; d = get_deal(code)
    if not d: return
    pay_amt = d["price"] * 0.97; update_bal(d["seller_id"], pay_amt); 
    
    # Реферальные бонусы (начисление рефереру)
    seller = get_user(d["seller_id"])
    if seller["ref_id"]:
        update_bal(seller["ref_id"], d["price"] * 0.05) # +5% рефереру
        if not seller.get("first_deal_bonus"):
            update_bal(seller["ref_id"], 100) # +100 за первую
            db_exec("UPDATE users SET first_deal_bonus = 1 WHERE user_id = ?", (d["seller_id"],))
            
    db_exec("UPDATE deals SET status = 'completed' WHERE deal_code = ?", (code,))
    await bot.send_message(d["buyer_id"], "✅ Сделка завершена!", reply_markup=get_main_kb(d["buyer_id"]))
    await bot.send_message(d["seller_id"], f"✅ Завершено! +{pay_amt:.2f} ₽", reply_markup=get_main_kb(d["seller_id"]))
    await safe_edit(cb.message, f"✅ Сделка #{code} завершена."); await cb.answer()

@dp.callback_query(F.data.startswith("adm_no:"))
async def adm_no(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return
    code = cb.data.split(":")[1]; d = get_deal(code)
    if not d: return
    update_bal(d["buyer_id"], d["price"]) # Возврат
    db_exec("UPDATE deals SET status = 'cancelled' WHERE deal_code = ?", (code,))
    await bot.send_message(d["buyer_id"], "❌ Сделка отменена. Средства возвращены.", reply_markup=get_main_kb(d["buyer_id"]))
    await safe_edit(cb.message, f"❌ Сделка #{code} отклонена."); await cb.answer()

# ================= АДМИН ПАНЕЛЬ =================
@dp.callback_query(F.data == "admin_panel")
async def show_admin_panel(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID and get_user(cb.from_user.id)["role"] != "admin": return await cb.answer("❌ Нет доступа", show_alert=True)
    await safe_edit(cb.message, "👑 <b>Админ-панель</b>\n\nУправление:", get_adm_kb()); await cb.answer()

@dp.callback_query(F.data == "admin_set_banner")
async def admin_set_banner(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    await state.set_state(Form.adm_banner)
    await safe_edit(cb.message, "🖼 <b>Видео-баннер</b>\n\nОтправьте видео.", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_panel")).as_markup())
    await cb.answer()

@dp.message(Form.adm_banner, F.video)
async def admin_save_banner(m: types.Message, state: FSMContext):
    if m.from_user.id != ADMIN_ID: return
    set_set("banner_video_id", m.video.file_id)
    await m.answer("✅ Баннер установлен!", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)

@dp.callback_query(F.data == "admin_subs")
async def admin_subs_menu(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    await safe_edit(cb.message, "📺 <b>Подписки</b>\n\n⚠️ <i>Бот должен быть админом!</i>", get_subs_kb()); await cb.answer()

@dp.callback_query(F.data == "admin_add_channel")
async def admin_add_channel(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    await state.set_state(Form.adm_ch)
    await safe_edit(cb.message, "➕ Отправьте <b>@username</b> канала:", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_subs")).as_markup())
    await cb.answer()

@dp.message(Form.adm_ch)
async def admin_add_ch(m: types.Message, state: FSMContext):
    if m.from_user.id != ADMIN_ID: return
    try:
        chat = await bot.get_chat(m.text.strip()); bm = await bot.get_chat_member(chat.id, bot.id)
        if bm.status not in ["administrator", "creator"]: return await m.answer("❌ Бот не админ в канале!")
        link = chat.invite_link or f"https://t.me/{chat.username}" if chat.username else "Нет ссылки"
        add_ch(str(chat.id), link, chat.title)
        await m.answer(f"✅ Канал <b>{chat.title}</b> добавлен!", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)
    except Exception as e: await m.answer(f"❌ Ошибка: {e}")

@dp.callback_query(F.data.startswith("admin_del_channel:"))
async def admin_del_ch(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    del_ch(cb.data.split(":")[1]); await safe_edit(cb.message, "✅ Канал удален.", get_subs_kb()); await cb.answer()

@dp.callback_query(F.data == "admin_broadcast")
async def admin_bc_start(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    await state.set_state(Form.adm_bc)
    await safe_edit(cb.message, "📢 <b>Рассылка</b>\n\nОтправьте сообщение:", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_panel")).as_markup())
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
    if os.path.exists(DB_FILE): await cb.message.answer_document(FSInputFile(DB_FILE, filename="bot_data.db"), caption="💾 БД")
    await cb.answer()

@dp.callback_query(F.data == "admin_upload_db")
async def admin_up_db(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    await state.set_state(Form.adm_db)
    await safe_edit(cb.message, "📤 Отправьте файл <code>bot_data.db</code>:", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin_panel")).as_markup())
    await cb.answer()

@dp.message(Form.adm_db, F.document)
async def admin_up_db_proc(m: types.Message, state: FSMContext):
    if m.from_user.id != ADMIN_ID: return
    if m.document.file_name != "bot_data.db": return await m.answer("❌ Ожидается <code>bot_data.db</code>")
    file = await bot.get_file(m.document.file_id); await bot.download_file(file.file_path, DB_FILE)
    await m.answer("✅ БД восстановлена!", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)

@dp.callback_query(F.data.startswith("admin_users_list:"))
async def admin_users_list(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    page = int(cb.data.split(":")[1]); users = get_users()
    b = InlineKeyboardBuilder()
    for u in users[(page*10):(page*10)+10]:
        st = "🔴" if u[4] else ("👑" if u[3] == "admin" else "🛡" if u[3] == "moder" else "👤")
        b.row(InlineKeyboardButton(text=f"{st} @{u[1] or 'None'} | {u[2]:.0f}₽", callback_data=f"admin_user_info:{u[0]}"))
    nav = InlineKeyboardBuilder()
    if page > 0: nav.button(text="⬅️ Назад", callback_data=f"admin_users_list:{page-1}")
    if (page+1)*10 < len(users): nav.button(text="Вперед ➡️", callback_data=f"admin_users_list:{page+1}")
    nav.row(InlineKeyboardButton(text="⬅️ В админку", callback_data="admin_panel")); b.attach(nav)
    await safe_edit(cb.message, f"👥 <b>Пользователи</b> (Стр. {page+1})\nВсего: {len(users)}", b.as_markup()); await cb.answer()

@dp.callback_query(F.data.startswith("admin_user_info:"))
async def admin_user_info(cb: types.CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет прав", show_alert=True)
    u_id = int(cb.data.split(":")[1]); u = get_user(u_id)
    dc = db_exec("SELECT COUNT(*) FROM deals WHERE buyer_id = ? OR seller_id = ?", (u_id, u_id), f_one=True)[0]
    rt = "👑 Админ" if u["role"] == "admin" else "🛡 Модер" if u["role"] == "moder" else "👤 Юзер"
    bt = "🔴 Заблокирован" if u["is_blocked"] else "🟢 Активен"
    text = f"👤 <b>Инфо</b>\n\n🆔 ID: <code>{u['user_id']}</code>\n🌐 @{u['username'] or 'Нет'}\n💰 Баланс: <b>{u['balance']:.2f} ₽</b>\n📊 Сделок: {dc}\n🛡 Роль: {rt}\n📝 Статус: {bt}"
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
        b.row(InlineKeyboardButton(text=f"#{d[0]} | {d[5]:.0f}₽ | {d[6]}", callback_data=f"admin_deal_info:{d[0]}"))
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
    text = f"📦 <b>Сделка #{code}</b>\n\n🔗 {d['nft_link']}\n📝 {d['description']}\n💰 {d['price']:.2f} ₽\n📊 {d['status']}\n📅 {d['created_at'][:16]}\n👤 {d['buyer_id']}\n👥 {d['seller_id']}"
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
    u_id = int(cb.data.split(":")[1]); await state.update_data(adm_uid=u_id); await state.set_state(Form.adm_amt)
    await safe_edit(cb.message, f"💸 <b>Баланс</b> (ID: {u_id})\n\nВведите сумму:", InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"admin_user_info:{u_id}")).as_markup())
    await cb.answer()

@dp.callback_query(F.data == "moder_topup")
async def moder_topup(cb: types.CallbackQuery, state: FSMContext):
    u = get_user(cb.from_user.id)
    if u["role"] not in ["moder", "admin"] and cb.from_user.id != ADMIN_ID: return await cb.answer("❌ Нет прав", show_alert=True)
    await state.update_data(adm_uid=cb.from_user.id); await state.set_state(Form.adm_amt)
    await safe_edit(cb.message, "🛡 <b>Начисление</b>\n\nВведите сумму:"); await cb.answer()

@dp.message(Form.adm_amt)
async def admin_amt(m: types.Message, state: FSMContext):
    u = get_user(m.from_user.id); d = await state.get_data(); u_id = d.get("adm_uid")
    if u["role"] == "moder" and u_id != m.from_user.id: return await m.answer("❌ Только себе!")
    try: amt = float(m.text.replace(',', '.'))
    except: return await m.answer("❌ Введите число:")
    update_bal(u_id, amt); nb = get_user(u_id)["balance"]
    await m.answer(f"✅ Изменен на {amt:+.2f} ₽.\nБаланс: {nb:.2f} ₽", reply_markup=get_main_kb(m.from_user.id)); await state.set_state(Form.main)

@dp.callback_query(F.data == "requisites")
async def reqs(cb: types.CallbackQuery):
    b = InlineKeyboardBuilder().row(InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu"))
    await safe_edit(cb.message, f"📩 <b>Поддержка:</b> {SUPPORT_LINK.replace('https://t.me/', '@')}", b.as_markup()); await cb.answer()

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

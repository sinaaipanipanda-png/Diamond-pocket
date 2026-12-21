# -*- coding: utf-8 -*-
"""
Diamond Pocket - Bale bot for Pydroid 3
Library: python-bale-bot 2.5.0
Install: pip install python-bale-bot==2.5.0

Important:
- Add the bot as an administrator in @diamond_pocket with permission to manage members,
  otherwise forced-membership verification may not work.
- Set BOT_TOKEN in the environment (Render) or paste it into the fallback value below (Pydroid).
- SQLite data is stored in diamond_pocket.db beside this file.
"""

import asyncio
import os
import sqlite3
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo

import bale

# -------------------- CONFIG --------------------
BOT_TOKEN = os.getenv("BOT_TOKEN", "PASTE_YOUR_BALE_BOT_TOKEN_HERE").strip()
ADMIN_IDS = {696006270}

CHANNEL_USERNAME = "@diamond_pocket"
CHANNEL_LINK = "https://ble.ir/diamond_pocket"
SUPPORT_USERNAME = "@Msat381"

MIN_WITHDRAW = 3000
MAX_DAILY_WITHDRAW_REQUESTS = 5
DB_NAME = "diamond_pocket.db"
TIMEZONE = ZoneInfo("Asia/Tehran")

# -------------------- BOT + DATABASE --------------------
bot = bale.Bot(token=BOT_TOKEN)
db = sqlite3.connect(DB_NAME, check_same_thread=False)
db.row_factory = sqlite3.Row
db.execute("PRAGMA journal_mode=WAL")


def init_db():
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        first_name TEXT,
        username TEXT,
        balance INTEGER NOT NULL DEFAULT 0,
        total_earned INTEGER NOT NULL DEFAULT 0,
        joined_at TEXT
    );
    CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        reward INTEGER NOT NULL,
        task_type TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS submissions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        task_id INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT,
        reviewed_at TEXT,
        UNIQUE(user_id, task_id)
    );
    CREATE TABLE IF NOT EXISTS withdrawals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tracking_code TEXT UNIQUE NOT NULL,
        user_id INTEGER NOT NULL,
        amount INTEGER NOT NULL,
        destination TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT,
        reviewed_at TEXT
    );
    CREATE TABLE IF NOT EXISTS ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        amount INTEGER NOT NULL,
        kind TEXT NOT NULL,
        note TEXT,
        created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS blocked_users (
        user_id INTEGER PRIMARY KEY,
        blocked_at TEXT,
        blocked_by INTEGER
    );
    CREATE TABLE IF NOT EXISTS bot_settings (
        setting_key TEXT PRIMARY KEY,
        setting_value TEXT NOT NULL
    );
    """)
    db.execute("INSERT OR IGNORE INTO bot_settings(setting_key, setting_value) VALUES('bot_enabled','1')")
    db.commit()


def now():
    return datetime.now(TIMEZONE)


def stamp():
    return now().strftime("%Y/%m/%d %H:%M:%S")


def today_key():
    return now().strftime("%Y-%m-%d")


def money(value):
    return f"{int(value):,}"


def user_name(user):
    return (getattr(user, "first_name", None) or "کاربر").strip()


def user_username(user):
    return getattr(user, "username", None) or "ندارد"


def get_user(user_id):
    return db.execute("SELECT * FROM users WHERE user_id=?", (int(user_id),)).fetchone()


def save_user(user):
    uid = int(user.id)
    db.execute("""
        INSERT INTO users(user_id, first_name, username, joined_at)
        VALUES(?,?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET
          first_name=excluded.first_name, username=excluded.username
    """, (uid, user_name(user), user_username(user), stamp()))
    db.commit()


def is_admin(user_id):
    return int(user_id) in ADMIN_IDS


def is_blocked(user_id):
    return db.execute("SELECT 1 FROM blocked_users WHERE user_id=?", (int(user_id),)).fetchone() is not None


def bot_is_enabled():
    row = db.execute("SELECT setting_value FROM bot_settings WHERE setting_key='bot_enabled'").fetchone()
    return row is None or row[0] == "1"


def set_bot_enabled(enabled):
    db.execute("UPDATE bot_settings SET setting_value=? WHERE setting_key='bot_enabled'", ("1" if enabled else "0",))
    db.commit()


def blocked_message():
    return "حساب شما مسدود است 🚫\n\nدر صورت نیاز به پیگیری، با پشتیبانی در ارتباط باشید: " + SUPPORT_USERNAME


def bot_off_message():
    return "⏸ ربات دایمند پاکت موقتاً خاموش است.\nدکمه‌ها نمایش داده می‌شوند، اما تا روشن‌شدن دوباره ربات امکان استفاده از خدمات وجود ندارد. 💎"


def menu_keyboard():
    kb = bale.MenuKeyboardMarkup()
    kb.add(bale.MenuKeyboardButton("🎯 مأموریت‌ها"))
    kb.add(bale.MenuKeyboardButton("👤 حساب کاربری"))
    kb.add(bale.MenuKeyboardButton("💰 برداشت"))
    kb.add(bale.MenuKeyboardButton("☎️ پشتیبانی"))
    return kb


def inline(rows):
    kb = bale.InlineKeyboardMarkup()
    for row_index, buttons in enumerate(rows, start=1):
        for label, data, url in buttons:
            if url:
                kb.add(bale.InlineKeyboardButton(text=label, url=url), row=row_index)
            else:
                kb.add(bale.InlineKeyboardButton(text=label, callback_data=data), row=row_index)
    return kb


async def send_home(chat_id, first_name="دوست عزیز"):
    text = (
        f"💎 *سلام {first_name} عزیز!*\n\n"
        "*به دایمند پاکت خوش اومدی!* 🌟\n\n"
        "اینجا می‌تونی با انجام مأموریت‌های معرفی‌شده پاکت جمع‌آوری کنی، "
        "موجودی خودت رو افزایش بدی و پس از رسیدن به حداقل مبلغ، درخواست برداشت ثبت کنی.\n\n"
        "از منوی زیر بخش موردنظرت رو انتخاب کن. 💰"
    )
    if not bot_is_enabled():
        text += "\n\n" + bot_off_message()
    await bot.send_message(chat_id, text, components=menu_keyboard())


async def check_membership(user_id):
    try:
        member = await bot.get_chat_member(CHANNEL_USERNAME, int(user_id))
        status = str(getattr(member, "status", "")).lower()
        is_member_flag = getattr(member, "is_member", None)
        if is_member_flag is not None:
            return bool(is_member_flag) or status in ("administrator", "creator", "owner")
        return status not in ("left", "kicked", "banned", "none", "")
    except Exception as exc:
        print("Membership check error:", repr(exc))
        return False


async def show_join(chat_id):
    text = (
        "💎 *به دایمند پاکت خوش اومدی!*\n\n"
        "برای استفاده از ربات، ابتدا در کانال رسمی ما عضو شو و سپس روی «عضو شدم ✅» بزن."
    )
    kb = inline([
        [("📢 عضویت در کانال", None, CHANNEL_LINK)],
        [("✅ عضو شدم", "check_join", None)]
    ])
    await bot.send_message(chat_id, text, components=kb)


async def safe_send(chat_id, text, components=None):
    try:
        await bot.send_message(chat_id, text, components=components)
        return True
    except Exception as exc:
        print(f"Send error to {chat_id}:", repr(exc))
        return False


# -------------------- CONVERSATION STATES --------------------
# Each state stores a simple dictionary for the next incoming message.
states = {}


def set_state(user_id, state, **data):
    states[int(user_id)] = {"state": state, **data}


def clear_state(user_id):
    states.pop(int(user_id), None)


# -------------------- USER SCREENS --------------------
async def show_tasks(chat_id, user_id):
    tasks = db.execute("SELECT * FROM tasks WHERE active=1 ORDER BY id DESC").fetchall()
    if not tasks:
        await safe_send(chat_id, "🎯 در حال حاضر مأموریت فعالی وجود نداره. به‌زودی مأموریت‌های جدید اضافه می‌شن.")
        return
    await safe_send(chat_id, "🎯 *فهرست مأموریت‌ها*\nبرای مشاهده توضیحات و ثبت درخواست، یک مأموریت رو انتخاب کن:")
    for task in tasks:
        old = db.execute(
            "SELECT status FROM submissions WHERE user_id=? AND task_id=?",
            (int(user_id), task["id"])
        ).fetchone()
        status_text = ""
        if old:
            status_text = {
                "pending": "\n⏳ وضعیت: در انتظار بررسی",
                "approved": "\n✅ وضعیت: تأیید شده",
                "rejected": "\n❌ وضعیت: رد شده؛ امکان ارسال دوباره وجود دارد"
            }.get(old["status"], "")
        text = (
            f"💎 *{task['title']}*\n"
            f"🎁 جایزه: {money(task['reward'])} تومان\n"
            f"🧩 نوع: {task['task_type']}{status_text}"
        )
        kb = inline([[("مشاهده مأموریت", f"task:{task['id']}", None)]])
        await safe_send(chat_id, text, kb)


async def show_account(chat_id, user_id):
    user = get_user(user_id)
    if not user:
        await safe_send(chat_id, "اطلاعات حساب پیدا نشد. دوباره /start بزن.")
        return
    done = db.execute(
        "SELECT COUNT(*) AS n FROM submissions WHERE user_id=? AND status='approved'",
        (int(user_id),)
    ).fetchone()["n"]
    pending = db.execute(
        "SELECT COUNT(*) AS n FROM submissions WHERE user_id=? AND status='pending'",
        (int(user_id),)
    ).fetchone()["n"]
    uname = user["username"]
    uname_text = f"@{uname}" if uname and uname != "ندارد" else "ثبت نشده"
    text = (
        "👤 *حساب کاربری دایمند پاکت*\n\n"
        f"📝 نام: {user['first_name']}\n"
        f"📌 شناسه عددی: `{user['user_id']}`\n"
        f"🔗 نام کاربری: {uname_text}\n"
        f"💰 موجودی: *{money(user['balance'])} تومان*\n"
        f"🏆 مجموع درآمد تأییدشده: {money(user['total_earned'])} تومان\n"
        f"✅ مأموریت‌های تأییدشده: {done}\n"
        f"⏳ مأموریت‌های در انتظار: {pending}"
    )
    await safe_send(chat_id, text)


async def start_withdrawal(chat_id, user_id):
    user = get_user(user_id)
    if not user or int(user["balance"]) < MIN_WITHDRAW:
        balance = int(user["balance"]) if user else 0
        await safe_send(
            chat_id,
            f"💰 موجودی شما: {money(balance)} تومان\n\n"
            f"حداقل مبلغ برداشت {money(MIN_WITHDRAW)} تومان است."
        )
        return
    pending = db.execute(
        "SELECT COUNT(*) AS n FROM withdrawals WHERE user_id=? AND status='pending'",
        (int(user_id),)
    ).fetchone()["n"]
    if pending:
        await safe_send(chat_id, "⏳ شما یک درخواست برداشت بررسی‌نشده دارید. لطفاً تا مشخص‌شدن نتیجه آن صبر کنید.")
        return
    reserved = db.execute(
        "SELECT COALESCE(SUM(amount),0) AS n FROM withdrawals WHERE user_id=? AND status='pending'",
        (int(user_id),)
    ).fetchone()["n"]
    available = int(user["balance"]) - int(reserved)
    if available < MIN_WITHDRAW:
        await safe_send(chat_id, "موجودی قابل برداشت شما به حداقل مبلغ برداشت نمی‌رسد.")
        return
    set_state(user_id, "withdraw_amount")
    await safe_send(chat_id, f"💰 مبلغ برداشت را به تومان وارد کن.\nحداقل: {money(MIN_WITHDRAW)}\nموجودی قابل برداشت: {money(available)}")


# -------------------- ADMIN PANEL --------------------
async def admin_panel(chat_id):
    status_label = "🟢 روشن" if bot_is_enabled() else "🔴 خاموش"
    toggle_label = "🔴 خاموش کردن ربات" if bot_is_enabled() else "🟢 روشن کردن ربات"
    kb = inline([
        [("➕ افزودن مأموریت", "admin:add_task", None), ("🗑 حذف مأموریت", "admin:delete_task", None)],
        [("📋 فهرست مأموریت‌ها", "admin:list_tasks", None)],
        [("📨 درخواست‌های مأموریت", "admin:submissions", None)],
        [("💳 درخواست‌های برداشت", "admin:withdrawals", None)],
        [("👥 کاربران", "admin:users", None), ("📊 آمار", "admin:stats", None)],
        [("🚫 مسدودسازی کاربر", "admin:block_user", None), ("🔓 رفع مسدودی", "admin:unblock_user", None)],
        [(toggle_label, "admin:toggle_bot", None)],
        [("📢 پیام همگانی", "admin:broadcast", None)]
    ])
    await safe_send(chat_id, f"⚙️ *پنل مدیریت دایمند پاکت*\n\nوضعیت ربات: *{status_label}*\n\nیکی از بخش‌های زیر را انتخاب کن:", kb)


async def admin_task_list(chat_id, active_only=True):
    query = "SELECT * FROM tasks"
    if active_only:
        query += " WHERE active=1"
    query += " ORDER BY id DESC"
    rows = db.execute(query).fetchall()
    if not rows:
        await safe_send(chat_id, "مأموریتی ثبت نشده است.")
        return
    for t in rows:
        kb = inline([[("🗑 حذف این مأموریت", f"admin:del:{t['id']}", None)]])
        await safe_send(
            chat_id,
            f"🧩 *{t['title']}*\n🆔 شناسه: {t['id']}\n🎁 جایزه: {money(t['reward'])} تومان\nنوع: {t['task_type']}\n\n{t['description'][:2500]}",
            kb
        )


async def admin_submissions(chat_id):
    rows = db.execute("""
        SELECT s.*, t.title, t.reward, u.first_name, u.username
        FROM submissions s
        JOIN tasks t ON t.id=s.task_id
        JOIN users u ON u.user_id=s.user_id
        WHERE s.status='pending'
        ORDER BY s.id ASC LIMIT 30
    """).fetchall()
    if not rows:
        await safe_send(chat_id, "📨 درخواست مأموریت در انتظار بررسی وجود ندارد.")
        return
    for r in rows:
        uname = f"@{r['username']}" if r["username"] and r["username"] != "ندارد" else "ثبت نشده"
        text = (
            "📨 *درخواست تأیید مأموریت*\n\n"
            f"👤 کاربر: {r['first_name']}\n"
            f"🆔 شناسه عددی: `{r['user_id']}`\n"
            f"📌 شناسه کاربری: {uname}\n"
            f"🎯 مأموریت: {r['title']}\n"
            f"💰 جایزه: {money(r['reward'])} تومان\n"
            f"⏰ تاریخ: {r['created_at']}\n"
            f"🎟 کد درخواست: {r['id']}"
        )
        kb = inline([[
            ("✅ تأیید", f"review_task:yes:{r['id']}", None),
            ("❌ رد", f"review_task:no:{r['id']}", None)
        ]])
        await safe_send(chat_id, text, kb)


async def admin_withdrawals(chat_id):
    rows = db.execute("""
        SELECT w.*, u.first_name, u.username
        FROM withdrawals w JOIN users u ON u.user_id=w.user_id
        WHERE w.status='pending' ORDER BY w.id ASC LIMIT 30
    """).fetchall()
    if not rows:
        await safe_send(chat_id, "💳 درخواست برداشت در انتظار بررسی وجود ندارد.")
        return
    for r in rows:
        uname = f"@{r['username']}" if r["username"] and r["username"] != "ندارد" else "ثبت نشده"
        text = (
            "📩 *گزارش برداشت جدید*\n\n"
            f"👤 کاربر: {r['user_id']}\n"
            f"💰 مبلغ: {money(r['amount'])} تومان\n"
            f"🎟️ کد پیگیری: {r['tracking_code']}\n"
            f"📌 شناسه کاربری: {uname}\n"
            f"⏰ تاریخ و ساعت: {r['created_at']}\n"
            f"🏦 مقصد: {r['destination']}"
        )
        kb = inline([[
            ("✅ تأیید برداشت", f"review_withdraw:yes:{r['id']}", None),
            ("❌ رد برداشت", f"review_withdraw:no:{r['id']}", None)
        ]])
        await safe_send(chat_id, text, kb)


async def admin_stats(chat_id):
    users = db.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
    tasks = db.execute("SELECT COUNT(*) n FROM tasks WHERE active=1").fetchone()["n"]
    paid = db.execute("SELECT COALESCE(SUM(amount),0) n FROM withdrawals WHERE status='approved'").fetchone()["n"]
    pending_w = db.execute("SELECT COUNT(*) n FROM withdrawals WHERE status='pending'").fetchone()["n"]
    pending_s = db.execute("SELECT COUNT(*) n FROM submissions WHERE status='pending'").fetchone()["n"]
    await safe_send(
        chat_id,
        "📊 *آمار دایمند پاکت*\n\n"
        f"👥 کاربران: {users}\n"
        f"🎯 مأموریت‌های فعال: {tasks}\n"
        f"💸 مجموع برداشت‌های تأییدشده: {money(paid)} تومان\n"
        f"⏳ برداشت‌های در انتظار: {pending_w}\n"
        f"📨 مأموریت‌های در انتظار: {pending_s}"
    )


# -------------------- MESSAGE HANDLER --------------------
@bot.event
async def on_message(message: bale.Message):
    if not message.author:
        return
    user = message.author
    uid = int(user.id)
    text = (message.content or "").strip()
    if not text:
        return

    if not is_admin(uid) and is_blocked(uid):
        await safe_send(message.chat_id, blocked_message())
        return

    save_user(user)

    if text.startswith("/start"):
        clear_state(uid)
        if await check_membership(uid):
            await send_home(message.chat_id, user_name(user))
        else:
            await show_join(message.chat_id)
        return

    if text == "/panel":
        if is_admin(uid):
            clear_state(uid)
            await admin_panel(message.chat_id)
        else:
            await message.reply("⛔ شما دسترسی مدیریت ندارید.")
        return

    if not is_admin(uid) and not bot_is_enabled():
        clear_state(uid)
        await safe_send(message.chat_id, bot_off_message(), menu_keyboard())
        return

    if text == "/cancel":
        clear_state(uid)
        await message.reply("عملیات لغو شد.", components=menu_keyboard())
        return

    # Admin/user wizard states
    st = states.get(uid)
    if st:
        state = st["state"]

        if state in ("block_user", "unblock_user") and is_admin(uid):
            try:
                target_id = int(text.strip())
                if target_id <= 0:
                    raise ValueError
            except ValueError:
                await message.reply("لطفاً شناسه عددی معتبر کاربر را ارسال کن.")
                return
            if target_id in ADMIN_IDS:
                await message.reply("⛔ امکان مسدودسازی مدیر اصلی وجود ندارد.")
                clear_state(uid)
                return
            if state == "block_user":
                db.execute("INSERT OR REPLACE INTO blocked_users(user_id, blocked_at, blocked_by) VALUES(?,?,?)", (target_id, stamp(), uid))
                db.commit()
                clear_state(uid)
                await message.reply(f"🚫 کاربر با شناسه `{target_id}` مسدود شد.")
                await safe_send(target_id, blocked_message())
            else:
                cur = db.execute("DELETE FROM blocked_users WHERE user_id=?", (target_id,))
                db.commit()
                clear_state(uid)
                if cur.rowcount:
                    await message.reply(f"✅ مسدودی کاربر `{target_id}` برداشته شد.")
                    await safe_send(target_id, "✅ حساب شما از حالت مسدودی خارج شد. برای استفاده از ربات /start را بزنید.")
                else:
                    await message.reply("این شناسه در فهرست کاربران مسدودشده نبود.")
            return

        if state == "task_title" and is_admin(uid):
            set_state(uid, "task_description", title=text, description_parts=[])
            await message.reply("📝 توضیحات مأموریت را ارسال کن. می‌توانی چند پیام بفرستی؛ برای پایان، /done را بزن.")
            return

        if state == "task_description" and is_admin(uid):
            if text.lower() == "/done":
                desc = "\n\n".join(st["description_parts"]).strip()
                if not desc:
                    await message.reply("توضیحات خالی است. حداقل یک پیام توضیحی بفرست.")
                    return
                set_state(uid, "task_reward", title=st["title"], description=desc)
                await message.reply("🎁 مبلغ جایزه را فقط به تومان و به‌صورت عدد وارد کن.")
            else:
                st["description_parts"].append(text)
                await message.reply("✅ پیام توضیحات ذخیره شد. پیام بعدی را بفرست یا /done را برای پایان بزن.")
            return

        if state == "task_reward" and is_admin(uid):
            try:
                reward = int(text.replace(",", "").replace("٬", "").replace("،", ""))
                if reward <= 0:
                    raise ValueError
            except ValueError:
                await message.reply("لطفاً مبلغ معتبر و بزرگ‌تر از صفر وارد کن.")
                return
            set_state(uid, "task_type", title=st["title"], description=st["description"], reward=reward)
            kb = inline([
                [("🚀 استارت ربات", "tasktype:start", None), ("📢 عضویت کانال", "tasktype:channel", None)],
                [("👥 دعوت دوستان", "tasktype:invite", None), ("📝 مأموریت دستی", "tasktype:manual", None)],
                [("🌐 سایر", "tasktype:other", None)]
            ])
            await message.reply("نوع مأموریت را انتخاب کن:", components=kb)
            return

        if state == "withdraw_amount":
            try:
                amount = int(text.replace(",", "").replace("٬", "").replace("،", ""))
            except ValueError:
                await message.reply("مبلغ را فقط به‌صورت عدد وارد کن.")
                return
            user_row = get_user(uid)
            if amount < MIN_WITHDRAW:
                await message.reply(f"حداقل مبلغ برداشت {money(MIN_WITHDRAW)} تومان است.")
                return
            if not user_row or amount > int(user_row["balance"]):
                await message.reply("موجودی شما برای این مبلغ کافی نیست.")
                return
            set_state(uid, "withdraw_destination", amount=amount)
            await message.reply("📌 شناسه یا مقصد دریافت وجه را ارسال کن؛ مثلاً @username")
            return

        if state == "withdraw_destination":
            amount = int(st["amount"])
            destination = text[:100]
            user_row = get_user(uid)
            if not user_row or amount > int(user_row["balance"]):
                clear_state(uid)
                await message.reply("موجودی کافی نیست. دوباره از بخش برداشت اقدام کن.")
                return
            today_count = db.execute(
                "SELECT COUNT(*) n FROM withdrawals WHERE substr(created_at,1,10)=?",
                (now().strftime("%Y/%m/%d"),)
            ).fetchone()["n"]
            if today_count >= MAX_DAILY_WITHDRAW_REQUESTS:
                clear_state(uid)
                await message.reply(
                    "⏳ ظرفیت درخواست برداشت امروز تکمیل شده است!\n\n"
                    "امروز ۵ درخواست ثبت شده. لطفاً فردا دوباره تلاش کن تا جزو ۵ نفر اول باشی."
                )
                return
            pending = db.execute(
                "SELECT COUNT(*) n FROM withdrawals WHERE user_id=? AND status='pending'", (uid,)
            ).fetchone()["n"]
            if pending:
                clear_state(uid)
                await message.reply("شما از قبل یک درخواست برداشت در انتظار بررسی دارید.")
                return
            tracking = str(secrets.randbelow(9000000) + 1000000)
            db.execute("""
                INSERT INTO withdrawals(tracking_code,user_id,amount,destination,status,created_at)
                VALUES(?,?,?,?,?,?)
            """, (tracking, uid, amount, destination, "pending", stamp()))
            db.commit()
            clear_state(uid)
            admin_text = (
                "📩 *گزارش برداشت جدید*\n\n"
                f"👤 کاربر: {uid}\n"
                f"💰 مبلغ: {money(amount)} تومان\n"
                f"🎟️ کد پیگیری: {tracking}\n"
                f"📌 شناسه کاربری: @{user_username(user) if user_username(user) != 'ندارد' else 'ثبت نشده'}\n"
                f"⏰ تاریخ و ساعت: {stamp()}\n"
                f"🏦 مقصد: {destination}"
            )
            kb = inline([[
                ("✅ تأیید برداشت", f"review_withdraw:yes:{db.execute('SELECT last_insert_rowid()').fetchone()[0]}", None),
                ("❌ رد برداشت", f"review_withdraw:no:{db.execute('SELECT last_insert_rowid()').fetchone()[0]}", None)
            ]])
            await safe_send(uid, "✅ درخواست برداشت شما ثبت شد و پس از بررسی مدیریت، نتیجه برایت ارسال می‌شود.")
            await safe_send(next(iter(ADMIN_IDS)), admin_text, kb)
            return

        if state == "balance_adjust" and is_admin(uid):
            try:
                delta = int(text.replace(",", "").replace("٬", "").replace("،", ""))
            except ValueError:
                await message.reply("مبلغ معتبر وارد کن؛ مثلاً 5000 یا -2000")
                return
            target_id = int(st["target_id"])
            target = get_user(target_id)
            if not target:
                clear_state(uid)
                await message.reply("کاربر پیدا نشد.")
                return
            if int(target["balance"]) + delta < 0:
                await message.reply("موجودی کاربر با این کاهش منفی می‌شود. مبلغ دیگری وارد کن.")
                return
            db.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (delta, target_id))
            db.execute("INSERT INTO ledger(user_id,amount,kind,note,created_at) VALUES(?,?,?,?,?)",
                       (target_id, delta, "admin_adjustment", "تغییر موجودی توسط مدیریت", stamp()))
            db.commit()
            clear_state(uid)
            await safe_send(target_id, f"💰 موجودی شما توسط مدیریت {'افزایش' if delta >= 0 else 'کاهش'} یافت.\nمیزان تغییر: {money(abs(delta))} تومان")
            await message.reply(f"✅ موجودی کاربر به‌روزرسانی شد. موجودی جدید: {money(int(target['balance']) + delta)} تومان")
            return

        if state == "broadcast" and is_admin(uid):
            clear_state(uid)
            rows = db.execute("SELECT user_id FROM users").fetchall()
            sent = 0
            failed = 0
            await message.reply(f"📢 ارسال پیام همگانی برای {len(rows)} کاربر شروع شد...")
            for row in rows:
                ok = await safe_send(int(row["user_id"]), text)
                if ok:
                    sent += 1
                else:
                    failed += 1
                await asyncio.sleep(0.08)
            await message.reply(f"✅ پیام همگانی تمام شد.\nارسال موفق: {sent}\nناموفق: {failed}")
            return

    # If not joined, keep the user behind the join gate.
    if not await check_membership(uid):
        await show_join(message.chat_id)
        return

    if text == "🎯 مأموریت‌ها":
        await show_tasks(message.chat_id, uid)
    elif text == "👤 حساب کاربری":
        await show_account(message.chat_id, uid)
    elif text == "💰 برداشت":
        await start_withdrawal(message.chat_id, uid)
    elif text == "☎️ پشتیبانی":
        await safe_send(message.chat_id, f"☎️ برای پشتیبانی با آیدی زیر در ارتباط باش:\n{SUPPORT_USERNAME}")
    elif text == "/cancel":
        clear_state(uid)
        await message.reply("عملیات لغو شد.", components=menu_keyboard())


# -------------------- CALLBACK HANDLER --------------------
@bot.event
async def on_callback(callback: bale.CallbackQuery):
    user = callback.from_user
    if not user:
        return
    uid = int(user.id)
    data = callback.data or ""
    chat_id = callback.message.chat_id if callback.message else uid

    if not is_admin(uid) and is_blocked(uid):
        await safe_send(chat_id, blocked_message())
        return

    if not is_admin(uid) and not bot_is_enabled():
        await safe_send(chat_id, bot_off_message(), menu_keyboard())
        return

    if data == "check_join":
        if await check_membership(uid):
            save_user(user)
            await send_home(chat_id, user_name(user))
        else:
            await safe_send(chat_id, "❌ هنوز عضویتت در کانال تأیید نشده. ابتدا عضو شو و دوباره بزن.")
        return

    if data.startswith("task:"):
        if not await check_membership(uid):
            await show_join(chat_id)
            return
        try:
            task_id = int(data.split(":")[1])
        except Exception:
            return
        task = db.execute("SELECT * FROM tasks WHERE id=? AND active=1", (task_id,)).fetchone()
        if not task:
            await safe_send(chat_id, "این مأموریت دیگر فعال نیست.")
            return
        old = db.execute("SELECT status FROM submissions WHERE user_id=? AND task_id=?", (uid, task_id)).fetchone()
        if old and old["status"] == "pending":
            await safe_send(chat_id, "⏳ درخواست شما برای این مأموریت در انتظار بررسی است.")
            return
        if old and old["status"] == "approved":
            await safe_send(chat_id, "✅ جایزه این مأموریت قبلاً برای شما ثبت شده است.")
            return
        text = (
            f"🎯 *{task['title']}*\n\n{task['description']}\n\n"
            f"🎁 جایزه: *{money(task['reward'])} تومان*\n\n"
            "پس از انجام مأموریت، روی دکمه زیر بزن. بررسی به‌صورت دستی توسط مدیریت انجام می‌شود."
        )
        kb = inline([[("✅ انجام دادم", f"submit:{task_id}", None)]])
        await safe_send(chat_id, text, kb)
        return

    if data.startswith("submit:"):
        if not await check_membership(uid):
            await show_join(chat_id)
            return
        try:
            task_id = int(data.split(":")[1])
        except Exception:
            return
        task = db.execute("SELECT * FROM tasks WHERE id=? AND active=1", (task_id,)).fetchone()
        if not task:
            await safe_send(chat_id, "این مأموریت فعال نیست.")
            return
        old = db.execute("SELECT * FROM submissions WHERE user_id=? AND task_id=?", (uid, task_id)).fetchone()
        if old and old["status"] in ("pending", "approved"):
            await safe_send(chat_id, "درخواست این مأموریت قبلاً ثبت شده یا تأیید شده است.")
            return
        if old:
            db.execute("UPDATE submissions SET status='pending', created_at=?, reviewed_at=NULL WHERE id=?",
                       (stamp(), old["id"]))
            submission_id = old["id"]
        else:
            cur = db.execute(
                "INSERT INTO submissions(user_id,task_id,status,created_at) VALUES(?,?,?,?)",
                (uid, task_id, "pending", stamp())
            )
            submission_id = cur.lastrowid
        db.commit()
        u = get_user(uid)
        uname = f"@{u['username']}" if u and u["username"] != "ندارد" else "ثبت نشده"
        admin_text = (
            "📨 *درخواست تأیید مأموریت*\n\n"
            f"👤 کاربر: {u['first_name'] if u else user_name(user)}\n"
            f"🆔 شناسه عددی: `{uid}`\n"
            f"📌 شناسه کاربری: {uname}\n"
            f"🎯 مأموریت: {task['title']}\n"
            f"💰 جایزه: {money(task['reward'])} تومان\n"
            f"⏰ تاریخ: {stamp()}\n"
            f"🎟 کد درخواست: {submission_id}"
        )
        kb = inline([[
            ("✅ تأیید", f"review_task:yes:{submission_id}", None),
            ("❌ رد", f"review_task:no:{submission_id}", None)
        ]])
        await safe_send(uid, "📨 درخواستت برای مدیریت ارسال شد. پس از بررسی، نتیجه برایت ارسال می‌شود.")
        await safe_send(next(iter(ADMIN_IDS)), admin_text, kb)
        return

    if data.startswith("tasktype:") and is_admin(uid):
        kind = data.split(":", 1)[1]
        labels = {
            "start": "استارت ربات",
            "channel": "عضویت در کانال",
            "invite": "دعوت دوستان",
            "manual": "مأموریت دستی",
            "other": "سایر"
        }
        st = states.get(uid)
        if not st or st.get("state") != "task_type":
            await safe_send(chat_id, "فرایند افزودن مأموریت منقضی شده است. دوباره شروع کن.")
            return
        db.execute(
            "INSERT INTO tasks(title,description,reward,task_type,active,created_at) VALUES(?,?,?,?,1,?)",
            (st["title"], st["description"], st["reward"], labels.get(kind, "سایر"), stamp())
        )
        db.commit()
        clear_state(uid)
        await safe_send(chat_id, f"✅ مأموریت «{st['title']}» با جایزه {money(st['reward'])} تومان اضافه شد.")
        return

    if data.startswith("admin:") and is_admin(uid):
        action = data.split(":")
        if data == "admin:add_task":
            set_state(uid, "task_title")
            await safe_send(chat_id, "➕ نام مأموریت جدید را ارسال کن:")
        elif data == "admin:delete_task":
            await admin_task_list(chat_id)
        elif data == "admin:list_tasks":
            await admin_task_list(chat_id)
        elif data == "admin:submissions":
            await admin_submissions(chat_id)
        elif data == "admin:withdrawals":
            await admin_withdrawals(chat_id)
        elif data == "admin:users":
            rows = db.execute("SELECT * FROM users ORDER BY joined_at DESC LIMIT 30").fetchall()
            if not rows:
                await safe_send(chat_id, "هنوز کاربری ثبت نشده است.")
            for u in rows:
                uname = u['username'] if u['username'] != 'ندارد' else 'ثبت نشده'
                kb = inline([[ ("➕/➖ تغییر موجودی", f"admin:balance:{u['user_id']}", None) ]])
                await safe_send(chat_id, f"👤 {u['first_name']}\n🆔 {u['user_id']}\n💰 {money(u['balance'])} تومان\n📌 {uname}", kb)
        elif data == "admin:stats":
            await admin_stats(chat_id)
        elif data == "admin:broadcast":
            set_state(uid, "broadcast")
            await safe_send(chat_id, "📢 متن پیام همگانی را در یک پیام ارسال کن.\nبرای لغو /cancel را بفرست.")
        elif data == "admin:block_user":
            set_state(uid, "block_user")
            await safe_send(chat_id, "🚫 شناسه عددی کاربری را که می‌خواهی مسدود کنی ارسال کن:")
        elif data == "admin:unblock_user":
            set_state(uid, "unblock_user")
            await safe_send(chat_id, "🔓 شناسه عددی کاربری را که می‌خواهی رفع مسدودی کنی ارسال کن:")
        elif data == "admin:toggle_bot":
            new_state = not bot_is_enabled()
            set_bot_enabled(new_state)
            if new_state:
                await safe_send(chat_id, "🟢 ربات با موفقیت روشن شد. خدمات کاربران دوباره فعال هستند.")
            else:
                await safe_send(chat_id, "🔴 ربات خاموش شد. منوی کاربران نمایش داده می‌شود اما عملیات آن‌ها غیرفعال است.")
            await admin_panel(chat_id)
        elif len(action) == 3 and action[1] == "balance":
            target_id = int(action[2])
            if not get_user(target_id):
                await safe_send(chat_id, "کاربر پیدا نشد.")
            else:
                set_state(uid, "balance_adjust", target_id=target_id)
                await safe_send(chat_id, "مبلغ تغییر موجودی را وارد کن. برای افزایش عدد مثبت و برای کاهش عدد منفی بفرست. مثال: 5000 یا -2000")
        elif len(action) == 3 and action[1] == "del":
            task_id = int(action[2])
            db.execute("UPDATE tasks SET active=0 WHERE id=?", (task_id,))
            db.commit()
            await safe_send(chat_id, "🗑 مأموریت غیرفعال شد.")
        return

    if data.startswith("review_task:") and is_admin(uid):
        _, decision, submission_id = data.split(":")
        sub = db.execute("""
            SELECT s.*, t.title, t.reward FROM submissions s
            JOIN tasks t ON t.id=s.task_id WHERE s.id=?
        """, (int(submission_id),)).fetchone()
        if not sub or sub["status"] != "pending":
            await safe_send(chat_id, "این درخواست قبلاً بررسی شده یا وجود ندارد.")
            return
        if decision == "yes":
            db.execute("UPDATE submissions SET status='approved', reviewed_at=? WHERE id=?", (stamp(), sub["id"]))
            db.execute("UPDATE users SET balance=balance+?, total_earned=total_earned+? WHERE user_id=?",
                       (sub["reward"], sub["reward"], sub["user_id"]))
            db.execute("INSERT INTO ledger(user_id,amount,kind,note,created_at) VALUES(?,?,?,?,?)",
                       (sub["user_id"], sub["reward"], "mission_reward", sub["title"], stamp()))
            db.commit()
            await safe_send(sub["user_id"], f"🎉 مأموریت شما تأیید شد!\n\n🎯 مأموریت: {sub['title']}\n💰 جایزه: {money(sub['reward'])} تومان\n\nمبلغ به موجودی شما اضافه شد.")
            await safe_send(chat_id, "✅ درخواست مأموریت تأیید شد و جایزه به موجودی کاربر اضافه شد.")
        else:
            db.execute("UPDATE submissions SET status='rejected', reviewed_at=? WHERE id=?", (stamp(), sub["id"]))
            db.commit()
            await safe_send(sub["user_id"], f"❌ متأسفانه درخواست مأموریت «{sub['title']}» تأیید نشد.\nدر صورت رفع مشکل می‌توانی دوباره درخواست بدهی.")
            await safe_send(chat_id, "❌ درخواست مأموریت رد شد.")
        return

    if data.startswith("review_withdraw:") and is_admin(uid):
        _, decision, withdrawal_id = data.split(":")
        w = db.execute("SELECT * FROM withdrawals WHERE id=?", (int(withdrawal_id),)).fetchone()
        if not w or w["status"] != "pending":
            await safe_send(chat_id, "این درخواست قبلاً بررسی شده یا وجود ندارد.")
            return
        if decision == "yes":
            user_row = get_user(w["user_id"])
            if not user_row or int(user_row["balance"]) < int(w["amount"]):
                await safe_send(chat_id, "موجودی کاربر برای تسویه کافی نیست؛ درخواست را بررسی کن.")
                return
            db.execute("UPDATE withdrawals SET status='approved', reviewed_at=? WHERE id=?", (stamp(), w["id"]))
            db.execute("UPDATE users SET balance=balance-? WHERE user_id=?", (w["amount"], w["user_id"]))
            db.execute("INSERT INTO ledger(user_id,amount,kind,note,created_at) VALUES(?,?,?,?,?)",
                       (w["user_id"], -int(w["amount"]), "withdrawal", w["tracking_code"], stamp()))
            db.commit()
            await safe_send(
                w["user_id"],
                "✅ برداشت شما تأیید شد.\n\n"
                f"💰 مبلغ: {money(w['amount'])} تومان\n"
                f"🎟 کد پیگیری: {w['tracking_code']}\n"
                f"📌 مقصد: {w['destination']}"
            )
            await safe_send(chat_id, "✅ برداشت تأیید شد و مبلغ از موجودی کاربر کسر شد.")
        else:
            db.execute("UPDATE withdrawals SET status='rejected', reviewed_at=? WHERE id=?", (stamp(), w["id"]))
            db.commit()
            await safe_send(
                w["user_id"],
                "❌ درخواست برداشت شما تأیید نشد.\n\n"
                f"💰 مبلغ درخواست: {money(w['amount'])} تومان\n"
                f"🎟 کد پیگیری: {w['tracking_code']}\n"
                "موجودی شما کسر نشده است. برای اطلاعات بیشتر با پشتیبانی در ارتباط باشید."
            )
            await safe_send(chat_id, "❌ درخواست برداشت رد شد؛ موجودی کاربر حفظ شد.")
        return


# -------------------- START --------------------
if __name__ == "__main__":
    if not BOT_TOKEN or BOT_TOKEN == "PASTE_YOUR_BALE_BOT_TOKEN_HERE":
        print("لطفاً ابتدا BOT_TOKEN را در ابتدای فایل وارد کن.")
    else:
        init_db()
        print("Diamond Pocket is running...")
        bot.run()

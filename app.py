# -*- coding: utf-8 -*-
"""
Diamond Pocket - Bale bot for Pydroid 3
Library: python-bale-bot 2.5.0
Install: pip install python-bale-bot==2.5.0

Important:
- Add the bot as an administrator in @diamond_pocket with permission to manage members,
  otherwise forced-membership verification may not work.
- Put your BotFather token in BOT_TOKEN below.
- SQLite data is stored in diamond_pocket.db beside this file.
"""

import asyncio
import os
import sqlite3
import secrets
import threading
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import bale

# -------------------- CONFIG --------------------
BOT_TOKEN = os.getenv("BOT_TOKEN", "PASTE_YOUR_BALE_BOT_TOKEN_HERE").strip()
ADMIN_IDS = {696006270}

CHANNEL_USERNAME = "@diamond_pocket"
CHANNEL_LINK = "https://ble.ir/diamond_pocket"
SUPPORT_USERNAME = "@Msat381"
PAYMENT_USERNAME = "@Msat381"

MIN_WITHDRAW = 3000  # مقدار پیش‌فرض؛ مقدار واقعی از bot_settings خوانده می‌شود
MAX_DAILY_WITHDRAW_REQUESTS = 5
DB_NAME = "diamond_pocket.db"
try:
    TIMEZONE = ZoneInfo("Asia/Tehran")
except ZoneInfoNotFoundError:
    # Fallback for Android/Pydroid installations without the tzdata package.
    TIMEZONE = timezone(timedelta(hours=3, minutes=30))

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
    CREATE TABLE IF NOT EXISTS staff_roles (
        user_id INTEGER PRIMARY KEY,
        role TEXT NOT NULL CHECK(role IN ('operator')),
        created_at TEXT,
        created_by INTEGER
    );
    CREATE TABLE IF NOT EXISTS support_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        message TEXT NOT NULL,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open',
        replied_by INTEGER,
        reply TEXT,
        replied_at TEXT
    );
    CREATE TABLE IF NOT EXISTS topup_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
        amount INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT, reviewed_at TEXT
    );
    CREATE TABLE IF NOT EXISTS ad_orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
        category TEXT NOT NULL, plan TEXT NOT NULL, price INTEGER NOT NULL,
        details TEXT, status TEXT NOT NULL DEFAULT 'pending', created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS gift_codes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE NOT NULL,
        title TEXT NOT NULL, reward INTEGER NOT NULL, duration_minutes INTEGER NOT NULL DEFAULT 0,
        max_uses INTEGER NOT NULL DEFAULT 0, used_count INTEGER NOT NULL DEFAULT 0,
        created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS gift_redemptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, code_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL, created_at TEXT, UNIQUE(code_id,user_id)
    );
    """)
    db.execute("INSERT OR IGNORE INTO bot_settings(setting_key, setting_value) VALUES('bot_enabled','1')")
    db.execute("INSERT OR IGNORE INTO bot_settings(setting_key, setting_value) VALUES('min_withdraw', ?)", (str(MIN_WITHDRAW),))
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


def is_owner(user_id):
    return int(user_id) in ADMIN_IDS


def get_role(user_id):
    if is_owner(user_id):
        return "مدیر اصلی"
    row = db.execute("SELECT role FROM staff_roles WHERE user_id=?", (int(user_id),)).fetchone()
    return "اپراتور" if row and row["role"] == "operator" else "کاربر عادی"


def is_admin(user_id):
    if is_owner(user_id):
        return True
    row = db.execute("SELECT 1 FROM staff_roles WHERE user_id=? AND role='operator'", (int(user_id),)).fetchone()
    return row is not None


def staff_ids():
    ids = set(ADMIN_IDS)
    ids.update(int(row[0]) for row in db.execute("SELECT user_id FROM staff_roles WHERE role='operator'").fetchall())
    return sorted(ids)


def support_user_details(user_id):
    row = get_user(user_id)
    if not row:
        return f"🆔 آیدی عددی: `{user_id}`\nنام: ثبت نشده\nنام کاربری: ثبت نشده"
    uname = row['username'] if row['username'] and row['username'] != 'ندارد' else 'ثبت نشده'
    return (f"👤 نام: {row['first_name'] or 'ثبت نشده'}\n"
            f"🔗 نام کاربری: @{uname}\n"
            f"🆔 آیدی عددی: `{row['user_id']}`\n"
            f"💰 موجودی: {money(row['balance'])} تومان\n"
            f"📅 عضویت: {row['joined_at'] or 'نامشخص'}")


def get_min_withdraw():
    row = db.execute("SELECT setting_value FROM bot_settings WHERE setting_key='min_withdraw'").fetchone()
    try:
        return max(1, int(row[0])) if row else MIN_WITHDRAW
    except (TypeError, ValueError):
        return MIN_WITHDRAW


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


def main_menu_keyboard(disabled=False):
    """Main menu as inline buttons attached directly beneath the message."""
    return inline([
        [("🎯 مأموریت‌ها", "main:tasks", None, "primary", disabled)],
        [("👤 حساب کاربری", "main:account", None, "primary", disabled),
         ("💰 برداشت", "main:withdraw", None, "success", disabled)],
        [("📜 تاریخچه برداشت‌ها", "main:history", None, "primary", disabled)],
        [("📢 خرید تبلیغات", "main:ads", None, "success", disabled)],
        [("➕ افزایش موجودی", "main:topup", None, "success", disabled)],
        [("🎁 استفاده از کد هدیه", "main:gift", None, "primary", disabled)],
        [("☎️ پشتیبانی", "main:support", None, "primary", disabled)],
    ])


class StyledInlineKeyboardButton(bale.InlineKeyboardButton):
    """Adds Bale's newer style/disabled fields while keeping python-bale-bot 2.5.0."""
    __slots__ = ("style", "disabled")

    def __init__(self, text, *, callback_data=None, url=None, style=None, disabled=False):
        super().__init__(text=text, callback_data=callback_data, url=url)
        object.__setattr__(self, "style", style)
        object.__setattr__(self, "disabled", bool(disabled))

    def to_dict(self):
        payload = {"text": self.text}
        # A disabled Bale button should not carry an action.
        if not self.disabled:
            if self.callback_data is not None:
                payload["callback_data"] = self.callback_data
            if self.url is not None:
                payload["url"] = self.url
            if self.switch_inline_query is not None:
                payload["switch_inline_query"] = self.switch_inline_query
            if self.switch_inline_query_current_chat is not None:
                payload["switch_inline_query_current_chat"] = self.switch_inline_query_current_chat
        if self.style in ("primary", "success", "danger"):
            payload["style"] = self.style
        if self.disabled:
            payload["disabled"] = {}
        return payload


def button_style(label):
    """Choose a sensible default color for the button label."""
    danger_words = ("❌", "🗑", "رد", "حذف", "مسدودسازی", "خاموش کردن", "بازگشت", "برگشت", "لغو")
    success_words = ("✅", "تأیید", "عضو شدم", "انجام دادم", "روشن کردن", "رفع مسدودی")
    if any(word in label for word in danger_words):
        return "danger"
    if any(word in label for word in success_words):
        return "success"
    return "primary"


def inline(rows):
    """Build inline keyboards. Button tuples: (label, callback, url[, style[, disabled]])."""
    kb = bale.InlineKeyboardMarkup()
    for row_index, buttons in enumerate(rows, start=1):
        for item in buttons:
            if len(item) < 3 or len(item) > 5:
                raise ValueError("Each inline button must have 3 to 5 values")
            label, data, url = item[:3]
            style = item[3] if len(item) >= 4 and item[3] else button_style(label)
            disabled = bool(item[4]) if len(item) >= 5 else False
            btn = StyledInlineKeyboardButton(
                text=label,
                callback_data=data,
                url=url,
                style=style,
                disabled=disabled,
            )
            kb.add(btn, row=row_index)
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
    await bot.send_message(chat_id, text, components=main_menu_keyboard(disabled=not bot_is_enabled()))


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
    minimum = get_min_withdraw()
    user = get_user(user_id)
    if not user or int(user["balance"]) < minimum:
        balance = int(user["balance"]) if user else 0
        await safe_send(
            chat_id,
            f"💰 موجودی شما: {money(balance)} تومان\n\n"
            f"حداقل مبلغ برداشت {money(minimum)} تومان است."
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
    if available < minimum:
        await safe_send(chat_id, "موجودی قابل برداشت شما به حداقل مبلغ برداشت نمی‌رسد.")
        return
    set_state(user_id, "withdraw_amount")
    await safe_send(chat_id, f"💰 مبلغ برداشت را به تومان وارد کن.\nحداقل: {money(minimum)}\nموجودی قابل برداشت: {money(available)}")



# -------------------- ADVERTISING / TOP-UP / GIFT CODES --------------------
AD_PLANS = {
    "combined": [("۴۸ ساعت تبلیغ + ۱ ساعت پست آخر", 4300), ("۷۲ ساعت تبلیغ + ۲ ساعت پست آخر", 5100), ("۹۶ ساعت تبلیغ + ۳ ساعت پست آخر", 9900)],
    "last": [("۲۲ تا ۹ صبح (کاملاً پست آخر) ⭐", 17900), ("۱ ساعت پست آخر", 1000), ("۲ ساعت پست آخر", 1700), ("۴ ساعت پست آخر", 3200)],
    "normal": [("۲۴ ساعت عادی", 1200), ("۴۸ ساعت عادی", 2400), ("۷۲ ساعت عادی", 3900)],
    "packet": [("فقط لینک ارسال شود", 1000), ("لینک با ریپلای متن هدیه", 1300), ("ارسال به‌صورت پیام دکمه‌ای", 1500), ("لینک + متن پرجذب با ماندگاری بیشتر", 2500)]
}

def parse_amount(value):
    return int(value.replace(',', '').replace('٬', '').replace('،', '').replace(' ', ''))

async def show_withdraw_history(chat_id, uid):
    rows = db.execute("SELECT * FROM withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,)).fetchall()
    if not rows:
        await safe_send(chat_id, "📜 هنوز درخواست برداشتی ثبت نکرده‌ای.")
        return
    labels = {"pending":"⏳ در انتظار تأیید", "approved":"✅ تأییدشده", "rejected":"❌ ردشده"}
    for r in rows:
        await safe_send(chat_id, f"📜 *تاریخچه برداشت*\n\n💰 مبلغ: {money(r['amount'])} تومان\n🎟 کد پیگیری: {r['tracking_code']}\n📅 ثبت: {r['created_at']}\n📌 وضعیت: {labels.get(r['status'], r['status'])}")

async def show_ad_categories(chat_id):
    kb = inline([
        [("📢 تبلیغات داخل کانال", "ads:channel", None)],
        [("🎁 تبلیغات هنگام ارسال پاکت هدیه", "ads:packet", None)],
        [("🔴 بازگشت", "main:home", None, "danger")]
    ])
    await safe_send(chat_id, "📢 *خرید تبلیغات*\n\nنوع تبلیغ را انتخاب کن:", kb)

async def show_ad_types(chat_id):
    kb = inline([
        [("💎 ترکیبی", "adtype:combined", None)],
        [("📌 پست آخر", "adtype:last", None)],
        [("📣 ارسال عادی زمان‌دار", "adtype:normal", None)],
        [("🔴 بازگشت", "main:ads", None, "danger")]
    ])
    await safe_send(chat_id, "نوع تبلیغات داخل کانال را انتخاب کن:", kb)

async def show_ad_plans(chat_id, category):
    plans = AD_PLANS.get(category, [])
    rows=[]
    for i,(name,price) in enumerate(plans):
        rows.append([(f"{name} — {money(price)} تومان", f"adbuy:{category}:{i}", None, "success")])
    rows.append([("🔴 بازگشت", "ads:back", None, "danger")])
    await safe_send(chat_id, "🛒 *تعرفه‌ها*\n\nپلن موردنظر را انتخاب کن:", inline(rows))

async def begin_topup(chat_id, uid):
    set_state(uid, "topup_amount")
    await safe_send(chat_id, "➕ مبلغ افزایش موجودی را به تومان وارد کن.\n\nبرای لغو /cancel را بفرست.")

async def admin_gift_list(chat_id):
    rows=db.execute("SELECT * FROM gift_codes ORDER BY id DESC LIMIT 30").fetchall()
    if not rows:
        await safe_send(chat_id, "🎁 هنوز کد هدیه‌ای ساخته نشده است.")
    for r in rows:
        expiry = "بدون محدودیت زمانی" if int(r['duration_minutes'])==0 else f"{r['duration_minutes']} دقیقه"
        limit = "نامحدود" if int(r['max_uses'])==0 else str(r['max_uses'])
        kb=inline([[ ("✏️ ویرایش", f"gift:edit:{r['id']}", None), ("🗑 حذف", f"gift:delete:{r['id']}", None, "danger") ]])
        await safe_send(chat_id, f"🎁 {r['title']}\n🔑 کد: `{r['code']}`\n💰 جایزه: {money(r['reward'])} تومان\n⏱ اعتبار: {expiry}\n👥 تعداد استفاده: {r['used_count']}/{limit}", kb)

# -------------------- BACKUP / RESTORE --------------------
async def send_database_backup(chat_id):
    """Create a consistent SQLite snapshot and send it as a .db file."""
    db.commit()
    db.execute("PRAGMA wal_checkpoint(FULL)")
    fd, backup_path = tempfile.mkstemp(prefix="diamond_pocket_backup_", suffix=".db")
    os.close(fd)
    try:
        target = sqlite3.connect(backup_path)
        try:
            db.backup(target)
        finally:
            target.close()
        await bot.send_document(
            chat_id,
            bale.InputFile(backup_path),
            caption="💾 بکاپ دیتابیس دایمند پاکت\nاین فایل را در جای امن نگه دار. برای بازیابی، از بخش «بارگذاری بکاپ» استفاده کن."
        )
    finally:
        try:
            os.remove(backup_path)
        except OSError:
            pass


def restore_database_from_file(path):
    """Validate uploaded SQLite backup before atomically replacing current DB."""
    global db
    with open(path, "rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            raise ValueError("فایل ارسالی پایگاه داده SQLite معتبر نیست.")
    check = sqlite3.connect(path)
    try:
        integrity = check.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            raise ValueError("سلامت فایل بکاپ تأیید نشد.")
        tables = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required = {"users", "tasks", "withdrawals", "ledger", "bot_settings"}
        if not required.issubset(tables):
            raise ValueError("این فایل، بکاپ کامل دایمند پاکت نیست.")
    finally:
        check.close()

    db.commit()
    try:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error:
        pass
    db.close()
    for suffix in ("-wal", "-shm"):
        try:
            os.remove(DB_NAME + suffix)
        except OSError:
            pass
    os.replace(path, DB_NAME)
    db = sqlite3.connect(DB_NAME, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    init_db()


# -------------------- ADMIN PANEL --------------------
async def admin_panel(chat_id, actor_id=None):
    status_label = "🟢 روشن" if bot_is_enabled() else "🔴 خاموش"
    toggle_label = "🔴 خاموش کردن ربات" if bot_is_enabled() else "🟢 روشن کردن ربات"
    kb = inline([
        [("➕ افزودن مأموریت", "admin:add_task", None), ("🗑 حذف مأموریت", "admin:delete_task", None)],
        [("📋 فهرست مأموریت‌ها", "admin:list_tasks", None)],
        [("📨 درخواست‌های مأموریت", "admin:submissions", None)],
        [("💳 درخواست‌های برداشت", "admin:withdrawals", None)],
        [("➕ درخواست‌های افزایش موجودی", "admin:topups", None)],
        [("👥 کاربران", "admin:users", None), ("📊 آمار", "admin:stats", None)],
        [("🚫 مسدودسازی کاربر", "admin:block_user", None), ("🔓 رفع مسدودی", "admin:unblock_user", None)],
        [(toggle_label, "admin:toggle_bot", None)],
        [("💸 تغییر حداقل برداشت", "admin:min_withdraw", None), ("💾 مدیریت بکاپ", "admin:backup", None)],
        [("🔐 تغییر دسترسی", "admin:roles", None)] if is_owner(actor_id if actor_id is not None else chat_id) else [("🔐 تغییر دسترسی (دسترسی ندارید.)", None, None, "primary", True)],
        [("🎁 مدیریت کدهای هدیه", "admin:gifts", None)],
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


async def admin_topups(chat_id):
    rows=db.execute("SELECT * FROM topup_requests WHERE status='pending' ORDER BY id ASC LIMIT 30").fetchall()
    if not rows:
        await safe_send(chat_id,"➕ درخواست افزایش موجودی در انتظار بررسی وجود ندارد.")
        return
    for r in rows:
        u=get_user(r['user_id'])
        kb=inline([[("✅ تأیید",f"topup_review:yes:{r['id']}",None,"success"),("❌ رد",f"topup_review:no:{r['id']}",None,"danger")]])
        await safe_send(chat_id,f"➕ درخواست افزایش موجودی\n\n👤 کاربر: {r['user_id']} ({u['first_name'] if u else 'نامشخص'})\n💰 مبلغ: {money(r['amount'])} تومان\n🕒 {r['created_at']}\n🎟 کد: {r['id']}",kb)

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

    if not is_admin(uid) and is_blocked(uid):
        await safe_send(message.chat_id, blocked_message())
        return

    save_user(user)

    # Restore is accepted only while an admin is explicitly in backup-upload mode.
    current_state = states.get(uid)
    if current_state and current_state.get("state") == "backup_upload" and message.attachment:
        if not is_admin(uid):
            clear_state(uid)
            await safe_send(message.chat_id, "⛔ دسترسی ندارید.")
            return
        size = getattr(message.attachment, "file_size", None)
        if size and size > 20 * 1024 * 1024:
            await safe_send(message.chat_id, "حجم فایل بیشتر از محدودیت ۲۰ مگابایت است.")
            return
        temp_path = None
        try:
            fd, temp_path = tempfile.mkstemp(prefix="diamond_restore_", suffix=".db")
            with os.fdopen(fd, "wb") as out:
                await message.attachment.save_to_memory(out)
            restore_database_from_file(temp_path)
            temp_path = None
            clear_state(uid)
            await safe_send(message.chat_id, "✅ بکاپ با موفقیت بازیابی شد. اطلاعات دیتابیس اکنون از فایل ارسالی خوانده می‌شود.")
        except Exception as exc:
            print("Backup restore error:", repr(exc))
            await safe_send(message.chat_id, f"❌ بازیابی انجام نشد: {str(exc)[:300]}\nفایل فعلی دست‌نخورده باقی مانده است.")
        finally:
            if temp_path:
                try: os.remove(temp_path)
                except OSError: pass
        return

    if not text:
        return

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
            await admin_panel(message.chat_id, uid)
        else:
            await message.reply("⛔ شما دسترسی مدیریت ندارید.")
        return

    if not is_admin(uid) and not bot_is_enabled():
        clear_state(uid)
        await safe_send(message.chat_id, bot_off_message(), main_menu_keyboard(disabled=True))
        return

    if text == "/cancel":
        clear_state(uid)
        await message.reply("عملیات لغو شد.", components=main_menu_keyboard(disabled=not bot_is_enabled()))
        return

    # Gift code can be redeemed with /gift CODE.
    if text.lower().startswith("/gift "):
        code=text.split(maxsplit=1)[1].strip().upper()
        # Reuse the callback redemption path through a small internal event-independent routine.
        g=db.execute("SELECT * FROM gift_codes WHERE code=?",(code,)).fetchone()
        if not g: await safe_send(message.chat_id,"❌ کد هدیه پیدا نشد."); return
        if g['duration_minutes'] and (now()-datetime.strptime(g['created_at'],'%Y/%m/%d %H:%M:%S').replace(tzinfo=TIMEZONE)).total_seconds()>g['duration_minutes']*60:
            await safe_send(message.chat_id,"⏰ مهلت این کد به پایان رسیده است."); return
        if g['max_uses'] and g['used_count']>=g['max_uses']:
            await safe_send(message.chat_id,"ظرفیت استفاده از این کد تکمیل شده است."); return
        try: db.execute("INSERT INTO gift_redemptions(code_id,user_id,created_at) VALUES(?,?,?)",(g['id'],uid,stamp()))
        except sqlite3.IntegrityError: await safe_send(message.chat_id,"شما قبلاً از این کد استفاده کرده‌ای."); return
        db.execute("UPDATE gift_codes SET used_count=used_count+1 WHERE id=?",(g['id'],)); db.execute("UPDATE users SET balance=balance+? WHERE user_id=?",(g['reward'],uid)); db.execute("INSERT INTO ledger(user_id,amount,kind,note,created_at) VALUES(?,?,?,?,?)",(uid,g['reward'],'gift_code',code,stamp())); db.commit()
        await safe_send(message.chat_id,f"🎉 کد هدیه فعال شد؛ {money(g['reward'])} تومان به موجودی اضافه شد."); return

    # Support conversation: first message from a user
    st = states.get(uid)
    if st and st.get("state") == "support_message":
        if text.lower() == "/cancel":
            clear_state(uid)
            await safe_send(message.chat_id, "ارسال پیام پشتیبانی لغو شد.", main_menu_keyboard())
            return
        if not text:
            await safe_send(message.chat_id, "لطفاً پیام متنی خود را ارسال کن.")
            return
        cur = db.execute("INSERT INTO support_messages(user_id,message,created_at,status) VALUES(?,?,?,'open')", (uid, text[:4000], stamp()))
        ticket_id = cur.lastrowid
        db.commit()
        clear_state(uid)
        uname = f"@{user_username(user)}" if user_username(user) != "ندارد" else "ثبت نشده"
        report = (f"📩 *پیام جدید پشتیبانی*\n🎟 کد پیگیری: `{ticket_id}`\n\n"
                  f"👤 نام: {user_name(user)}\n🔗 نام کاربری: {uname}\n🆔 آیدی عددی: `{uid}`\n"
                  f"⏰ زمان: {stamp()}\n\n💬 *متن پیام:*\n{text[:4000]}")
        kb = inline([[ ("↩️ پاسخ", f"support:reply:{ticket_id}", None, "success"),
                       ("👁 مشخصات کاربر", f"support:user:{ticket_id}", None, "primary"),
                       ("🗑 حذف", f"support:delete:{ticket_id}", None, "danger") ]])
        delivered = 0
        for staff_id in staff_ids():
            if await safe_send(staff_id, report, kb):
                delivered += 1
        await safe_send(message.chat_id, "✅ پیام شما برای تیم پشتیبانی ارسال شد. به‌زودی پاسخ داده می‌شود.")
        if delivered == 0:
            print(f"Support ticket {ticket_id} could not be delivered to staff")
        return

    # Admin/user wizard states
    st = states.get(uid)
    if st:
        state = st["state"]

        if state == "support_reply" and is_admin(uid):
            ticket_id = int(st.get("ticket_id", 0))
            ticket = db.execute("SELECT * FROM support_messages WHERE id=? AND status='open'", (ticket_id,)).fetchone()
            if not ticket:
                clear_state(uid)
                await safe_send(message.chat_id, "این پیام پشتیبانی وجود ندارد یا بسته شده است.")
                return
            reply_text = text[:4000]
            ok = await safe_send(ticket['user_id'], f"💬 *پاسخ پشتیبانی دایمند پاکت*\n\n{reply_text}")
            if ok:
                db.execute("UPDATE support_messages SET status='replied', replied_by=?, reply=?, replied_at=? WHERE id=?", (uid, reply_text, stamp(), ticket_id))
                db.commit()
                clear_state(uid)
                await safe_send(message.chat_id, f"✅ پاسخ پیام پشتیبانی `{ticket_id}` برای کاربر ارسال شد.")
            else:
                await safe_send(message.chat_id, "❌ ارسال پاسخ به کاربر ناموفق بود. دوباره تلاش کن یا /cancel بزن.")
            return

        if state == "min_withdraw" and is_admin(uid):
            try:
                amount = parse_amount(text)
                if amount <= 0:
                    raise ValueError
            except (ValueError, TypeError):
                await message.reply("لطفاً مبلغی معتبر و بیشتر از صفر به تومان وارد کن.")
                return
            db.execute("INSERT OR REPLACE INTO bot_settings(setting_key,setting_value) VALUES('min_withdraw',?)", (str(amount),))
            db.commit()
            clear_state(uid)
            await message.reply(f"✅ حداقل مبلغ برداشت به {money(amount)} تومان تغییر کرد.")
            return

        if state == "role_target" and is_owner(uid):
            try:
                target_id = int(text.strip())
                if target_id <= 0:
                    raise ValueError
            except ValueError:
                await message.reply("شناسه عددی معتبر وارد کن.")
                return
            if target_id in ADMIN_IDS:
                clear_state(uid)
                await message.reply("این شناسه مدیر اصلی است و نقش آن قابل تغییر نیست.")
                return
            target = get_user(target_id)
            current_role = get_role(target_id)
            name = target["first_name"] if target else "کاربر ثبت‌نشده"
            set_state(uid, "role_choose", target_id=target_id)
            kb = inline([
                [("🛡 اپراتور", f"role:set:{target_id}:operator", None, "success")],
                [("👤 کاربر عادی", f"role:set:{target_id}:user", None, "primary")],
                [("🔴 لغو", "role:cancel", None, "danger")]
            ])
            await safe_send(message.chat_id, f"👤 کاربر: {name}\n🆔 آیدی عددی: `{target_id}`\n🎭 نقش فعلی: *{current_role}*\n\nنقش جدید را انتخاب کن:", kb)
            return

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
            minimum = get_min_withdraw()
            if amount < minimum:
                await message.reply(f"حداقل مبلغ برداشت {money(minimum)} تومان است.")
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


        if state == "gift_redeem_code":
            code=text.strip().upper(); g=db.execute("SELECT * FROM gift_codes WHERE code=?",(code,)).fetchone()
            if not g: await message.reply("❌ کد هدیه پیدا نشد."); return
            if g['duration_minutes'] and (now()-datetime.strptime(g['created_at'],'%Y/%m/%d %H:%M:%S').replace(tzinfo=TIMEZONE)).total_seconds()>g['duration_minutes']*60:
                clear_state(uid); await message.reply("⏰ مهلت این کد به پایان رسیده است."); return
            if g['max_uses'] and g['used_count']>=g['max_uses']:
                clear_state(uid); await message.reply("ظرفیت استفاده از این کد تکمیل شده است."); return
            try: db.execute("INSERT INTO gift_redemptions(code_id,user_id,created_at) VALUES(?,?,?)",(g['id'],uid,stamp()))
            except sqlite3.IntegrityError: clear_state(uid); await message.reply("شما قبلاً از این کد استفاده کرده‌ای."); return
            db.execute("UPDATE gift_codes SET used_count=used_count+1 WHERE id=?",(g['id'],)); db.execute("UPDATE users SET balance=balance+? WHERE user_id=?",(g['reward'],uid)); db.execute("INSERT INTO ledger(user_id,amount,kind,note,created_at) VALUES(?,?,?,?,?)",(uid,g['reward'],'gift_code',code,stamp())); db.commit(); clear_state(uid)
            await message.reply(f"🎉 کد هدیه فعال شد؛ {money(g['reward'])} تومان به موجودی اضافه شد."); return

        if state == "topup_amount":
            try:
                amount=parse_amount(text)
                if amount < 1000: raise ValueError
            except Exception:
                await message.reply("مبلغ معتبر وارد کن (حداقل ۱۰۰۰ تومان).")
                return
            cur=db.execute("INSERT INTO topup_requests(user_id,amount,status,created_at) VALUES(?,?, 'pending',?)", (uid,amount,stamp()))
            db.commit(); req_id=cur.lastrowid; clear_state(uid)
            uname=f"@{user_username(user)}" if user_username(user)!="ندارد" else "ثبت نشده"
            kb=inline([[("✅ تأیید افزایش موجودی",f"topup_review:yes:{req_id}",None,"success"),("❌ رد",f"topup_review:no:{req_id}",None,"danger")]])
            await safe_send(uid, f"📨 درخواست افزایش موجودی {money(amount)} تومان ثبت شد.\nبرای پرداخت به مدیریت پیام بده: {PAYMENT_USERNAME}")
            await safe_send(next(iter(ADMIN_IDS)), f"➕ *درخواست افزایش موجودی*\n\n👤 کاربر: {uid} ({uname})\n💰 مبلغ: {money(amount)} تومان\n🎟 درخواست: {req_id}\n⏰ {stamp()}",kb)
            return

        if state == "gift_title" and is_admin(uid):
            set_state(uid,"gift_code",title=text[:80]); await message.reply("🔑 کد هدیه را فقط با حروف انگلیسی و عدد وارد کن (مثلاً YALDA405):")
            return
        if state == "gift_code" and is_admin(uid):
            code=text.strip().upper()
            if not code.isascii() or not code.isalnum() or len(code)<3:
                await message.reply("کد باید فقط شامل حروف انگلیسی و عدد باشد."); return
            if db.execute("SELECT 1 FROM gift_codes WHERE code=?",(code,)).fetchone():
                await message.reply("این کد قبلاً وجود دارد؛ کد دیگری انتخاب کن."); return
            set_state(uid,"gift_reward",title=st['title'],code=code); await message.reply("💰 مبلغ جایزه را به تومان وارد کن:"); return
        if state == "gift_reward" and is_admin(uid):
            try: reward=parse_amount(text); assert reward>0
            except Exception: await message.reply("مبلغ معتبر و بیشتر از صفر وارد کن."); return
            set_state(uid,"gift_duration",title=st['title'],code=st['code'],reward=reward); await message.reply("⏱ مهلت استفاده به دقیقه را وارد کن؛ صفر یعنی بدون محدودیت زمانی:"); return
        if state == "gift_duration" and is_admin(uid):
            try: mins=parse_amount(text); assert mins>=0
            except Exception: await message.reply("عدد صفر یا بیشتر وارد کن."); return
            set_state(uid,"gift_limit",title=st['title'],code=st['code'],reward=st['reward'],duration=mins); await message.reply("👥 حداکثر تعداد استفاده را وارد کن؛ صفر یعنی نامحدود:"); return
        if state == "gift_limit" and is_admin(uid):
            try: limit=parse_amount(text); assert limit>=0
            except Exception: await message.reply("عدد صفر یا بیشتر وارد کن."); return
            db.execute("INSERT INTO gift_codes(code,title,reward,duration_minutes,max_uses,created_at) VALUES(?,?,?,?,?,?)",(st['code'],st['title'],st['reward'],st['duration'],limit,stamp())); db.commit(); clear_state(uid)
            await message.reply(f"✅ کد هدیه `{st['code']}` ساخته شد."); return
        if state == "gift_edit_field" and is_admin(uid):
            field=st['field']; gid=int(st['gift_id'])
            if field in ("reward","duration","limit"):
                try: value=parse_amount(text)
                except Exception: await message.reply("لطفاً عدد معتبر وارد کن."); return
                if value<0 or (field=="reward" and value==0): await message.reply("مقدار واردشده معتبر نیست."); return
                column={"reward":"reward","duration":"duration_minutes","limit":"max_uses"}[field]
                db.execute(f"UPDATE gift_codes SET {column}=? WHERE id=?",(value,gid))
            elif field=="title":
                db.execute("UPDATE gift_codes SET title=? WHERE id=?",(text[:80],gid))
            db.commit(); clear_state(uid); await message.reply("✅ کد هدیه ویرایش شد."); return

        if state == "gift_edit_reward" and is_admin(uid):
            try: reward=parse_amount(text); assert reward>0
            except Exception: await message.reply("مبلغ معتبر وارد کن."); return
            db.execute("UPDATE gift_codes SET reward=? WHERE id=?",(reward,st['gift_id'])); db.commit(); clear_state(uid); await message.reply("✅ جایزه کد به‌روزرسانی شد."); return
        if state == "ad_details":
            price=int(st['price']); row=get_user(uid)
            if not row or int(row['balance'])<price:
                clear_state(uid); await message.reply("موجودی شما برای این سفارش کافی نیست؛ ابتدا موجودی را افزایش بده."); return
            db.execute("UPDATE users SET balance=balance-? WHERE user_id=?",(price,uid))
            cur=db.execute("INSERT INTO ad_orders(user_id,category,plan,price,details,created_at) VALUES(?,?,?,?,?,?)",(uid,st['category'],st['plan'],price,text[:3000],stamp()))
            order_id=cur.lastrowid
            db.execute("INSERT INTO ledger(user_id,amount,kind,note,created_at) VALUES(?,?,?,?,?)",(uid,-price,"ad_purchase",st['plan'],stamp())); db.commit(); clear_state(uid)
            await safe_send(uid,f"✅ سفارش تبلیغ ثبت شد.\n💰 مبلغ پرداخت‌شده: {money(price)} تومان\nمدیریت برای هماهنگی با شما تماس می‌گیرد.")
            await safe_send(next(iter(ADMIN_IDS)),f"📢 *سفارش تبلیغ جدید*\nکاربر: {uid}\nسفارش: {order_id}\nپلن: {st['plan']}\nمبلغ: {money(price)} تومان\nلینک/توضیحات: {text[:2200]}")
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
        set_state(uid, "support_message")
        await safe_send(message.chat_id, "☎️ پیام خود را برای پشتیبانی بنویسید.\nبرای لغو، /cancel را ارسال کنید.")
    elif text == "/cancel":
        clear_state(uid)
        await message.reply("عملیات لغو شد.", components=main_menu_keyboard(disabled=not bot_is_enabled()))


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
        await safe_send(chat_id, bot_off_message(), main_menu_keyboard(disabled=True))
        return

    if data == "check_join":
        if await check_membership(uid):
            save_user(user)
            await send_home(chat_id, user_name(user))
        else:
            await safe_send(chat_id, "❌ هنوز عضویتت در کانال تأیید نشده. ابتدا عضو شو و دوباره بزن.")
        return

    if data.startswith("main:"):
        if not await check_membership(uid):
            await show_join(chat_id)
            return
        action = data.split(":", 1)[1]
        if action == "tasks":
            await show_tasks(chat_id, uid)
        elif action == "account":
            await show_account(chat_id, uid)
        elif action == "withdraw":
            await start_withdrawal(chat_id, uid)
        elif action == "support":
            set_state(uid, "support_message")
            await safe_send(chat_id, "☎️ پیام خود را برای پشتیبانی بنویسید.\nبرای لغو، /cancel را ارسال کنید.")
        elif action == "history":
            await show_withdraw_history(chat_id, uid)
        elif action == "ads":
            await show_ad_categories(chat_id)
        elif action == "topup":
            await begin_topup(chat_id, uid)
        elif action == "gift":
            set_state(uid,"gift_redeem_code")
            await safe_send(chat_id,"🎁 کد هدیه انگلیسی خود را وارد کن:")
        elif action == "home":
            await send_home(chat_id, user_name(user))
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
            disabled_kb = inline([[ ("⏳ در انتظار بررسی", None, None, "primary", True) ]])
            await safe_send(chat_id, "⏳ درخواست شما برای این مأموریت در انتظار بررسی است.", disabled_kb)
            return
        if old and old["status"] == "approved":
            disabled_kb = inline([[ ("✅ جایزه دریافت شد", None, None, "success", True) ]])
            await safe_send(chat_id, "✅ جایزه این مأموریت قبلاً برای شما ثبت شده است.", disabled_kb)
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


    if data == "main:history":
        await show_withdraw_history(chat_id,uid); return
    if data == "ads:channel":
        await show_ad_types(chat_id); return
    if data == "ads:packet":
        await show_ad_plans(chat_id,"packet"); return
    if data == "ads:back":
        await show_ad_categories(chat_id); return
    if data.startswith("adtype:"):
        await show_ad_plans(chat_id,data.split(":",1)[1]); return
    if data.startswith("adbuy:"):
        try:
            _,category,index=data.split(":"); plan_name,price=AD_PLANS[category][int(index)]
        except Exception:
            await safe_send(chat_id,"پلن انتخاب‌شده معتبر نیست."); return
        row=get_user(uid)
        if not row or int(row['balance'])<price:
            await safe_send(chat_id,f"موجودی کافی نیست.\nقیمت: {money(price)} تومان\nموجودی شما: {money(row['balance'] if row else 0)} تومان\nاز بخش افزایش موجودی اقدام کن."); return
        set_state(uid,"ad_details",category=category,plan=plan_name,price=price)
        await safe_send(chat_id,f"📢 پلن انتخاب‌شده: {plan_name}\n💰 هزینه: {money(price)} تومان\n💳 موجودی فعلی: {money(int(row['balance']))} تومان\n\nلینک یا توضیحات تبلیغ را ارسال کن. مبلغ فقط پس از ارسال اطلاعات سفارش کسر می‌شود:")
        return
    if data.startswith("topup_review:") and is_admin(uid):
        _,decision,rid=data.split(":"); req=db.execute("SELECT * FROM topup_requests WHERE id=?",(int(rid),)).fetchone()
        if not req or req['status']!='pending': await safe_send(chat_id,"این درخواست قبلاً بررسی شده است."); return
        status='approved' if decision=='yes' else 'rejected'
        db.execute("UPDATE topup_requests SET status=?,reviewed_at=? WHERE id=?",(status,stamp(),int(rid)))
        if decision=='yes':
            db.execute("UPDATE users SET balance=balance+? WHERE user_id=?",(req['amount'],req['user_id']))
            db.execute("INSERT INTO ledger(user_id,amount,kind,note,created_at) VALUES(?,?,?,?,?)",(req['user_id'],req['amount'],'topup',f"topup #{rid}",stamp()))
        db.commit()
        await safe_send(req['user_id'],("✅ افزایش موجودی شما تأیید شد." if decision=='yes' else "❌ درخواست افزایش موجودی شما رد شد.")+f"\nمبلغ: {money(req['amount'])} تومان")
        await safe_send(chat_id,"✅ درخواست بررسی شد."); return
    if data == "admin:gifts" and is_admin(uid):
        kb=inline([[("➕ ساخت کد هدیه","gift:add",None,"success")],[ ("📋 فهرست و ویرایش کدها","gift:list",None) ],[("🔴 بازگشت به مدیریت","admin:back",None,"danger")]])
        await safe_send(chat_id,"🎁 مدیریت کدهای هدیه:",kb); return
    if data == "admin:back" and is_admin(uid): await admin_panel(chat_id, uid); return
    if data == "gift:add" and is_admin(uid):
        set_state(uid,"gift_title"); await safe_send(chat_id,"نام کد هدیه را وارد کن؛ مثلاً یلدا ۴۰۵ گیفت:"); return
    if data == "gift:list" and is_admin(uid): await admin_gift_list(chat_id); return
    if data.startswith("gift:delete:") and is_admin(uid):
        gid=int(data.rsplit(":",1)[1]); db.execute("DELETE FROM gift_codes WHERE id=?",(gid,)); db.commit(); await safe_send(chat_id,"🗑 کد حذف شد."); return
    if data.startswith("gift:edit:") and is_admin(uid):
        gid=int(data.rsplit(":",1)[1]); g=db.execute("SELECT * FROM gift_codes WHERE id=?",(gid,)).fetchone()
        if not g: await safe_send(chat_id,"کد پیدا نشد."); return
        kb=inline([[("✏️ نام",f"gift:field:{gid}:title",None),("💰 جایزه",f"gift:field:{gid}:reward",None)],[("⏱ مهلت",f"gift:field:{gid}:duration",None),("👥 تعداد استفاده",f"gift:field:{gid}:limit",None)],[("🔴 بازگشت", "gift:list",None,"danger")]])
        await safe_send(chat_id,f"ویرایش کد `{g['code']}`؛ کدام بخش تغییر کند؟",kb); return
    if data.startswith("gift:field:") and is_admin(uid):
        _,_,gid,field=data.split(":"); labels={"title":"نام جدید کد را بفرست:","reward":"جایزه جدید را به تومان بفرست:","duration":"مهلت جدید به دقیقه (صفر=بدون محدودیت) را بفرست:","limit":"تعداد استفاده جدید (صفر=نامحدود) را بفرست:"}
        set_state(uid,"gift_edit_field",gift_id=int(gid),field=field); await safe_send(chat_id,labels.get(field,"مقدار جدید را بفرست:")); return
    if data.startswith("gift:use:"):
        code=data.split(":",2)[2].upper(); g=db.execute("SELECT * FROM gift_codes WHERE code=?",(code,)).fetchone()
        if not g: await safe_send(chat_id,"❌ کد هدیه پیدا نشد."); return
        if g['duration_minutes'] and (now()-datetime.strptime(g['created_at'],'%Y/%m/%d %H:%M:%S').replace(tzinfo=TIMEZONE)).total_seconds()>g['duration_minutes']*60:
            await safe_send(chat_id,"⏰ مهلت این کد به پایان رسیده است."); return
        if g['max_uses'] and g['used_count']>=g['max_uses']:
            await safe_send(chat_id,"ظرفیت استفاده از این کد تکمیل شده است."); return
        try:
            db.execute("INSERT INTO gift_redemptions(code_id,user_id,created_at) VALUES(?,?,?)",(g['id'],uid,stamp()))
        except sqlite3.IntegrityError:
            await safe_send(chat_id,"شما قبلاً از این کد استفاده کرده‌ای."); return
        db.execute("UPDATE gift_codes SET used_count=used_count+1 WHERE id=?",(g['id'],))
        db.execute("UPDATE users SET balance=balance+? WHERE user_id=?",(g['reward'],uid))
        db.execute("INSERT INTO ledger(user_id,amount,kind,note,created_at) VALUES(?,?,?,?,?)",(uid,g['reward'],'gift_code',code,stamp())); db.commit()
        await safe_send(chat_id,f"🎉 کد هدیه با موفقیت فعال شد!\n💰 {money(g['reward'])} تومان به موجودی شما اضافه شد."); return

    if data.startswith("support:"):
        if not is_admin(uid):
            await safe_send(chat_id, "⛔ دسترسی ندارید.")
            return
        parts = data.split(":")
        if len(parts) != 3:
            return
        action, ticket_text = parts[1], parts[2]
        try:
            ticket_id = int(ticket_text)
        except ValueError:
            return
        ticket = db.execute("SELECT * FROM support_messages WHERE id=?", (ticket_id,)).fetchone()
        if not ticket:
            await safe_send(chat_id, "پیام پشتیبانی پیدا نشد.")
            return
        if action == "reply":
            if ticket['status'] != 'open':
                await safe_send(chat_id, "این پیام قبلاً پاسخ داده شده یا حذف شده است.")
                return
            set_state(uid, "support_reply", ticket_id=ticket_id)
            await safe_send(chat_id, f"✍️ پاسخ پیام پشتیبانی شماره `{ticket_id}` را بنویسید.\nبرای لغو /cancel را بفرستید.")
            return
        if action == "user":
            await safe_send(chat_id, f"👤 *مشخصات کاربر پیام شماره {ticket_id}*\n\n{support_user_details(ticket['user_id'])}")
            return
        if action == "delete":
            if ticket['status'] == 'deleted':
                await safe_send(chat_id, "این پیام قبلاً حذف شده است.")
                return
            db.execute("UPDATE support_messages SET status='deleted' WHERE id=?", (ticket_id,))
            db.commit()
            # Remove the staff-side message when the installed Bale client exposes Message.delete.
            try:
                if callback.message and hasattr(callback.message, "delete"):
                    await callback.message.delete()
            except Exception as exc:
                print("Support message delete warning:", repr(exc))
            await safe_send(chat_id, f"🗑 پیام پشتیبانی شماره `{ticket_id}` از صف پشتیبانی حذف شد.")
            return

    if data == "admin:backup" and is_admin(uid):
        kb = inline([
            [("📥 دریافت بکاپ", "backup:download", None, "success")],
            [("📤 بارگذاری بکاپ", "backup:upload", None, "primary")],
            [("🔴 بازگشت", "admin:back", None, "danger")]
        ])
        await safe_send(chat_id, "💾 *مدیریت بکاپ دایمند پاکت*\n\nدریافت بکاپ: ارسال یک نسخه از دیتابیس فعلی.\nبارگذاری بکاپ: بازیابی اطلاعات از فایل دیتابیس قبلی.", kb)
        return
    if data == "backup:download" and is_admin(uid):
        try:
            await send_database_backup(chat_id)
        except Exception as exc:
            print("Backup create error:", repr(exc))
            await safe_send(chat_id, "❌ ساخت بکاپ ناموفق بود. دوباره تلاش کن.")
        return
    if data == "backup:upload" and is_admin(uid):
        set_state(uid, "backup_upload")
        await safe_send(chat_id, "📤 فایل بکاپ دیتابیس دایمند پاکت با پسوند `.db` را همین‌جا ارسال کن.\nفایل باید از بخش دریافت بکاپ همین ربات تهیه شده باشد. برای لغو /cancel را بفرست.")
        return
    if data == "admin:roles":
        if not is_owner(uid):
            await safe_send(chat_id, "⛔ دسترسی ندارید.")
            return
        set_state(uid, "role_target")
        await safe_send(chat_id, "🆔 آیدی عددی کاربری را که می‌خواهی نقشش را تغییر بدهی ارسال کن:")
        return
    if data == "admin:min_withdraw" and is_admin(uid):
        set_state(uid, "min_withdraw")
        await safe_send(chat_id, f"💸 حداقل برداشت فعلی: {money(get_min_withdraw())} تومان\nمبلغ جدید را به تومان وارد کن:")
        return
    if data == "role:cancel" and is_owner(uid):
        clear_state(uid)
        await safe_send(chat_id, "عملیات تغییر نقش لغو شد.")
        return
    if data.startswith("role:set:"):
        if not is_owner(uid):
            await safe_send(chat_id, "⛔ دسترسی ندارید.")
            return
        try:
            _, _, target_text, role = data.split(":")
            target_id = int(target_text)
        except Exception:
            await safe_send(chat_id, "درخواست تغییر نقش نامعتبر است.")
            return
        if target_id in ADMIN_IDS or role not in ("operator", "user"):
            await safe_send(chat_id, "این تغییر نقش مجاز نیست.")
            return
        if role == "operator":
            db.execute("INSERT OR REPLACE INTO staff_roles(user_id,role,created_at,created_by) VALUES(?,?,?,?)", (target_id, "operator", stamp(), uid))
            result_label = "اپراتور"
        else:
            db.execute("DELETE FROM staff_roles WHERE user_id=?", (target_id,))
            result_label = "کاربر عادی"
        db.commit()
        clear_state(uid)
        await safe_send(chat_id, f"✅ نقش کاربر `{target_id}` به *{result_label}* تغییر کرد.")
        try:
            await safe_send(target_id, f"🎭 نقش حساب شما در دایمند پاکت به «{result_label}» تغییر کرد.")
        except Exception:
            pass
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
        elif data == "admin:topups":
            await admin_topups(chat_id)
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
            await admin_panel(chat_id, uid)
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


# -------------------- RENDER WEB SERVICE HEALTH SERVER --------------------
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Diamond Pocket bot is running")

    def log_message(self, format, *args):
        pass


def start_health_server():
    port = int(os.environ.get("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Health server listening on port {port}")


# -------------------- START --------------------
if __name__ == "__main__":
    if not BOT_TOKEN or BOT_TOKEN == "PASTE_YOUR_BALE_BOT_TOKEN_HERE":
        print("لطفاً ابتدا BOT_TOKEN را در ابتدای فایل وارد کن.")
    else:
        init_db()
        start_health_server()
        print("Diamond Pocket is running...")
        bot.run()

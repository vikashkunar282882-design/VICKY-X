import os
import time
import sqlite3
import threading
import asyncio
import telebot
from telebot import types

# ==========================================================
#   SHIVAM X SULTAN M2M BOT  —  CONFIG (यहाँ अपनी ID डालें)
# ==========================================================
BOT_TOKEN = "9255980479:AAGEbN6tTM-WALKanxl4Xpvh4MZ8VrP3vBw"

# दोनों Owners के Usernames (हटाए नहीं गए हैं)
OWNER_1_USERNAME = "@VVIPSHIVAM0099"
OWNER_2_USERNAME = "@SULTANxBHAI"

# Owner के numeric Telegram User IDs (कमांड/पैनल एक्सेस के लिए)
OWNER_IDS = [8959877587, 8923985884]

# Telethon Userbot credentials (अगर आप Pyrogram/Telethon सेशंस जोड़ते हैं)
API_ID = 32947209
API_HASH = "e2015a5e5bbdaa2845df967791da2d45"
SESSIONS_DIR = "sessions"  # इस फोल्डर में अपनी .session फाइल्स रखें

# ==========================================================
#   PLANS CONFIG (पैसे और समय)
# ==========================================================
PLANS = {
    "3h":  {"label": "⚡ 3 HRS - 39 RS (TRUST)", "price": 39,  "seconds": 3 * 3600},
    "1d":  {"label": "🔥 1 DAY - 99 RS",          "price": 99,  "seconds": 1 * 86400},
    "10d": {"label": "💎 10 DAYS - 399 RS",       "price": 399, "seconds": 10 * 86400},
    "30d": {"label": "👑 30 DAYS - 799 RS",       "price": 799, "seconds": 30 * 86400},
}

# ==========================================================
#   DATABASE SETUP (SQLite)
# ==========================================================
DB_FILE = "m2m_bot.db"

def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        plan_key TEXT,
        expiry_ts REAL DEFAULT 0,
        expired_notified INTEGER DEFAULT 0
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS broadcasts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at REAL
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS broadcast_seen (
        broadcast_id INTEGER,
        user_id INTEGER,
        PRIMARY KEY (broadcast_id, user_id)
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        plan_key TEXT,
        utr TEXT,
        photo_file_id TEXT,
        status TEXT DEFAULT 'pending'
    )""")
    # Default Owners in settings
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('owner_1', ?)", (OWNER_1_USERNAME,))
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('owner_2', ?)", (OWNER_2_USERNAME,))
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('active_contact', ?)", (OWNER_1_USERNAME,))
    conn.commit()
    conn.close()

def get_setting(key, default=""):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key=?", (key,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else default

def set_setting(key, value):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()

def is_owner(user_id):
    return user_id in OWNER_IDS

def has_access(user_id):
    if is_owner(user_id):
        return True
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT expiry_ts FROM users WHERE user_id=?", (user_id,))
    row = c.fetchone()
    conn.close()
    return bool(row and row[0] > time.time())

def grant_access(user_id, plan_key, duration_sec):
    expiry = time.time() + duration_sec
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("""INSERT INTO users (user_id, plan_key, expiry_ts, expired_notified)
                 VALUES (?, ?, ?, 0)
                 ON CONFLICT(user_id) DO UPDATE SET
                 plan_key=excluded.plan_key,
                 expiry_ts=excluded.expiry_ts,
                 expired_notified=0""", (user_id, plan_key, expiry))
    conn.commit()
    conn.close()
    return expiry

def register_user(user):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO users (user_id, username) VALUES (?, ?)",
              (user.id, f"@{user.username}" if user.username else str(user.id)))
    conn.commit()
    conn.close()

def get_all_users():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT user_id FROM users")
    rows = [r[0] for r in c.fetchall()]
    conn.close()
    return rows

init_db()
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

# Stop flags for multi-account tasks
STOP_FLAGS = {
    "m2m": False,
    "reaction": False,
    "vc": False,
}

# Temporary states
USER_STATE = {}

# ==========================================================
#   KEYBOARDS
# ==========================================================
def no_access_markup():
    m = types.InlineKeyboardMarkup(row_width=1)
    for k, p in PLANS.items():
        m.add(types.InlineKeyboardButton(p["label"], callback_data=f"buy_{k}"))
    o1 = get_setting("owner_1", OWNER_1_USERNAME).lstrip("@")
    o2 = get_setting("owner_2", OWNER_2_USERNAME).lstrip("@")
    m.row(
        types.InlineKeyboardButton("👑 Contact Owner 1", url=f"https://t.me/{o1}"),
        types.InlineKeyboardButton("👑 Contact Owner 2", url=f"https://t.me/{o2}"),
    )
    return m

def main_menu_markup(user_id):
    m = types.InlineKeyboardMarkup(row_width=2)
    m.add(
        types.InlineKeyboardButton("📢 Channel Join / M2M", callback_data="act_m2m"),
        types.InlineKeyboardButton("❤️ Multi Reaction", callback_data="act_reaction"),
    )
    m.add(
        types.InlineKeyboardButton("🎙️ VC Join + Hand Up", callback_data="act_vc"),
        types.InlineKeyboardButton("📅 Schedule VC + Hand Up", callback_data="act_vc_schedule"),
    )
    # हर चीज़ के नीचे STOP बटन
    m.add(
        types.InlineKeyboardButton("🛑 STOP ALL / REACTION / VC", callback_data="act_stop_all")
    )
    m.add(
        types.InlineKeyboardButton("⏳ My Plan Status", callback_data="my_plan")
    )
    # केवल Owner को दिखने वाले Extra Buttons
    if is_owner(user_id):
        m.add(
            types.InlineKeyboardButton("📸 Broadcast (Photo+Text)", callback_data="own_broadcast"),
            types.InlineKeyboardButton("💳 Set QR Code", callback_data="own_set_qr"),
        )
        m.add(
            types.InlineKeyboardButton("👑 Switch Owner Contact", callback_data="own_switch_owner"),
            types.InlineKeyboardButton("👥 Active Users", callback_data="own_users"),
        )
    return m

def stop_markup(target="all"):
    m = types.InlineKeyboardMarkup()
    m.add(types.InlineKeyboardButton("🛑 STOP", callback_data=f"act_stop_{target}"))
    return m

# ==========================================================
#   AUTO-EXPIRY CHECKER (3H / 1D / 10D / 30D)
# ==========================================================
def expiry_watcher():
    while True:
        try:
            now = time.time()
            conn = sqlite3.connect(DB_FILE)
            c = conn.cursor()
            c.execute("""SELECT user_id, plan_key FROM users
                         WHERE expiry_ts > 0 AND expiry_ts <= ? AND expired_notified = 0""", (now,))
            expired_users = c.fetchall()
            for uid, pkey in expired_users:
                c.execute("UPDATE users SET expiry_ts=0, expired_notified=1 WHERE user_id=?", (uid,))
                plan_name = PLANS.get(pkey, {}).get("label", "Plan")
                try:
                    bot.send_message(
                        uid,
                        f"⚠️ <b>आपका प्लान खत्म हो गया है!</b>\n\n"
                        f"Plan: <b>{plan_name}</b>\n"
                        f"दोबारा Access लेने के लिए नीचे से नया प्लान चुनें या Owner को DM करें।",
                        reply_markup=no_access_markup()
                    )
                except Exception:
                    pass
            conn.commit()
            conn.close()
        except Exception as e:
            print("Expiry watcher error:", e)
        time.sleep(30)

# ==========================================================
#   /start COMMAND
# ==========================================================
@bot.message_handler(commands=["start"])
def cmd_start(message):
    register_user(message.from_user)
    uid = message.from_user.id
    o1 = get_setting("owner_1", OWNER_1_USERNAME)
    o2 = get_setting("owner_2", OWNER_2_USERNAME)

    header = (
        f"🔥 <b>SHIVAM X SULTAN M2M BOT</b> 🔥\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👑 Owner 1: {o1}\n"
        f"👑 Owner 2: {o2}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
    )

    if not has_access(uid):
        bot.send_message(
            message.chat.id,
            header +
            "⛔ <b>आपके पास Access नहीं है!</b>\n\n"
            "Access लेने के लिए नीचे दिए गए प्लान चुनें (3 घंटे का ट्रस्ट प्लान भी उपलब्ध है) "
            "या सीधे Owner से संपर्क करें:",
            reply_markup=no_access_markup()
        )
        return

    bot.send_message(
        message.chat.id,
        header + "✅ <b>Access Active!</b> नीचे से अपना काम चुनें:",
        reply_markup=main_menu_markup(uid)
    )

# ==========================================================
#   PAYMENT & QR CODE FLOW
# ==========================================================
@bot.callback_query_handler(func=lambda c: c.data.startswith("buy_"))
def cb_buy_plan(call):
    plan_key = call.data.replace("buy_", "")
    plan = PLANS.get(plan_key)
    if not plan:
        return
    uid = call.from_user.id
    USER_STATE[uid] = {"step": "wait_payment_proof", "plan_key": plan_key}
    qr_file_id = get_setting("qr_file_id", "")

    caption = (
        f"💳 <b>{plan['label']}</b>\n"
        f"Amount: <b>₹{plan['price']}</b>\n\n"
        "1️⃣ ऊपर दिए गए QR पर पेमेंट करें।\n"
        "2️⃣ पेमेंट होने के बाद <b>Payment Screenshot (Photo)</b> भेजें और caption में <b>UTR Number</b> लिखें (या फोटो के बाद UTR भेजें)।\n"
        "3️⃣ Owner Confirm करते ही आपको तुरंत Access मिल जाएगा!"
    )
    if qr_file_id:
        bot.send_photo(call.message.chat.id, qr_file_id, caption=caption)
    else:
        bot.send_message(
            call.message.chat.id,
            caption + "\n\n⚠️ <i>(Owner ने अभी QR कोड सेट नहीं किया है — कृपया Owner से संपर्क करें।)</i>",
            reply_markup=no_access_markup()
        )
    bot.answer_callback_query(call.id)

@bot.message_handler(content_types=["photo"])
def handle_photos(message):
    uid = message.from_user.id
    state = USER_STATE.get(uid, {})

    # Owner setting QR code
    if is_owner(uid) and state.get("step") == "set_qr":
        file_id = message.photo[-1].file_id
        set_setting("qr_file_id", file_id)
        USER_STATE.pop(uid, None)
        bot.reply_to(message, "✅ <b>QR Code सफलतापूर्वक सेव हो गया है!</b>")
        return

    # Owner sending Broadcast Photo + Caption
    if is_owner(uid) and state.get("step") == "broadcast":
        file_id = message.photo[-1].file_id
        caption = message.caption or ""
        USER_STATE.pop(uid, None)
        send_broadcast_to_all(file_id=file_id, text=caption, owner_chat_id=message.chat.id)
        return

    # User sending Payment Proof Photo
    if state.get("step") == "wait_payment_proof":
        plan_key = state["plan_key"]
        photo_id = message.photo[-1].file_id
        utr = (message.caption or "").strip()
        if utr:
            submit_payment_to_owners(uid, plan_key, photo_id, utr, message.chat.id)
            USER_STATE.pop(uid, None)
        else:
            USER_STATE[uid] = {"step": "wait_utr", "plan_key": plan_key, "photo_id": photo_id}
            bot.reply_to(message, "✅ फोटो मिल गई! अब अपना <b>UTR Number</b> टाइप करके भेजें:")
        return

@bot.message_handler(func=lambda m: USER_STATE.get(m.from_user.id, {}).get("step") == "wait_utr")
def handle_utr_text(message):
    uid = message.from_user.id
    state = USER_STATE.pop(uid)
    utr = message.text.strip()
    submit_payment_to_owners(uid, state["plan_key"], state["photo_id"], utr, message.chat.id)

def submit_payment_to_owners(user_id, plan_key, photo_id, utr, user_chat_id):
    plan = PLANS[plan_key]
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT INTO payments (user_id, plan_key, utr, photo_file_id) VALUES (?, ?, ?, ?)",
              (user_id, plan_key, utr, photo_id))
    pay_id = c.lastrowid
    conn.commit()
    conn.close()

    bot.send_message(user_chat_id, "⏳ <b>आपका पेमेंट प्रूफ Owner को भेज दिया गया है।</b> Confirm होते ही आपको Access मिल जाएगा!")

    m = types.InlineKeyboardMarkup()
    m.row(
        types.InlineKeyboardButton("✅ Approve", callback_data=f"pay_ok_{pay_id}"),
        types.InlineKeyboardButton("❌ Reject", callback_data=f"pay_no_{pay_id}"),
    )
    info = (
        f"💰 <b>नया पेमेंट Request (#{pay_id})</b>\n"
        f"User ID: <code>{user_id}</code>\n"
        f"Plan: <b>{plan['label']}</b>\n"
        f"UTR: <code>{utr}</code>"
    )
    for oid in OWNER_IDS:
        try:
            bot.send_photo(oid, photo_id, caption=info, reply_markup=m)
        except Exception:
            pass

@bot.callback_query_handler(func=lambda c: c.data.startswith("pay_ok_") or c.data.startswith("pay_no_"))
def cb_payment_decision(call):
    if not is_owner(call.from_user.id):
        return
    approve = call.data.startswith("pay_ok_")
    pay_id = int(call.data.split("_")[-1])

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT user_id, plan_key, status FROM payments WHERE id=?", (pay_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return
    uid, plan_key, status = row
    if status != "pending":
        conn.close()
        bot.answer_callback_query(call.id, "Already processed!")
        return

    new_status = "approved" if approve else "rejected"
    c.execute("UPDATE payments SET status=? WHERE id=?", (new_status, pay_id))
    conn.commit()
    conn.close()

    if approve:
        plan = PLANS[plan_key]
        grant_access(uid, plan_key, plan["seconds"])
        bot.send_message(
            uid,
            f"🎉 <b>Payment Confirmed!</b>\nआपको <b>{plan['label']}</b> का Access मिल गया है।",
            reply_markup=main_menu_markup(uid)
        )
        bot.answer_callback_query(call.id, "✅ Approved & Access Granted!")
    else:
        bot.send_message(uid, "❌ आपका पेमेंट प्रूफ Reject कर दिया गया है। सही UTR/फोटो के साथ दोबारा ट्राई करें या Owner को DM करें।")
        bot.answer_callback_query(call.id, "❌ Rejected")

# ==========================================================
#   OWNER BROADCAST (PHOTO + TEXT) & "देख लिया" COUNTER
# ==========================================================
@bot.callback_query_handler(func=lambda c: c.data == "own_broadcast")
def cb_owner_broadcast(call):
    if not is_owner(call.from_user.id):
        return
    USER_STATE[call.from_user.id] = {"step": "broadcast"}
    bot.send_message(
        call.message.chat.id,
        "📸 <b>Broadcast भेजें:</b>\nअब एक <b>Photo (caption के साथ)</b> या सिर्फ <b>Text Message</b> भेजें। "
        "हर यूज़र के पास नीचे <b>✅ देख लिया</b> बटन जाएगा और आपको गिनती मिलेगी!"
    )
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: is_owner(m.from_user.id) and USER_STATE.get(m.from_user.id, {}).get("step") == "broadcast")
def handle_broadcast_text(message):
    USER_STATE.pop(message.from_user.id, None)
    send_broadcast_to_all(file_id=None, text=message.text, owner_chat_id=message.chat.id)

def send_broadcast_to_all(file_id, text, owner_chat_id):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT INTO broadcasts (created_at) VALUES (?)", (time.time(),))
    bid = c.lastrowid
    conn.commit()
    conn.close()

    seen_btn = types.InlineKeyboardMarkup()
    seen_btn.add(types.InlineKeyboardButton("✅ देख लिया", callback_data=f"seen_{bid}"))

    sent = 0
    for uid in get_all_users():
        try:
            if file_id:
                bot.send_photo(uid, file_id, caption=text, reply_markup=seen_btn)
            else:
                bot.send_message(uid, text, reply_markup=seen_btn)
            sent += 1
        except Exception:
            pass
    bot.send_message(owner_chat_id, f"✅ Broadcast #{bid} <b>{sent}</b> यूज़र्स को भेजा गया!")

@bot.callback_query_handler(func=lambda c: c.data.startswith("seen_"))
def cb_seen_broadcast(call):
    bid = int(call.data.split("_")[1])
    uid = call.from_user.id
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO broadcast_seen (broadcast_id, user_id) VALUES (?, ?)", (bid, uid))
    inserted = c.rowcount > 0
    c.execute("SELECT COUNT(*) FROM broadcast_seen WHERE broadcast_id=?", (bid,))
    total_seen = c.fetchone()[0]
    conn.commit()
    conn.close()

    bot.answer_callback_query(call.id, "✅ आपने देख लिया!")
    if inserted:
        for oid in OWNER_IDS:
            try:
                bot.send_message(oid, f"👁️ Broadcast #{bid} — अब तक <b>{total_seen}</b> बंदों ने देख लिया है।")
            except Exception:
                pass

# ==========================================================
#   OWNER TOOLS (SET QR / SWITCH OWNER / USERS)
# ==========================================================
@bot.callback_query_handler(func=lambda c: c.data == "own_set_qr")
def cb_set_qr(call):
    if not is_owner(call.from_user.id):
        return
    USER_STATE[call.from_user.id] = {"step": "set_qr"}
    bot.send_message(call.message.chat.id, "💳 अब अपना <b>Paytm / UPI QR Code फोटो</b> भेजें:")
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data == "own_switch_owner")
def cb_switch_owner(call):
    if not is_owner(call.from_user.id):
        return
    USER_STATE[call.from_user.id] = {"step": "update_owner_2"}
    o1 = get_setting("owner_1", OWNER_1_USERNAME)
    o2 = get_setting("owner_2", OWNER_2_USERNAME)
    bot.send_message(
        call.message.chat.id,
        f"Current Owner 1 (Permanent): {o1}\nCurrent Owner 2: {o2}\n\n"
        "Owner 2 का नया @username भेजें (अगर बदलना हो):"
    )
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: is_owner(m.from_user.id) and USER_STATE.get(m.from_user.id, {}).get("step") == "update_owner_2")
def handle_update_owner2(message):
    new_u = message.text.strip()
    if not new_u.startswith("@"):
        new_u = "@" + new_u
    set_setting("owner_2", new_u)
    USER_STATE.pop(message.from_user.id, None)
    bot.reply_to(message, f"✅ Owner 2 अपडेट हो गया: <b>{new_u}</b>")

@bot.callback_query_handler(func=lambda c: c.data == "own_users")
def cb_own_users(call):
    if not is_owner(call.from_user.id):
        return
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM users WHERE expiry_ts > ?", (time.time(),))
    active = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM users")
    total = c.fetchone()[0]
    conn.close()
    bot.answer_callback_query(call.id, f"Total: {total} | Active Paid: {active}", show_alert=True)

# ==========================================================
#   USER ACTIONS: M2M (LEAVE & REJOIN), REACTION, VC + HAND UP
# ==========================================================
@bot.callback_query_handler(func=lambda c: c.data == "my_plan")
def cb_my_plan(call):
    uid = call.from_user.id
    if is_owner(uid):
        bot.answer_callback_query(call.id, "👑 आप Owner हैं — Unlimited Access!", show_alert=True)
        return
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT plan_key, expiry_ts FROM users WHERE user_id=?", (uid,))
    row = c.fetchone()
    conn.close()
    if not row or row[1] <= time.time():
        bot.answer_callback_query(call.id, "⚠️ कोई Active प्लान नहीं है।", show_alert=True)
        return
    left_sec = int(row[1] - time.time())
    hrs, rem = divmod(left_sec, 3600)
    mins = rem // 60
    bot.answer_callback_query(call.id, f"⏳ बाकी समय: {hrs}h {mins}m", show_alert=True)

@bot.callback_query_handler(func=lambda c: c.data.startswith("act_stop_"))
def cb_stop(call):
    target = call.data.replace("act_stop_", "")
    if target == "all":
        for k in STOP_FLAGS:
            STOP_FLAGS[k] = True
    else:
        STOP_FLAGS[target] = True
    bot.answer_callback_query(call.id, "🛑 रोक दिया गया!", show_alert=True)

@bot.callback_query_handler(func=lambda c: c.data == "act_m2m")
def cb_act_m2m(call):
    if not has_access(call.from_user.id):
        bot.answer_callback_query(call.id, "⛔ Access नहीं है!", show_alert=True)
        return
    STOP_FLAGS["m2m"] = False
    USER_STATE[call.from_user.id] = {"step": "m2m_channel"}
    bot.send_message(
        call.message.chat.id,
        "📢 <b>Channel Join / M2M (Leave & Rejoin Enabled)</b>\n"
        "चैनल का <code>@username</code> या Invite Link भेजें।\n"
        "<i>(अगर ID पहले से Join है तो बोट पहले Leave करेगा फिर दोबारा Join करेगा — दिन में जितनी बार चाहो!)</i>",
        reply_markup=stop_markup("m2m")
    )
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: USER_STATE.get(m.from_user.id, {}).get("step") == "m2m_channel")
def handle_m2m_channel(message):
    channel = message.text.strip()
    USER_STATE.pop(message.from_user.id, None)
    bot.send_message(
        message.chat.id,
        f"🔄 <b>M2M Started:</b> {channel}\nLeave → Rejoin प्रोसेस चल रहा है...",
        reply_markup=stop_markup("m2m")
    )
    # यहाँ अपने Telethon/Pyrogram sessions से leave_and_rejoin(channel) चलाएँ
    # हर iteration में STOP_FLAGS["m2m"] चेक करें

@bot.callback_query_handler(func=lambda c: c.data == "act_reaction")
def cb_act_reaction(call):
    if not has_access(call.from_user.id):
        bot.answer_callback_query(call.id, "⛔ Access नहीं है!", show_alert=True)
        return
    STOP_FLAGS["reaction"] = False
    bot.send_message(
        call.message.chat.id,
        "❤️ <b>Multiple Reaction Mode</b>\nपोस्ट लिंक भेजें — रोकने के लिए नीचे STOP बटन दबाएँ:",
        reply_markup=stop_markup("reaction")
    )
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data in ("act_vc", "act_vc_schedule"))
def cb_act_vc(call):
    if not has_access(call.from_user.id):
        bot.answer_callback_query(call.id, "⛔ Access नहीं है!", show_alert=True)
        return
    STOP_FLAGS["vc"] = False
    mode = "Schedule VC + Hand Up" if call.data == "act_vc_schedule" else "VC Join + Hand Up"
    bot.send_message(
        call.message.chat.id,
        f"🎙️ <b>{mode}</b>\n"
        "चैनल/ग्रुप का <code>@username</code> भेजें।\n"
        "<i>(1 ID होगी तब भी VC Join करेगी और Hand Up करेगी!)</i>",
        reply_markup=stop_markup("vc")
    )
    bot.answer_callback_query(call.id)

# ==========================================================
#   START BOT
# ==========================================================
if __name__ == "__main__":
    threading.Thread(target=expiry_watcher, daemon=True).start()
    print("SHIVAM X SULTAN M2M BOT is running...")
    bot.infinity_polling(skip_pending=True)

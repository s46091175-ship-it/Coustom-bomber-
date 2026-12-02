# -*- coding: utf-8 -*-
"""
LUFFY SMS API BOT — uses https://coustom-sms-bomber.onrender.com
Features: credits, force-join, admin/owner panel, redeem, referral, blast via API
"""
import asyncio
import json
import os
import time
import logging
import random
import string
from datetime import datetime

import aiohttp
from aiogram import Bot, Dispatcher, F, Router
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.exceptions import TelegramBadRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("LuffyApiBot")

# ================== CONFIG (EDIT THESE) ==================
MAIN_OWNER = 8272317035
SUPER_ADMIN_NAME = "@LUFFY_49"
SUPER_ADMIN_LINK = "https://t.me/LUFFY_49"
SUPER_ADMINS = [8272317035]

BOT_TOKEN = "PUT_YOUR_BOT_TOKEN_HERE"
LOG_CHANNEL_ID = -1004424401054

API_BASE = "https://coustom-sms-bomber.onrender.com"
API_KEY = "Demo_free_leak"

_DATA_FILE = "bot_data.json"
_VERSION = "API-BOT v1.0"

# ========================================================

R = Router()

class S(StatesGroup):
    send_number = State()
    send_message = State()
    send_count = State()
    redeem_code = State()
    ban_user = State()
    unban_user = State()
    broadcast = State()
    fj_add_channel = State()
    fj_add_link = State()
    add_credits_uid = State()
    add_credits_amount = State()
    deduct_credits_uid = State()
    deduct_credits_amount = State()
    gen_redeem_credits = State()
    gen_redeem_uses = State()
    set_ref_credits = State()
    add_admin = State()

USER_BUSY = set()

def _default():
    return {
        "owners": [MAIN_OWNER],
        "admins": [],
        "banned": [],
        "free_mode": False,
        "approved": [],
        "users": {},
        "stats": {"total_sent": 0, "total_failed": 0},
        "force_join": {"enabled": False, "channels": []},
        "redeem_codes": {},
        "settings": {"ref_credits": 3},
        "activity_log": [],
    }

def load():
    if os.path.exists(_DATA_FILE):
        try:
            with open(_DATA_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            base = _default()
            for k, v in base.items():
                if k not in d:
                    d[k] = v
            if MAIN_OWNER not in d.get("owners", []):
                d["owners"].insert(0, MAIN_OWNER)
            return d
        except Exception as e:
            log.error(f"load: {e}")
    d = _default()
    save(d)
    return d

def save(d):
    with open(_DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)

def reg_user(uid, name, d):
    k = str(uid)
    if k not in d["users"]:
        d["users"][k] = {
            "name": name, "uses": 0, "credits": 0,
            "joined_at": int(time.time()), "refer_code": None, "referred_by": None,
        }
        return True
    return False

def is_owner(uid, d):
    return uid in d.get("owners", []) or uid in SUPER_ADMINS

def is_admin(uid, d):
    return is_owner(uid, d) or uid in d.get("admins", [])

def is_banned(uid, d):
    return uid in d.get("banned", [])

def can_use(uid, d):
    if is_banned(uid, d):
        return False
    if is_admin(uid, d):
        return True
    if d.get("free_mode"):
        return True
    if uid in d.get("approved", []):
        return True
    return False

def credits(uid, d):
    return d.get("users", {}).get(str(uid), {}).get("credits", 0)

def add_credits(uid, amount, d):
    k = str(uid)
    if k not in d["users"]:
        d["users"][k] = {"credits": 0, "name": str(uid), "uses": 0}
    d["users"][k]["credits"] = d["users"][k].get("credits", 0) + amount

def deduct_credits(uid, amount, d):
    k = str(uid)
    cur = d.get("users", {}).get(k, {}).get("credits", 0)
    if cur >= amount:
        d["users"][k]["credits"] = cur - amount
        return True
    return False

def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=c) for t, c in row]
        for row in rows
    ])

def user_home_text(uid, d):
    c = credits(uid, d)
    return (
        f"💀 <b>LUFFY SMS BOT</b> {_VERSION}\n\n"
        f"💳 Credits: <b>{c}</b>\n"
        f"👤 {SUPER_ADMIN_NAME}\n\n"
        f"API-powered SMS blast.\n"
        f"Use buttons below."
    )

def user_kb():
    return kb(
        [("🚀 Start Blast", "user:blast"), ("💳 Credits", "user:credits")],
        [("🎁 Redeem", "user:redeem"), ("👥 Refer", "user:refer")],
        [("📊 Stats", "user:stats"), ("ℹ️ Info", "user:info")],
    )

def owner_kb(d):
    fm = "ON" if d.get("free_mode") else "OFF"
    fj = "ON" if d.get("force_join", {}).get("enabled") else "OFF"
    return kb(
        [("🚀 Blast", "user:blast"), ("💳 Add Credits", "owner:addcred")],
        [("➖ Deduct Credits", "owner:deduct"), ("🎁 Gen Redeem", "owner:redeem")],
        [("👤 Add Admin", "owner:addadmin"), ("🚫 Ban", "owner:ban")],
        [("✅ Unban", "owner:unban"), (f"🆓 Free Mode: {fm}", "owner:freemode")],
        [(f"📣 Force Join: {fj}", "owner:fj"), ("📢 Broadcast", "owner:broadcast")],
        [("📊 Stats", "owner:stats"), ("🏠 Home", "user:home")],
    )

async def check_member(bot, uid, channel_id):
    try:
        m = await bot.get_chat_member(int(str(channel_id).strip()), uid)
        return m.status in ("member", "administrator", "creator")
    except Exception:
        return False

async def joined_all(bot, uid, d):
    if is_owner(uid, d):
        return True, []
    fj = d.get("force_join", {})
    if not fj.get("enabled"):
        return True, []
    missing = []
    for ch in fj.get("channels", []):
        cid = ch.get("id")
        if cid and not await check_member(bot, uid, cid):
            missing.append(ch)
    return (len(missing) == 0), missing

def fj_kb(missing):
    rows = []
    for ch in missing:
        link = ch.get("link") or f"https://t.me/{str(ch.get('id','')).lstrip('@')}"
        rows.append([InlineKeyboardButton(text=f"Join {ch.get('title', 'Channel')}", url=link)])
    rows.append([InlineKeyboardButton(text="✅ I Joined", callback_data="user:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

async def api_send(number: str, message: str, count: int) -> dict:
    from urllib.parse import quote
    url = (
        f"{API_BASE}/api/send"
        f"?api_key={quote(API_KEY)}"
        f"&number={quote(number)}"
        f"&message={quote(message)}"
        f"&count={count}"
        f"&speed=medium"
    )
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(url, timeout=aiohttp.ClientTimeout(total=60)) as r:
                data = await r.json(content_type=None)
                return {"http": r.status, **(data if isinstance(data, dict) else {"ok": False})}
    except Exception as e:
        return {"ok": False, "error": str(e)}

# ---------- START ----------
@R.message(CommandStart())
async def start(msg: Message, state: FSMContext):
    await state.clear()
    d = load()
    uid = msg.from_user.id
    reg_user(uid, msg.from_user.full_name or str(uid), d)
    # referral
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) > 1 and parts[1].startswith("REF"):
        code = parts[1].strip()
        for us, ud in d.get("users", {}).items():
            if ud.get("refer_code") == code and int(us) != uid and not d["users"][str(uid)].get("referred_by"):
                ref = d.get("settings", {}).get("ref_credits", 3)
                add_credits(uid, ref, d)
                add_credits(int(us), ref, d)
                d["users"][str(uid)]["referred_by"] = int(us)
                break
    save(d)

    if is_banned(uid, d):
        await msg.answer("⛔ You are banned.")
        return

    ok, missing = await joined_all(msg.bot, uid, d)
    if not ok:
        await msg.answer("🔒 <b>Force Join required</b>\nJoin channels then tap Home.", reply_markup=fj_kb(missing), parse_mode="HTML")
        return

    if is_owner(uid, d):
        await msg.answer(f"👑 <b>Owner Panel</b>\n{_VERSION}", reply_markup=owner_kb(d), parse_mode="HTML")
        return
    if not can_use(uid, d):
        await msg.answer(f"⛔ Access locked.\nContact {SUPER_ADMIN_NAME}", parse_mode="HTML")
        return
    await msg.answer(user_home_text(uid, d), reply_markup=user_kb(), parse_mode="HTML")

@R.callback_query(F.data == "user:home")
async def cb_home(cq: CallbackQuery, state: FSMContext):
    await state.clear()
    d = load()
    uid = cq.from_user.id
    ok, missing = await joined_all(cq.bot, uid, d)
    if not ok:
        await cq.message.edit_text("🔒 Force Join required", reply_markup=fj_kb(missing), parse_mode="HTML")
        return
    if is_owner(uid, d):
        await cq.message.edit_text(f"👑 <b>Owner Panel</b>\n{_VERSION}", reply_markup=owner_kb(d), parse_mode="HTML")
        return
    if not can_use(uid, d):
        await cq.message.edit_text("⛔ No access")
        return
    await cq.message.edit_text(user_home_text(uid, d), reply_markup=user_kb(), parse_mode="HTML")

@R.callback_query(F.data == "user:credits")
async def cb_credits(cq: CallbackQuery):
    d = load()
    await cq.answer(f"Credits: {credits(cq.from_user.id, d)}", show_alert=True)

@R.callback_query(F.data == "user:info")
async def cb_info(cq: CallbackQuery):
    await cq.message.edit_text(
        f"ℹ️ <b>LUFFY SMS BOT</b> {_VERSION}\n\n"
        f"Powered by API\nDev: <a href='{SUPER_ADMIN_LINK}'>{SUPER_ADMIN_NAME}</a>",
        reply_markup=kb([("🔙 Back", "user:home")]),
        parse_mode="HTML",
        disable_web_page_preview=True,
    )

@R.callback_query(F.data == "user:stats")
async def cb_stats(cq: CallbackQuery):
    d = load()
    u = d["users"].get(str(cq.from_user.id), {})
    st = d.get("stats", {})
    await cq.message.edit_text(
        f"📊 <b>Your Stats</b>\n\n"
        f"Credits: <b>{u.get('credits', 0)}</b>\n"
        f"SMS sent: <b>{u.get('uses', 0)}</b>\n"
        f"Bot total: <b>{st.get('total_sent', 0)}</b>",
        reply_markup=kb([("🔙 Back", "user:home")]),
        parse_mode="HTML",
    )

@R.callback_query(F.data == "user:refer")
async def cb_refer(cq: CallbackQuery):
    d = load()
    uid = cq.from_user.id
    k = str(uid)
    code = d["users"].get(k, {}).get("refer_code")
    if not code:
        code = "REF" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
        d["users"].setdefault(k, {})["refer_code"] = code
        save(d)
    me = await cq.bot.get_me()
    ref = d.get("settings", {}).get("ref_credits", 3)
    await cq.message.edit_text(
        f"👥 <b>Referral</b>\n\nCode: <code>{code}</code>\n"
        f"Link: https://t.me/{me.username}?start={code}\n\n"
        f"Each referral: <b>{ref}</b> credits",
        reply_markup=kb([("🔙 Back", "user:home")]),
        parse_mode="HTML",
    )

@R.callback_query(F.data == "user:redeem")
async def cb_redeem(cq: CallbackQuery, state: FSMContext):
    await state.set_state(S.redeem_code)
    await cq.message.edit_text("🎁 Redeem code bhejo:", reply_markup=kb([("Cancel", "user:home")]))

@R.message(S.redeem_code)
async def redeem_done(msg: Message, state: FSMContext):
    d = load()
    uid = msg.from_user.id
    code = (msg.text or "").strip().upper()
    await state.clear()
    codes = d.get("redeem_codes", {})
    if code not in codes or codes[code].get("uses_left", 0) <= 0:
        await msg.answer("❌ Invalid/expired code", reply_markup=kb([("Home", "user:home")]))
        return
    if uid in codes[code].get("used_by", []):
        await msg.answer("❌ Already used", reply_markup=kb([("Home", "user:home")]))
        return
    amt = codes[code]["credits"]
    add_credits(uid, amt, d)
    codes[code]["uses_left"] -= 1
    codes[code].setdefault("used_by", []).append(uid)
    save(d)
    await msg.answer(f"✅ +{amt} credits!\nBalance: <b>{credits(uid, d)}</b>", reply_markup=kb([("Home", "user:home")]), parse_mode="HTML")

# ---------- BLAST ----------
@R.callback_query(F.data == "user:blast")
async def blast_start(cq: CallbackQuery, state: FSMContext):
    d = load()
    uid = cq.from_user.id
    if not can_use(uid, d) and not is_admin(uid, d):
        await cq.answer("No access", show_alert=True)
        return
    if uid in USER_BUSY:
        await cq.answer("Already blasting", show_alert=True)
        return
    await state.set_state(S.send_number)
    await cq.message.edit_text("📱 <b>Target number</b> bhejo:", reply_markup=kb([("Cancel", "user:home")]), parse_mode="HTML")

@R.message(S.send_number)
async def blast_number(msg: Message, state: FSMContext):
    num = "".join(c for c in (msg.text or "") if c.isdigit())
    if len(num) < 7:
        await msg.answer("❌ Valid number bhejo")
        return
    await state.update_data(number=num)
    await state.set_state(S.send_message)
    await msg.answer("💬 <b>Message</b> bhejo:", reply_markup=kb([("Cancel", "user:home")]), parse_mode="HTML")

@R.message(S.send_message)
async def blast_message(msg: Message, state: FSMContext):
    text = (msg.text or "").strip()
    if not text:
        await msg.answer("❌ Message empty")
        return
    await state.update_data(message=text)
    await state.set_state(S.send_count)
    await msg.answer("🔢 <b>Count</b> (kitni SMS):", reply_markup=kb([("Cancel", "user:home")]), parse_mode="HTML")

@R.message(S.send_count)
async def blast_count(msg: Message, state: FSMContext):
    d = load()
    uid = msg.from_user.id
    try:
        count = int((msg.text or "0").strip())
        if count < 1 or count > 999999:
            raise ValueError
    except Exception:
        await msg.answer("❌ Valid count 1–999999")
        return

    data = await state.get_data()
    await state.clear()
    number = data.get("number")
    message = data.get("message")

    is_reg = not is_admin(uid, d)
    if is_reg and credits(uid, d) < count:
        await msg.answer(
            f"❌ Credits kam hain.\nNeed: <b>{count}</b> | Have: <b>{credits(uid, d)}</b>",
            reply_markup=kb([("Home", "user:home")]),
            parse_mode="HTML",
        )
        return

    if uid in USER_BUSY:
        await msg.answer("⏳ Already running")
        return

    USER_BUSY.add(uid)
    status = await msg.answer(
        f"🚀 <b>Sending via API…</b>\n"
        f"📱 <code>{number}</code>\n"
        f"🔢 Count: <b>{count}</b>\n"
        f"⏳ Please wait…",
        parse_mode="HTML",
    )

    result = await api_send(number, message, count)
    USER_BUSY.discard(uid)

    if result.get("ok"):
        if is_reg:
            deduct_credits(uid, count, d)
        d["stats"]["total_sent"] = d["stats"].get("total_sent", 0) + count
        if str(uid) in d["users"]:
            d["users"][str(uid)]["uses"] = d["users"][str(uid)].get("uses", 0) + count
        save(d)
        try:
            await status.edit_text(
                f"✅ <b>Queued!</b>\n"
                f"📱 <code>{number}</code>\n"
                f"📤 Requested: <b>{result.get('requested', count)}</b>\n"
                f"📶 Devices: <b>{result.get('devices_online', '—')}</b>\n"
                f"💳 Credits left: <b>{credits(uid, d)}</b>\n"
                f"Status: <code>{result.get('status', 'queued')}</code>",
                reply_markup=kb([("🏠 Home", "user:home")]),
                parse_mode="HTML",
            )
        except TelegramBadRequest:
            pass
        try:
            await msg.bot.send_message(
                LOG_CHANNEL_ID,
                f"💣 API Blast\nUser: <code>{uid}</code>\nNum: <code>{number}</code>\nCount: {count}",
                parse_mode="HTML",
            )
        except Exception:
            pass
    else:
        err = result.get("error") or result.get("message") or "API error"
        try:
            await status.edit_text(
                f"❌ <b>Failed</b>\n<code>{err}</code>",
                reply_markup=kb([("🏠 Home", "user:home")]),
                parse_mode="HTML",
            )
        except TelegramBadRequest:
            pass

# ---------- OWNER ----------
@R.callback_query(F.data == "owner:freemode")
async def owner_fm(cq: CallbackQuery):
    d = load()
    if not is_owner(cq.from_user.id, d):
        return
    d["free_mode"] = not d.get("free_mode")
    save(d)
    await cq.message.edit_text(f"👑 Owner\nFree mode: <b>{'ON' if d['free_mode'] else 'OFF'}</b>", reply_markup=owner_kb(d), parse_mode="HTML")

@R.callback_query(F.data == "owner:addcred")
async def owner_addcred(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id, load()):
        return
    await state.set_state(S.add_credits_uid)
    await cq.message.edit_text("User Telegram ID:", reply_markup=kb([("Cancel", "user:home")]))

@R.message(S.add_credits_uid)
async def owner_addcred_uid(msg: Message, state: FSMContext):
    try:
        uid = int(msg.text.strip())
    except Exception:
        await msg.answer("Invalid ID")
        return
    await state.update_data(credit_uid=uid)
    await state.set_state(S.add_credits_amount)
    await msg.answer("Kitne credits?")

@R.message(S.add_credits_amount)
async def owner_addcred_amt(msg: Message, state: FSMContext):
    d = load()
    if not is_owner(msg.from_user.id, d):
        await state.clear()
        return
    try:
        amt = int(msg.text.strip())
    except Exception:
        await msg.answer("Invalid number")
        return
    data = await state.get_data()
    await state.clear()
    uid = data["credit_uid"]
    add_credits(uid, amt, d)
    save(d)
    try:
        await msg.bot.send_message(uid, f"💰 +{amt} credits!\nBalance: {credits(uid, d)}")
    except Exception:
        pass
    await msg.answer(f"✅ Added {amt} to {uid}\nBalance: {credits(uid, d)}", reply_markup=kb([("Home", "user:home")]))

@R.callback_query(F.data == "owner:deduct")
async def owner_deduct(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id, load()):
        return
    await state.set_state(S.deduct_credits_uid)
    await cq.message.edit_text("User ID:", reply_markup=kb([("Cancel", "user:home")]))

@R.message(S.deduct_credits_uid)
async def owner_deduct_uid(msg: Message, state: FSMContext):
    try:
        uid = int(msg.text.strip())
    except Exception:
        await msg.answer("Invalid")
        return
    await state.update_data(deduct_uid=uid)
    await state.set_state(S.deduct_credits_amount)
    await msg.answer("Kitne deduct?")

@R.message(S.deduct_credits_amount)
async def owner_deduct_amt(msg: Message, state: FSMContext):
    d = load()
    if not is_owner(msg.from_user.id, d):
        await state.clear()
        return
    try:
        amt = int(msg.text.strip())
    except Exception:
        await msg.answer("Invalid")
        return
    data = await state.get_data()
    await state.clear()
    uid = data["deduct_uid"]
    ok = deduct_credits(uid, amt, d)
    save(d)
    await msg.answer("✅ Done" if ok else "❌ Not enough", reply_markup=kb([("Home", "user:home")]))

@R.callback_query(F.data == "owner:redeem")
async def owner_redeem(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id, load()):
        return
    await state.set_state(S.gen_redeem_credits)
    await cq.message.edit_text("Redeem credits amount:", reply_markup=kb([("Cancel", "user:home")]))

@R.message(S.gen_redeem_credits)
async def owner_redeem_c(msg: Message, state: FSMContext):
    try:
        c = int(msg.text.strip())
    except Exception:
        await msg.answer("Invalid")
        return
    await state.update_data(rc=c)
    await state.set_state(S.gen_redeem_uses)
    await msg.answer("Max uses?")

@R.message(S.gen_redeem_uses)
async def owner_redeem_u(msg: Message, state: FSMContext):
    d = load()
    if not is_owner(msg.from_user.id, d):
        await state.clear()
        return
    try:
        uses = int(msg.text.strip())
    except Exception:
        await msg.answer("Invalid")
        return
    data = await state.get_data()
    await state.clear()
    code = "GIFT" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
    d.setdefault("redeem_codes", {})[code] = {
        "credits": data["rc"], "uses_left": uses, "used_by": []
    }
    save(d)
    await msg.answer(f"✅ Code: <code>{code}</code>\nCredits: {data['rc']} | Uses: {uses}", parse_mode="HTML", reply_markup=kb([("Home", "user:home")]))

@R.callback_query(F.data == "owner:ban")
async def owner_ban(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id, load()):
        return
    await state.set_state(S.ban_user)
    await cq.message.edit_text("Ban user ID:", reply_markup=kb([("Cancel", "user:home")]))

@R.message(S.ban_user)
async def owner_ban_done(msg: Message, state: FSMContext):
    d = load()
    await state.clear()
    if not is_owner(msg.from_user.id, d):
        return
    try:
        uid = int(msg.text.strip())
    except Exception:
        await msg.answer("Invalid")
        return
    if uid not in d["banned"]:
        d["banned"].append(uid)
        save(d)
    await msg.answer(f"🚫 Banned {uid}", reply_markup=kb([("Home", "user:home")]))

@R.callback_query(F.data == "owner:unban")
async def owner_unban(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id, load()):
        return
    await state.set_state(S.unban_user)
    await cq.message.edit_text("Unban user ID:", reply_markup=kb([("Cancel", "user:home")]))

@R.message(S.unban_user)
async def owner_unban_done(msg: Message, state: FSMContext):
    d = load()
    await state.clear()
    if not is_owner(msg.from_user.id, d):
        return
    try:
        uid = int(msg.text.strip())
    except Exception:
        await msg.answer("Invalid")
        return
    d["banned"] = [x for x in d.get("banned", []) if x != uid]
    save(d)
    await msg.answer(f"✅ Unbanned {uid}", reply_markup=kb([("Home", "user:home")]))

@R.callback_query(F.data == "owner:addadmin")
async def owner_addadmin(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id, load()):
        return
    await state.set_state(S.add_admin)
    await cq.message.edit_text("Admin user ID:", reply_markup=kb([("Cancel", "user:home")]))

@R.message(S.add_admin)
async def owner_addadmin_done(msg: Message, state: FSMContext):
    d = load()
    await state.clear()
    if not is_owner(msg.from_user.id, d):
        return
    try:
        uid = int(msg.text.strip())
    except Exception:
        await msg.answer("Invalid")
        return
    if uid not in d["admins"]:
        d["admins"].append(uid)
        save(d)
    await msg.answer(f"✅ Admin {uid}", reply_markup=kb([("Home", "user:home")]))

@R.callback_query(F.data == "owner:broadcast")
async def owner_bc(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id, load()):
        return
    await state.set_state(S.broadcast)
    await cq.message.edit_text("Broadcast message:", reply_markup=kb([("Cancel", "user:home")]))

@R.message(S.broadcast)
async def owner_bc_done(msg: Message, state: FSMContext):
    d = load()
    await state.clear()
    if not is_owner(msg.from_user.id, d):
        return
    text = msg.text or ""
    ok = fail = 0
    for uid in list(d.get("users", {}).keys()):
        try:
            await msg.bot.send_message(int(uid), text)
            ok += 1
            await asyncio.sleep(0.05)
        except Exception:
            fail += 1
    await msg.answer(f"Broadcast done. OK={ok} FAIL={fail}", reply_markup=kb([("Home", "user:home")]))

@R.callback_query(F.data == "owner:fj")
async def owner_fj(cq: CallbackQuery, state: FSMContext):
    d = load()
    if not is_owner(cq.from_user.id, d):
        return
    fj = d.setdefault("force_join", {"enabled": False, "channels": []})
    await cq.message.edit_text(
        f"Force Join: <b>{'ON' if fj.get('enabled') else 'OFF'}</b>\nChannels: {len(fj.get('channels', []))}",
        reply_markup=kb(
            [("Toggle ON/OFF", "owner:fj:toggle"), ("Add Channel", "owner:fj:add")],
            [("Clear Channels", "owner:fj:clear"), ("Back", "user:home")],
        ),
        parse_mode="HTML",
    )

@R.callback_query(F.data == "owner:fj:toggle")
async def owner_fj_toggle(cq: CallbackQuery):
    d = load()
    if not is_owner(cq.from_user.id, d):
        return
    d.setdefault("force_join", {"enabled": False, "channels": []})["enabled"] = not d["force_join"].get("enabled")
    save(d)
    await cq.answer(f"Force Join {'ON' if d['force_join']['enabled'] else 'OFF'}")
    fj = d["force_join"]
    await cq.message.edit_text(
        f"Force Join: <b>{'ON' if fj.get('enabled') else 'OFF'}</b>\nChannels: {len(fj.get('channels', []))}",
        reply_markup=kb(
            [("Toggle ON/OFF", "owner:fj:toggle"), ("Add Channel", "owner:fj:add")],
            [("Clear Channels", "owner:fj:clear"), ("Back", "user:home")],
        ),
        parse_mode="HTML",
    )

@R.callback_query(F.data == "owner:fj:clear")
async def owner_fj_clear(cq: CallbackQuery):
    d = load()
    if not is_owner(cq.from_user.id, d):
        return
    d.setdefault("force_join", {})["channels"] = []
    save(d)
    await cq.answer("Cleared")

@R.callback_query(F.data == "owner:fj:add")
async def owner_fj_add(cq: CallbackQuery, state: FSMContext):
    if not is_owner(cq.from_user.id, load()):
        return
    await state.set_state(S.fj_add_channel)
    await cq.message.edit_text("Channel ID (e.g. -100...):", reply_markup=kb([("Cancel", "user:home")]))

@R.message(S.fj_add_channel)
async def owner_fj_ch(msg: Message, state: FSMContext):
    await state.update_data(fj_id=msg.text.strip())
    await state.set_state(S.fj_add_link)
    await msg.answer("Invite link (https://t.me/...):")

@R.message(S.fj_add_link)
async def owner_fj_link2(msg: Message, state: FSMContext):
    d = load()
    if not is_owner(msg.from_user.id, d):
        await state.clear()
        return
    data = await state.get_data()
    await state.clear()
    ch = {"id": data.get("fj_id"), "link": msg.text.strip(), "title": "Channel"}
    d.setdefault("force_join", {"enabled": False, "channels": []}).setdefault("channels", []).append(ch)
    save(d)
    await msg.answer("✅ Channel added", reply_markup=kb([("Home", "user:home")]))

@R.callback_query(F.data == "owner:stats")
async def owner_stats(cq: CallbackQuery):
    d = load()
    if not is_owner(cq.from_user.id, d):
        return
    st = d.get("stats", {})
    await cq.message.edit_text(
        f"📊 <b>Bot Stats</b>\nUsers: {len(d.get('users', {}))}\n"
        f"Sent: {st.get('total_sent', 0)}\nAdmins: {len(d.get('admins', []))}",
        reply_markup=kb([("Back", "user:home")]),
        parse_mode="HTML",
    )

async def main():
    if not BOT_TOKEN or BOT_TOKEN.startswith("PUT_"):
        raise SystemExit("Set BOT_TOKEN in luffy_api_bot.py")
    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(R)
    me = await bot.get_me()
    log.info(f"@{me.username} {_VERSION} started | API={API_BASE}")
    try:
        await bot.send_message(MAIN_OWNER, f"🚀 {_VERSION} online\n@{me.username}\nAPI key: {API_KEY[:6]}***")
    except Exception:
        pass
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())

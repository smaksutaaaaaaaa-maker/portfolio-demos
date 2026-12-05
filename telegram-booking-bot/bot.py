"""
Lumi Nails booking bot — portfolio demo.

A Telegram bot that lets clients book an appointment in a few taps:
service -> date -> time -> phone -> confirmation. The salon admin gets an
instant notification for every new booking and cancellation.

No third-party dependencies: only the Python standard library (3.9+).

Run:
    export BOT_TOKEN="123456:ABC..."        # from @BotFather
    export ADMIN_CHAT_ID="123456789"        # admin's Telegram user id
    python bot.py
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

log = logging.getLogger("lumi-bot")

# --------------------------------------------------------------------------
# Salon configuration (edit freely)
# --------------------------------------------------------------------------
SALON_NAME = "Lumi Nails"
ADDRESS = "Львів, центр (демо-адреса)"
SERVICES = {
    "mani": ("Манікюр + покриття", 750, 90),
    "ext": ("Нарощування", 1100, 150),
    "pedi": ("Педикюр + покриття", 900, 105),
    "clean": ("Манікюр без покриття", 400, 45),
}
WORK_SLOTS = ["10:00", "11:30", "13:00", "14:30", "16:00", "17:30", "19:00"]
DAYS_AHEAD = 7
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]


# --------------------------------------------------------------------------
# Telegram Bot API client (urllib only)
# --------------------------------------------------------------------------
class TelegramApi:
    def __init__(self, token: str):
        self.base = f"https://api.telegram.org/bot{token}/"

    def call(self, method: str, **params):
        data = json.dumps({k: v for k, v in params.items() if v is not None}).encode()
        req = urllib.request.Request(
            self.base + method, data=data, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = json.load(resp)
        if not payload.get("ok"):
            raise RuntimeError(f"{method} failed: {payload}")
        return payload["result"]

    def send(self, chat_id, text, markup=None):
        return self.call("sendMessage", chat_id=chat_id, text=text,
                         parse_mode="HTML", reply_markup=markup)

    def edit(self, chat_id, message_id, text, markup=None):
        return self.call("editMessageText", chat_id=chat_id, message_id=message_id,
                         text=text, parse_mode="HTML", reply_markup=markup)

    def answer_callback(self, callback_id, text=None):
        return self.call("answerCallbackQuery", callback_query_id=callback_id, text=text)


# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------
class Storage:
    def __init__(self, path: str = "bookings.db"):
        self.db = sqlite3.connect(path)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS bookings(
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   user_id INTEGER NOT NULL,
                   name TEXT, phone TEXT,
                   service TEXT NOT NULL, day TEXT NOT NULL, slot TEXT NOT NULL,
                   created_at TEXT NOT NULL,
                   UNIQUE(day, slot))"""
        )
        self.db.commit()

    def taken_slots(self, day: str) -> set[str]:
        rows = self.db.execute("SELECT slot FROM bookings WHERE day=?", (day,))
        return {r[0] for r in rows}

    def add(self, user_id, name, phone, service, day, slot) -> int | None:
        try:
            cur = self.db.execute(
                "INSERT INTO bookings(user_id,name,phone,service,day,slot,created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (user_id, name, phone, service, day, slot, datetime.now().isoformat(timespec="seconds")),
            )
            self.db.commit()
            return cur.lastrowid
        except sqlite3.IntegrityError:  # slot was taken in the meantime
            return None

    def for_user(self, user_id, today: str):
        return self.db.execute(
            "SELECT id,service,day,slot FROM bookings WHERE user_id=? AND day>=? ORDER BY day,slot",
            (user_id, today),
        ).fetchall()

    def for_day(self, day: str):
        return self.db.execute(
            "SELECT id,name,phone,service,slot FROM bookings WHERE day=? ORDER BY slot", (day,)
        ).fetchall()

    def cancel(self, booking_id: int, user_id: int):
        row = self.db.execute(
            "SELECT service,day,slot,name,phone FROM bookings WHERE id=? AND user_id=?",
            (booking_id, user_id),
        ).fetchone()
        if row:
            self.db.execute("DELETE FROM bookings WHERE id=?", (booking_id,))
            self.db.commit()
        return row


# --------------------------------------------------------------------------
# Keyboards & texts
# --------------------------------------------------------------------------
def ikb(rows):
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


MAIN_MENU = ikb([
    [("💅 Записатися", "book")],
    [("💰 Ціни", "prices"), ("📍 Адреса", "address")],
    [("🗓 Мої записи", "my")],
])
BACK = ikb([[("⬅️ Меню", "menu")]])


def fmt_day(day_iso: str) -> str:
    d = date.fromisoformat(day_iso)
    return f"{WEEKDAYS[d.weekday()]} {d.strftime('%d.%m')}"


def prices_text() -> str:
    lines = [f"<b>Ціни {SALON_NAME}</b>"]
    for name, price, minutes in SERVICES.values():
        lines.append(f"• {name} — {price} ₴ (~{minutes} хв)")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Conversation state
# --------------------------------------------------------------------------
@dataclass
class Draft:
    service: str | None = None
    day: str | None = None
    slot: str | None = None
    waiting_phone: bool = False
    extra: dict = field(default_factory=dict)


class BookingBot:
    def __init__(self, api, storage: Storage, admin_chat_id: int | None, today_fn=date.today):
        self.api = api
        self.db = storage
        self.admin = admin_chat_id
        self.today = today_fn
        self.drafts: dict[int, Draft] = {}

    # ---- entry point -----------------------------------------------------
    def handle(self, update: dict):
        if "callback_query" in update:
            self.on_callback(update["callback_query"])
        elif "message" in update:
            self.on_message(update["message"])

    # ---- messages ----------------------------------------------------------
    def on_message(self, msg: dict):
        chat_id = msg["chat"]["id"]
        user = msg.get("from", {})
        text = (msg.get("text") or "").strip()
        draft = self.drafts.get(user.get("id"))

        if text.startswith("/start"):
            self.drafts.pop(user.get("id"), None)
            self.api.send(chat_id, f"Вітаємо в <b>{SALON_NAME}</b>! 💅\n"
                                   "Тут можна записатися на процедуру за пів хвилини.", MAIN_MENU)
            return
        if text.startswith("/today") and self.admin and chat_id == self.admin:
            self.send_day_report(chat_id, self.today().isoformat())
            return

        if draft and draft.waiting_phone:
            phone = (msg.get("contact") or {}).get("phone_number") or text
            digits = "".join(ch for ch in phone if ch.isdigit())
            if len(digits) < 9:
                self.api.send(chat_id, "Схоже, номер неповний. Надішліть, будь ласка, номер телефону "
                                       "або натисніть кнопку нижче.", phone_keyboard())
                return
            self.finish_booking(chat_id, user, phone, draft)
            return

        self.api.send(chat_id, "Оберіть дію в меню 👇", MAIN_MENU)

    # ---- buttons -----------------------------------------------------------
    def on_callback(self, cq: dict):
        data = cq.get("data", "")
        chat_id = cq["message"]["chat"]["id"]
        msg_id = cq["message"]["message_id"]
        user_id = cq["from"]["id"]
        self.api.answer_callback(cq["id"])

        if data == "menu":
            self.drafts.pop(user_id, None)
            self.api.edit(chat_id, msg_id, "Оберіть дію 👇", MAIN_MENU)
        elif data == "prices":
            self.api.edit(chat_id, msg_id, prices_text(), BACK)
        elif data == "address":
            self.api.edit(chat_id, msg_id, f"📍 {ADDRESS}\n🕘 Щодня 10:00–21:00", BACK)
        elif data == "book":
            self.drafts[user_id] = Draft()
            rows = [[(f"{n} · {p} ₴", f"svc:{k}")] for k, (n, p, _) in SERVICES.items()]
            rows.append([("⬅️ Меню", "menu")])
            self.api.edit(chat_id, msg_id, "<b>Крок 1/3.</b> Оберіть послугу:", ikb(rows))
        elif data.startswith("svc:"):
            draft = self.drafts.setdefault(user_id, Draft())
            draft.service = data[4:]
            self.api.edit(chat_id, msg_id, "<b>Крок 2/3.</b> Оберіть день:", self.days_keyboard())
        elif data.startswith("day:"):
            draft = self.drafts.setdefault(user_id, Draft())
            draft.day = data[4:]
            kb = self.slots_keyboard(draft.day, draft.service or next(iter(SERVICES)))
            if kb is None:
                self.api.edit(chat_id, msg_id, "На цей день вільних вікон немає 😔 Оберіть інший:",
                              self.days_keyboard())
            else:
                self.api.edit(chat_id, msg_id, f"<b>Крок 3/3.</b> {fmt_day(draft.day)} — оберіть час:", kb)
        elif data.startswith("slot:"):
            draft = self.drafts.get(user_id)
            if not draft or not draft.service or not draft.day:  # e.g. bot was restarted mid-flow
                self.api.edit(chat_id, msg_id, "Сесія застаріла, почнімо запис спочатку 👇", MAIN_MENU)
                return
            draft.slot = data[5:]
            draft.waiting_phone = True
            name, price, _ = SERVICES[draft.service]
            self.api.edit(chat_id, msg_id,
                          f"Майже готово!\n\n<b>{name}</b>\n🗓 {fmt_day(draft.day)} о {draft.slot}\n💰 {price} ₴")
            self.api.send(chat_id, "Надішліть номер телефону для підтвердження 📱", phone_keyboard())
        elif data == "my":
            self.show_my(chat_id, msg_id, user_id)
        elif data.startswith("cancel:"):
            row = self.db.cancel(int(data[7:]), user_id)
            if row:
                service, day, slot, name, phone = row
                self.api.edit(chat_id, msg_id, f"Запис на {fmt_day(day)} о {slot} скасовано.", BACK)
                self.notify_admin(f"❌ <b>Скасування</b>\n{SERVICES[service][0]}\n"
                                  f"{fmt_day(day)} о {slot}\n{name} · {phone}")
            else:
                self.api.edit(chat_id, msg_id, "Цей запис уже не активний.", BACK)

    # ---- helpers -------------------------------------------------------------
    def days_keyboard(self):
        start = self.today()
        days = [(start + timedelta(days=i)).isoformat() for i in range(DAYS_AHEAD)]
        rows = [[(fmt_day(d), f"day:{d}") for d in days[i:i + 3]] for i in range(0, len(days), 3)]
        rows.append([("⬅️ Меню", "menu")])
        return ikb(rows)

    def slots_keyboard(self, day: str, service: str):
        taken = self.db.taken_slots(day)
        free = [s for s in WORK_SLOTS if s not in taken]
        if day == self.today().isoformat():
            now = datetime.now().strftime("%H:%M")
            free = [s for s in free if s > now]
        if not free:
            return None
        rows = [[(s, f"slot:{s}") for s in free[i:i + 3]] for i in range(0, len(free), 3)]
        rows.append([("⬅️ Інший день", f"svc:{service}")])
        return ikb(rows)

    def finish_booking(self, chat_id, user, phone, draft: Draft):
        name = " ".join(filter(None, [user.get("first_name"), user.get("last_name")])) or "Клієнт"
        booking_id = self.db.add(user["id"], name, phone, draft.service, draft.day, draft.slot)
        self.drafts.pop(user["id"], None)
        remove_kb = {"remove_keyboard": True}
        if booking_id is None:
            self.api.send(chat_id, "На жаль, цей час щойно зайняли. Спробуйте інший 🙏", remove_kb)
            self.api.send(chat_id, "Оберіть дію 👇", MAIN_MENU)
            return
        svc_name, price, _ = SERVICES[draft.service]
        self.api.send(chat_id,
                      f"✅ <b>Ви записані!</b>\n\n{svc_name}\n🗓 {fmt_day(draft.day)} о {draft.slot}\n"
                      f"📍 {ADDRESS}\n\nЯкщо плани зміняться — скасуйте запис у «Мої записи».",
                      remove_kb)
        self.api.send(chat_id, "Ще щось? 👇", MAIN_MENU)
        self.notify_admin(f"🆕 <b>Новий запис #{booking_id}</b>\n{svc_name} · {price} ₴\n"
                          f"🗓 {fmt_day(draft.day)} о {draft.slot}\n👤 {name}\n📱 {phone}")

    def show_my(self, chat_id, msg_id, user_id):
        rows = self.db.for_user(user_id, self.today().isoformat())
        if not rows:
            self.api.edit(chat_id, msg_id, "У вас поки немає активних записів.", BACK)
            return
        text = "<b>Ваші записи:</b>\n" + "\n".join(
            f"• {SERVICES[s][0]} — {fmt_day(d)} о {t}" for _, s, d, t in rows)
        buttons = [[(f"❌ Скасувати {fmt_day(d)} {t}", f"cancel:{bid}")] for bid, _, d, t in rows]
        buttons.append([("⬅️ Меню", "menu")])
        self.api.edit(chat_id, msg_id, text, ikb(buttons))

    def send_day_report(self, chat_id, day):
        rows = self.db.for_day(day)
        if not rows:
            self.api.send(chat_id, f"На {fmt_day(day)} записів немає.")
            return
        lines = [f"<b>Записи на {fmt_day(day)}:</b>"]
        lines += [f"{slot} — {SERVICES[s][0]} · {n} · {p}" for _, n, p, s, slot in rows]
        self.api.send(chat_id, "\n".join(lines))

    def notify_admin(self, text):
        if self.admin:
            try:
                self.api.send(self.admin, text)
            except Exception as exc:  # admin notification must never break the client flow
                log.warning("admin notify failed: %s", exc)


def phone_keyboard():
    return {"keyboard": [[{"text": "📱 Надіслати мій номер", "request_contact": True}]],
            "resize_keyboard": True, "one_time_keyboard": True}


# --------------------------------------------------------------------------
# Long polling loop
# --------------------------------------------------------------------------
def run():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ["BOT_TOKEN"]
    admin = os.environ.get("ADMIN_CHAT_ID")
    api = TelegramApi(token)
    bot = BookingBot(api, Storage(os.environ.get("DB_PATH", "bookings.db")),
                     int(admin) if admin else None)
    offset = None
    log.info("Bot started")
    while True:
        try:
            updates = api.call("getUpdates", offset=offset, timeout=50)
            for upd in updates:
                offset = upd["update_id"] + 1
                try:
                    bot.handle(upd)
                except Exception:
                    log.exception("failed to handle update %s", upd.get("update_id"))
        except (urllib.error.URLError, TimeoutError, RuntimeError) as exc:
            log.warning("polling error: %s — retrying in 5 s", exc)
            time.sleep(5)


if __name__ == "__main__":
    run()

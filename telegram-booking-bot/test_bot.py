"""Offline tests: run the whole booking flow against a fake Telegram API."""
import json
import unittest
from datetime import date

from bot import BookingBot, Storage

TODAY = date(2026, 12, 3)


class FakeApi:
    def __init__(self):
        self.log = []

    def send(self, chat_id, text, markup=None):
        self.log.append(("send", chat_id, text, markup))

    def edit(self, chat_id, message_id, text, markup=None):
        self.log.append(("edit", chat_id, text, markup))

    def answer_callback(self, callback_id, text=None):
        pass


def msg(user_id, text=None, contact=None):
    m = {"chat": {"id": user_id}, "from": {"id": user_id, "first_name": "Ірина"}}
    if text is not None:
        m["text"] = text
    if contact:
        m["contact"] = {"phone_number": contact}
    return {"message": m}


def cb(user_id, data):
    return {"callback_query": {"id": "1", "data": data, "from": {"id": user_id},
                               "message": {"chat": {"id": user_id}, "message_id": 10}}}


def buttons(markup):
    return [b["callback_data"] for row in markup["inline_keyboard"] for b in row]


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi()
        self.bot = BookingBot(self.api, Storage(":memory:"), admin_chat_id=999, today_fn=lambda: TODAY)

    def book(self, user, slot="13:00", day="2026-12-04"):
        for upd in [msg(user, "/start"), cb(user, "book"), cb(user, "svc:mani"),
                    cb(user, f"day:{day}"), cb(user, f"slot:{slot}"), msg(user, contact="+380501112233")]:
            self.bot.handle(upd)

    def test_full_booking_and_admin_notification(self):
        self.book(101)
        texts = [e[2] for e in self.api.log]
        self.assertTrue(any("Ви записані" in t for t in texts))
        admin = [e for e in self.api.log if e[1] == 999]
        self.assertEqual(len(admin), 1)
        self.assertIn("Новий запис", admin[0][2])
        self.assertIn("+380501112233", admin[0][2])

    def test_taken_slot_is_hidden_for_next_client(self):
        self.book(101, slot="13:00")
        self.bot.handle(cb(202, "book"))
        self.bot.handle(cb(202, "svc:pedi"))
        self.bot.handle(cb(202, "day:2026-12-04"))
        kb = self.api.log[-1][3]
        self.assertNotIn("slot:13:00", buttons(kb))
        self.assertIn("slot:14:30", buttons(kb))

    def test_typed_phone_validation(self):
        for upd in [cb(5, "book"), cb(5, "svc:ext"), cb(5, "day:2026-12-05"), cb(5, "slot:10:00")]:
            self.bot.handle(upd)
        self.bot.handle(msg(5, "123"))
        self.assertIn("неповний", self.api.log[-1][2])
        self.bot.handle(msg(5, "067 123 45 67"))
        self.assertTrue(any("Ви записані" in e[2] for e in self.api.log))

    def test_my_bookings_and_cancel(self):
        self.book(101)
        self.bot.handle(cb(101, "my"))
        kb = self.api.log[-1][3]
        cancel = [d for d in buttons(kb) if d.startswith("cancel:")]
        self.assertEqual(len(cancel), 1)
        self.bot.handle(cb(101, cancel[0]))
        self.assertIn("скасовано", self.api.log[-2][2] + self.api.log[-1][2])
        self.assertEqual(self.bot.db.taken_slots("2026-12-04"), set())

    def test_cannot_cancel_someone_elses_booking(self):
        self.book(101)
        bid = self.bot.db.for_user(101, "2026-12-01")[0][0]
        self.bot.handle(cb(202, f"cancel:{bid}"))
        self.assertIn("не активний", self.api.log[-1][2])
        self.assertEqual(len(self.bot.db.for_user(101, "2026-12-01")), 1)

    def test_stale_slot_click_after_restart(self):
        self.bot.handle(cb(7, "slot:10:00"))
        self.assertIn("Сесія застаріла", self.api.log[-1][2])

    def test_admin_today_report(self):
        self.bot.db.add(1, "Олена", "+380671234567", "pedi", "2026-12-03", "16:00")
        self.bot.handle(msg(999, "/today"))
        self.assertIn("Олена", self.api.log[-1][2])


if __name__ == "__main__":
    unittest.main(verbosity=2)

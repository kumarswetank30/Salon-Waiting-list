import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone

import prefs
import store

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)


class Salon(unittest.TestCase):
    tz = "UTC"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "test.db")
        self.db = store.open_db(self.path, self.tz)
        self.asha = store.add_stylist(self.db, "Asha Rao", ["cut", "colour"])
        self.ben = store.add_stylist(self.db, "Ben Ito", ["cut"])
        self.cut = store.add_service(self.db, "Haircut", 45, "cut")
        self.colour = store.add_service(self.db, "Colour", 120, "colour")

    def tearDown(self):
        self.tmp.cleanup()

    def join(self, name, service=None, stylist=None, earliest="2026-12-24T10:00", opt_in=True, now=NOW):
        form = dict(name=name, contact=name + "@example.com", service_id=service or self.cut,
                    stylist_id=stylist, earliest_local=earliest, opt_in=opt_in)
        return store.join_waitlist(self.db, form, now)

    def entry_id(self, token):
        return self.db.execute("select id from entries where token = ?", (token,)).fetchone()[0]

    def ids_for(self, slot):
        return [g["id"] for g in store.matches_for(self.db, slot)]


class Matching(Salon):
    def test_filters(self):
        slot = store.open_slot(self.db, self.asha, "2026-12-24T15:00", 60)
        self.join("too long", self.colour)                       # needs 120, slot has 60
        self.join("wants ben", stylist=self.ben)
        self.join("arrives late", earliest="2026-12-24T16:00")
        fits = self.join("fits")
        with self.assertRaises(store.Problem):
            self.join("no opt in", opt_in=False)
        with self.assertRaises(store.Problem):
            self.join("wrong skill", self.colour, self.ben)      # Ben doesn't do colour
        self.assertEqual(self.ids_for(slot), [self.entry_id(fits)])

    def test_arrival_order_decides(self):
        slot = store.open_slot(self.db, self.asha, "2026-12-24T15:00", 60)
        tokens = [self.join("a"), self.join("b", stylist=self.asha), self.join("c")]
        self.assertEqual(self.ids_for(slot), [self.entry_id(t) for t in tokens])

    def test_free_text_only_suggests(self):
        got = prefs.read_free_text(self.db, "Colour with Asha, any time after 3pm tomorrow, not Ben", NOW)
        self.assertEqual(got["suggested"], {"stylist_id": self.asha, "service_id": self.colour,
                                            "earliest_local": "2026-12-25T15:00"})
        self.assertEqual(self.db.execute("select count(*) from entries").fetchone()[0], 0)
        vague = prefs.read_free_text(self.db, "haircut after 3", NOW)
        self.assertNotIn("earliest_local", vague["suggested"])
        self.assertTrue(vague["notes"])


class Holds(Salon):
    def setUp(self):
        super().setUp()
        self.slot = store.open_slot(self.db, self.asha, "2026-12-24T15:00", 60)

    def race(self, jobs):
        results = []

        def run(job):
            db = store.open_db(self.path)
            try:
                results.append(job(db))
            except store.Problem as e:
                results.append(e)

        threads = [threading.Thread(target=run, args=(j,)) for j in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return [r for r in results if isinstance(r, dict)]

    def test_eight_people_one_slot(self):
        ids = [self.entry_id(self.join(f"guest{i}")) for i in range(8)]
        won = self.race([lambda db, i=i: store.offer(db, self.slot, i, NOW) for i in ids])
        self.assertEqual(len(won), 1)

    def test_one_guest_two_slots(self):
        other = store.open_slot(self.db, self.asha, "2026-12-24T17:00", 60)
        guest = self.entry_id(self.join("solo"))
        won = self.race([lambda db, s=s: store.offer(db, s, guest, NOW) for s in (self.slot, other)])
        self.assertEqual(len(won), 1)

    def test_timeout_moves_to_next_guest(self):
        a, b = self.join("a"), self.join("b")
        store.offer(self.db, self.slot, self.entry_id(a), NOW)
        self.assertEqual(store.pass_on(self.db, NOW + timedelta(minutes=9, seconds=59), True), [])
        late = NOW + timedelta(minutes=10, seconds=1)
        self.assertEqual(len(store.pass_on(self.db, late, True)), 1)
        self.assertEqual(store.guest_page(self.db, b, late)["status"], "held")
        with self.assertRaises(store.Problem):
            store.answer(self.db, a, "accept", late)
        self.assertEqual(store.guest_page(self.db, a, late)["status"], "waiting")
        store.pass_on(self.db, late + timedelta(minutes=11), True)     # b times out, a isn't asked twice
        self.assertEqual(self.db.execute("select status from slots").fetchone()[0], "open")

    def test_accept_then_reception_confirms(self):
        a = self.join("a")
        hold = store.offer(self.db, self.slot, self.entry_id(a), NOW)
        store.answer(self.db, a, "accept", NOW)
        store.confirm_booking(self.db, hold["hold_id"])
        self.assertEqual(store.guest_page(self.db, a, NOW)["status"], "booked")
        self.assertEqual(self.db.execute("select status from slots").fetchone()[0], "booked")

    def test_decline_optout_and_cancel(self):
        a, b, c = self.join("a"), self.join("b"), self.join("c")
        store.offer(self.db, self.slot, self.entry_id(a), NOW)
        store.answer(self.db, a, "decline", NOW)
        self.assertEqual(self.ids_for(self.slot), [self.entry_id(b), self.entry_id(c)])   # a isn't offered it again
        store.offer(self.db, self.slot, self.entry_id(b), NOW)
        store.answer(self.db, b, "optout", NOW)
        self.assertEqual(self.db.execute("select status from slots").fetchone()[0], "open")
        self.assertNotIn(self.entry_id(b), self.ids_for(self.slot))
        store.offer(self.db, self.slot, self.entry_id(c), NOW)
        store.cancel_slot(self.db, self.slot)
        self.assertEqual(store.guest_page(self.db, c, NOW)["status"], "waiting")
        self.assertEqual(self.db.execute("select status from slots").fetchone()[0], "cancelled")


class NewYork(Salon):
    tz = "America/New_York"

    def test_clocks_going_forward(self):
        # US clocks jump forward on 8 March 2026, so 9am is UTC-4 that day and UTC-5 in winter
        self.assertEqual(store.local_to_utc(self.db, "2026-03-08T09:00"), "2026-03-08T13:00:00Z")
        self.assertEqual(store.local_to_utc(self.db, "2026-12-24T09:00"), "2026-12-24T14:00:00Z")

    def test_arrival_is_compared_in_salon_time(self):
        before = datetime(2026, 3, 1, tzinfo=timezone.utc)
        self.join("g", earliest="2026-03-08T09:00", now=before)
        too_early = store.open_slot(self.db, self.asha, "2026-03-08T08:59", 60)
        fine = store.open_slot(self.db, self.asha, "2026-03-08T09:30", 60)
        self.assertEqual(self.ids_for(too_early), [])
        self.assertEqual(len(self.ids_for(fine)), 1)


if __name__ == "__main__":
    unittest.main()

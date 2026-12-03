import datetime
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

from leave_assistant.policy import load_policy
from leave_assistant.service import LeaveService
from leave_assistant.store import Store

ROOT = pathlib.Path(__file__).resolve().parent.parent
TODAY = datetime.date(2026, 11, 18)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(pathlib.Path(self.tmp.name) / "leave.db")
        self.svc = LeaveService(load_policy(ROOT / "config" / "policy.yaml"), self.store, lambda: TODAY)

    def tearDown(self):
        self.tmp.cleanup()

    def test_preview_never_saves_anything(self):
        out = self.svc.preview("alice", "wellness", "next friday")
        self.assertTrue(out["allowed"])
        self.assertEqual(out["start_date"], "2026-11-27")
        self.assertEqual(self.store.list_leaves("alice"), [])

    def test_preview_with_a_bad_date_explains_itself(self):
        out = self.svc.preview("alice", "wellness", "blah")
        self.assertFalse(out["allowed"])
        self.assertIn("could not understand", out["reasons"][0])

    def test_full_life_cycle_and_balance(self):
        saved = self.svc.record_applied("alice", "wellness", "next monday", "next wednesday", "Family event")
        self.assertTrue(saved["saved"], saved)
        lid = saved["id"]
        row = next(r for r in self.svc.balance("alice") if r["leave_type"] == "wellness")
        self.assertEqual((row["pending_approval"], row["used"], row["remaining"]), (3, 0, 9))

        self.assertEqual(self.svc.approve("alice", lid), (True, "ok"))
        row = next(r for r in self.svc.balance("alice") if r["leave_type"] == "wellness")
        self.assertEqual((row["pending_approval"], row["used"], row["remaining"]), (0, 3, 9))

        self.assertFalse(self.svc.preview("alice", "wellness", "next monday")["allowed"])   # overlap

        self.assertTrue(self.svc.cancel("alice", lid)[0])
        row = next(r for r in self.svc.balance("alice") if r["leave_type"] == "wellness")
        self.assertEqual(row["remaining"], 12)
        self.assertTrue(self.svc.preview("alice", "wellness", "next monday")["allowed"])    # free again

    def test_rejection_gives_days_back(self):
        lid = self.svc.record_applied("alice", "wellness", "next friday")["id"]
        self.assertTrue(self.svc.reject("alice", lid)[0])
        row = next(r for r in self.svc.balance("alice") if r["leave_type"] == "wellness")
        self.assertEqual(row["remaining"], 12)

    def test_illegal_status_changes_are_refused(self):
        lid = self.svc.record_applied("alice", "wellness", "next friday")["id"]
        self.svc.cancel("alice", lid)
        ok, msg = self.svc.approve("alice", lid)
        self.assertFalse(ok)
        self.assertIn("cannot be changed", msg)

    def test_record_applied_checks_the_rules_and_saves_nothing_when_refused(self):
        out = self.svc.record_applied("alice", "special", "2026-12-01", "2026-12-04")      # 4 days, cap is 3
        self.assertFalse(out["saved"])
        self.assertEqual(self.store.list_leaves("alice"), [])

    def test_users_cannot_see_or_change_each_other(self):
        lid = self.svc.record_applied("alice", "wellness", "next friday")["id"]
        self.assertEqual(self.svc.list_leaves("bob"), [])
        self.assertTrue(self.svc.preview("bob", "wellness", "next friday")["allowed"])      # no overlap across users
        ok, msg = self.svc.cancel("bob", lid)
        self.assertFalse(ok)
        self.assertIn("No leave with number", msg)
        self.assertEqual(self.svc.list_leaves("alice")[0]["status"], "applied")
        bob_row = next(r for r in self.svc.balance("bob") if r["leave_type"] == "wellness")
        self.assertEqual(bob_row["remaining"], 12)

    def test_joining_date_is_per_user(self):
        self.store.set_user("alice", "Alice", datetime.date(2026, 1, 5))
        alice = next(r for r in self.svc.balance("alice") if r["leave_type"] == "privilege")
        bob = next(r for r in self.svc.balance("bob") if r["leave_type"] == "privilege")
        self.assertGreater(alice["earned_so_far"], 5)
        self.assertIn("warning", bob)

    def test_approval_email_for_a_leave_already_saved_marks_it_approved(self):
        lid = self.svc.record_applied("alice", "wellness", "2026-11-27")["id"]
        out = self.svc.approve_by_dates("alice", "Casual leave/Wellness leaves (CL/WL)", "2026-11-27", "2026-11-27")
        self.assertEqual((out["id"], out["action"]), (lid, "marked approved"))
        self.assertEqual(len(self.svc.list_leaves("alice")), 1)

    def test_approval_email_for_an_unknown_leave_creates_it(self):
        out = self.svc.approve_by_dates("alice", "CL/WL", "2026-11-27", "2026-11-27")
        self.assertEqual(out["action"], "created as approved")
        self.assertEqual(self.svc.list_leaves("alice")[0]["status"], "approved")

    def test_the_same_approval_email_twice_changes_nothing_the_second_time(self):
        self.svc.approve_by_dates("alice", "CL/WL", "2026-11-27", "2026-11-27")
        out = self.svc.approve_by_dates("alice", "CL/WL", "2026-11-27", "2026-11-27")
        self.assertEqual(out["action"], "already approved")
        self.assertEqual(len(self.svc.list_leaves("alice")), 1)

    def test_approval_with_an_unknown_type_is_reported(self):
        self.assertFalse(self.svc.approve_by_dates("alice", "nonsense", "2026-11-27", "2026-11-27")["ok"])

    def test_database_connections_are_always_closed(self):
        """A connection left open stops Windows from deleting the file, and leaks on a long-running server."""
        opened, real_connect = [], sqlite3.connect

        def tracking(*args, **kwargs):
            con = real_connect(*args, **kwargs)
            opened.append(con)
            return con

        with mock.patch("leave_assistant.store.sqlite3.connect", tracking):
            store = Store(pathlib.Path(self.tmp.name) / "tracked.db")
            svc = LeaveService(self.svc.policy, store, lambda: TODAY)
            lid = svc.record_applied("alice", "wellness", "next friday")["id"]
            svc.balance("alice"); svc.list_leaves("alice"); svc.approve("alice", lid)
            store.set_user("alice", "Alice", datetime.date(2024, 3, 4))
            svc.approve("alice", "does-not-exist")
        self.assertGreater(len(opened), 5)
        for con in opened:
            with self.assertRaises(sqlite3.ProgrammingError):     # only a closed connection refuses queries
                con.execute("SELECT 1")

    # ---- "five days starting next Monday": the code finds the end date, not the model
    def test_number_of_days_finds_the_last_day_skipping_weekends(self):
        out = self.svc.preview("alice", "wellness", "2026-11-27", "", 3)           # Fri, then Mon, Tue
        self.assertTrue(out["allowed"], out)
        self.assertEqual((out["start_date"], out["end_date"], out["working_days"]), ("2026-11-27", "2026-12-01", 3))

    def test_number_of_days_skips_public_holidays(self):
        out = self.svc.preview("alice", "wellness", "2026-12-24", "", 2)           # Thu, (Fri holiday), Mon
        self.assertEqual((out["end_date"], out["working_days"]), ("2026-12-28", 2))

    def test_the_example_from_the_real_test_run_is_now_refused(self):
        out = self.svc.preview("alice", "special", "next monday", "", 5)           # cap is 3 days
        self.assertFalse(out["allowed"])
        self.assertEqual((out["start_date"], out["end_date"]), ("2026-11-23", "2026-11-27"))
        self.assertTrue(any("at most 3" in r for r in out["reasons"]))

    def test_calendar_day_leave_counts_every_day(self):
        out = self.svc.preview("alice", "medical_emergency", "2026-12-01", "", 10)
        self.assertEqual((out["end_date"], out["working_days"]), ("2026-12-10", 10))

    def test_days_as_text_and_zero_are_handled(self):
        self.assertEqual(self.svc.preview("alice", "wellness", "2026-11-27", "", "3")["end_date"], "2026-12-01")
        self.assertEqual(self.svc.preview("alice", "wellness", "2026-11-27", "", 0)["end_date"], "2026-11-27")

    def test_bad_day_counts_are_explained(self):
        for days, words in ((-2, "between 1 and 400"), (999, "between 1 and 400"),
                            (2.5, "whole days"), ("many", "whole number")):
            out = self.svc.preview("alice", "wellness", "2026-11-27", "", days)
            self.assertFalse(out["allowed"], days)
            self.assertIn(words, out["reasons"][0], days)

    def test_end_date_and_days_together_are_refused(self):
        out = self.svc.preview("alice", "wellness", "2026-11-27", "2026-11-30", 3)
        self.assertIn("either an end date or a number of days", out["reasons"][0])

    def test_unknown_type_with_days_is_reported_not_a_crash(self):
        out = self.svc.preview("alice", "vacation", "2026-11-27", "", 3)
        self.assertIn("Unknown leave type", out["reasons"][0])

    def test_saving_with_days_stores_the_computed_dates(self):
        saved = self.svc.record_applied("alice", "wellness", "2026-11-27", "", "trip", 3)
        self.assertEqual((saved["start_date"], saved["end_date"]), ("2026-11-27", "2026-12-01"))
        self.assertEqual(self.svc.list_leaves("alice")[0]["end_date"], "2026-12-01")

    def test_policy_summary_lists_all_types(self):
        out = self.svc.policy_summary()
        self.assertEqual({t["code"] for t in out["leave_types"]}, {"PL", "WL", "MEL", "ML", "SPL", "BL", "LOP", "RH"})
        self.assertTrue(all("2026-11" not in h for h in out["upcoming_public_holidays"]))


if __name__ == "__main__":
    unittest.main()

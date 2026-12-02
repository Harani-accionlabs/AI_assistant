import datetime
import pathlib
import tempfile
import unittest

from leave_assistant import ui_actions as ui
from leave_assistant.bootstrap import clean_user_id
from leave_assistant.policy import load_policy
from leave_assistant.service import LeaveService
from leave_assistant.store import Store

ROOT = pathlib.Path(__file__).resolve().parent.parent


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.svc = LeaveService(load_policy(ROOT / "config" / "policy.yaml"),
                                Store(pathlib.Path(self.tmp.name) / "l.db"), lambda: datetime.date(2026, 11, 18))

    def tearDown(self):
        self.tmp.cleanup()

    def test_type_choices_cover_the_policy(self):
        self.assertIn(("Wellness Leave (WL)", "wellness"), ui.type_choices(self.svc))
        self.assertEqual(len(ui.type_choices(self.svc)), 8)

    def test_preview_text_shows_dates_days_and_balance(self):
        text = ui.preview(self.svc, "alice", "wellness", "next friday", "")
        self.assertIn("✅ Allowed", text)
        self.assertIn("2026-11-27 to 2026-11-27", text)
        self.assertIn("11 left", text)
        self.assertEqual(self.svc.list_leaves("alice"), [])                     # a preview saves nothing

    def test_preview_refusal_lists_reasons(self):
        text = ui.preview(self.svc, "alice", "special", "2026-12-01", "2026-12-04")
        self.assertIn("❌ Not allowed", text)
        self.assertIn("at most 3", text)

    def test_missing_fields_get_a_hint(self):
        self.assertIn("Choose a leave type", ui.preview(self.svc, "alice", None, "tomorrow", ""))
        self.assertIn("Choose a leave type", ui.record_applied(self.svc, "alice", "wellness", " ", "", ""))

    def test_save_then_approve_then_cancel_through_the_buttons(self):
        text = ui.record_applied(self.svc, "alice", "wellness", "next friday", "", "Family function")
        self.assertIn("✅ Saved", text)
        lid = ui.leave_choices(self.svc, "alice")[0][1]
        self.assertIn("is now approved", ui.change_status(self.svc, "alice", lid, "approve"))
        self.assertIn("cannot be changed", ui.change_status(self.svc, "alice", lid, "reject"))   # illegal change
        self.assertIn("is now cancelled", ui.change_status(self.svc, "alice", lid, "cancel"))
        self.assertEqual(ui.leave_choices(self.svc, "alice"), [])                  # cancelled leaves leave the list

    def test_refused_save_stores_nothing(self):
        self.assertIn("❌ Not saved", ui.record_applied(self.svc, "alice", "wellness", "2026-11-16", "", ""))
        self.assertEqual(ui.leave_rows(self.svc, "alice"), [])

    def test_buttons_cannot_touch_someone_elses_leave(self):
        ui.record_applied(self.svc, "alice", "wellness", "next friday", "", "")
        lid = ui.leave_choices(self.svc, "alice")[0][1]
        self.assertIn("No leave with number", ui.change_status(self.svc, "bob", lid, "cancel"))
        self.assertEqual(ui.leave_choices(self.svc, "bob"), [])

    def test_unknown_action_and_empty_selection(self):
        self.assertEqual(ui.change_status(self.svc, "alice", "x", "delete"), "Unknown action.")
        self.assertEqual(ui.change_status(self.svc, "alice", None, "approve"), "Select a leave first.")

    def test_tables(self):
        ui.record_applied(self.svc, "alice", "wellness", "2026-12-01", "2026-12-03", "")
        wl = next(r for r in ui.balance_rows(self.svc, "alice") if r[0].startswith("Wellness"))
        self.assertEqual(wl, ["Wellness Leave (WL)", "2026", 12, 0, 3, 9])
        self.assertEqual(ui.leave_rows(self.svc, "alice")[0][1:5], ["Wellness Leave", "2026-12-01", "2026-12-03", "applied"])


class UserIdTests(unittest.TestCase):
    def test_good_ids_are_normalised(self):
        self.assertEqual(clean_user_id("  Harani.P@Company.com "), "harani.p@company.com")

    def test_bad_ids_are_refused(self):
        for bad in ("", "  ", "a b", "x;rm", "../etc", "a" * 65, None, "naïve"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                clean_user_id(bad)


if __name__ == "__main__":
    unittest.main()

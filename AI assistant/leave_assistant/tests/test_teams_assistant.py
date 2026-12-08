import asyncio, json, pathlib, sys, tempfile, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from leave_assistant import calendar_bridge as cal, insights, teams_store as ts

store = ts.TeamsStore(ROOT / "sample_exports")


class Parser(unittest.TestCase):
    def test_line_ending_in_time_is_kept(self):          # the bug found in review
        msgs = ts.parse_pasted("Raktim Dey 9:15 AM\nCan we meet?\nSee you at 3:30 PM\nPriya S 9:20 AM\nSure")
        self.assertEqual(msgs[0]["text"], "Can we meet?\nSee you at 3:30 PM")
        self.assertEqual([m["from"] for m in msgs], ["Raktim Dey", "Priya S"])

    def test_colon_format(self):
        self.assertEqual(len(ts.parse_pasted("Sam: hi\nLee: hello")), 2)

    def test_time_and_html(self):
        self.assertEqual(ts.parse_time("2026-12-01T10:00:00.1234567Z").microsecond, 123456)
        self.assertEqual(ts.html_to_text("<p>Hi <at>Alex</at></p>"), "Hi @Alex")


class Store(unittest.TestCase):
    def test_system_and_deleted_messages_skipped(self):
        c = store.find("atlas")[0]
        self.assertEqual(len(c["messages"]), 12)

    def test_unread_logic(self):
        rows = {r["name"]: r for r in ts.tool_list_chats(store)["chats"]}
        self.assertEqual(rows["Project Atlas - Dev Sync"]["unread"], 6)
        self.assertEqual(rows["Alex Morgan, Priya Nair"]["unread"], 3)
        self.assertEqual(rows["Team Lunch"]["unread"], 0)
        self.assertFalse(rows["Vendor Contract Review"]["unread_known"])

    def test_bad_file_does_not_crash(self):
        with tempfile.TemporaryDirectory() as d:
            pathlib.Path(d, "bad.json").write_text("{nope")
            chats, problems = ts.TeamsStore(d).load()
            self.assertEqual(chats, {}); self.assertEqual(len(problems), 1)

    def test_ambiguous_and_missing_chat(self):
        self.assertIn("error", ts.tool_get_messages(store, "zzzz-nothing"))


class Insights(unittest.TestCase):
    def setUp(self): self.t = insights.triage(store, "Alex Morgan", "test")

    def test_ranking_and_signals(self):
        top = self.t["ranked_chats"][0]
        self.assertEqual(top["chat"], "Project Atlas - Dev Sync")
        self.assertEqual(top["priority"], "high")
        self.assertTrue(top["mentions_me"] and top["urgent"])
        self.assertTrue({"friday", "eod", "dec 18"} <= set(top["dates"]))
        self.assertIn("Vendor Contract Review", self.t["chats_with_unknown_read_state"])
        self.assertEqual(self.t["chats_fully_read"], 1)

    def test_own_messages_are_not_mentions(self):
        c = store.find("atlas")[0]
        a = insights.analyse(c, "Alex Morgan", unread_only=False)
        self.assertFalse(any(s.startswith("Alex Morgan:") for s in a["mentions_me"]))

    def test_chunking_covers_whole_chat(self):
        first = insights.prepare_summary(store, "standup", "Alex", "t", "all", 1, 3000)
        n = first["total_chunks"]; self.assertGreater(n, 2)
        total = sum(insights.prepare_summary(store, "standup", "Alex", "t", "all", i, 3000)["text"].count("\n") + 1
                    for i in range(1, n + 1))
        self.assertEqual(total, first["messages_in_scope"])
        self.assertIn("error", insights.prepare_summary(store, "standup", "Alex", "t", "all", n + 1))


class Calendar(unittest.TestCase):
    def test_preview_then_confirm_then_dedupe(self):
        with tempfile.TemporaryDirectory() as d:
            r = cal.request_block("2026-12-18", "2026-12-19", "Offsite", False, "", d)
            self.assertEqual(r["status"], "needs_confirmation")
            r = cal.request_block("2026-12-18", "2026-12-19", "Offsite", True, "", d)
            self.assertEqual(r["status"], "dry_run"); self.assertEqual(r["request"]["days"], 2)
            self.assertEqual(cal.request_block("2026-12-18", "2026-12-19", "offsite", True, "", d)["status"], "already_sent")

    def test_out_of_office_is_default_and_reaches_payload(self):
        with tempfile.TemporaryDirectory() as d:
            r = cal.request_block("2026-12-08", "2026-12-11", "Out of office", True, "", d)
            self.assertEqual((r["request"]["days"], r["request"]["show_as"]), (4, "oof"))
            sent = json.loads(next(pathlib.Path(d).glob("block_*.json")).read_text())
            self.assertEqual(sent["show_as"], "oof")
            self.assertEqual(cal.request_block("2026-12-08", "2026-12-11", "x", True, "", d, "nonsense")["status"], "error")

    def test_queued_mode_keeps_log_out_of_synced_folder(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as st:
            log = pathlib.Path(st) / "sent.json"
            r = cal.request_block("2026-12-08", "2026-12-11", "OOO", True, "", d, queued=True, log_path=log)
            self.assertEqual(r["status"], "queued_for_flow")
            self.assertEqual([f.name.startswith("block_") for f in pathlib.Path(d).iterdir()], [True])
            self.assertTrue(log.exists())

    def test_validation(self):
        with tempfile.TemporaryDirectory() as d:
            for a, b in [("x", "2026-12-01"), ("2026-12-05", "2026-12-01"), ("2026-01-01", "2026-12-31")]:
                self.assertEqual(cal.request_block(a, b, "L", True, "", d)["status"], "error")


class Server(unittest.TestCase):
    def test_tools_and_prompts_registered(self):
        from mcp.server.fastmcp import FastMCP
        from leave_assistant.teams_tools import register
        m = FastMCP("t"); register(m)
        self.assertEqual({t.name for t in asyncio.run(m.list_tools())},
                         {"list_teams_chats", "triage_unread", "get_chat_messages",
                          "prepare_chat_summary", "import_pasted_chat", "block_calendar"})
        m2 = FastMCP("t2"); register(m2, prefix="teams_")
        self.assertIn("teams_block_calendar", {t.name for t in asyncio.run(m2.list_tools())})


if __name__ == "__main__":
    unittest.main(verbosity=2)

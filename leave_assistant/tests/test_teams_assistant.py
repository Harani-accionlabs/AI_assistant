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


class Speed(unittest.TestCase):
    def test_unread_digest_one_call(self):
        d = insights.unread_digest(store, "Alex Morgan", "t")
        self.assertEqual([c["chat"] for c in d["chats"]][0], "Project Atlas - Dev Sync")
        self.assertEqual(sum(c["unread"] for c in d["chats"]), 11)
        small = insights.unread_digest(store, "Alex Morgan", "t", max_chars=2000)
        self.assertTrue(small["chats_not_shown_for_size"] or len(small["chats"]) == 3)

    def test_cache_rereads_only_changed_files(self):
        with tempfile.TemporaryDirectory() as d:
            src = ROOT / "sample_exports" / "team-lunch.json"
            f = pathlib.Path(d, "a.json"); f.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            s = ts.TeamsStore(d)
            first = s.load()[0]
            self.assertIs(next(iter(s.load()[0].values())), next(iter(first.values())))   # served from cache
            f.write_text('{"messages":[]}')                                                 # changed on disk
            self.assertEqual(next(iter(s.load()[0].values()))["messages"], [])


class Lite(unittest.TestCase):
    """The no-dependency server speaks MCP with the standard library only."""
    def test_protocol_round_trip(self):
        import subprocess
        server = ROOT / "leave_assistant" / "teams_server_lite.py"
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "triage_unread", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nope", "arguments": {}}}]
        p = subprocess.run([sys.executable, str(server)], input="\n".join(map(json.dumps, msgs)) + "\n",
                           capture_output=True, text=True, timeout=30)
        out = {r["id"]: r for r in map(json.loads, p.stdout.splitlines())}
        self.assertEqual(len(out), 4)                                  # the notification got no reply
        self.assertEqual(len(out[2]["result"]["tools"]), 7)
        self.assertEqual(json.loads(out[3]["result"]["content"][0]["text"])["chats_with_unread"], 3)
        self.assertIn("error", out[4])


class Calendar(unittest.TestCase):
    def test_preview_then_confirm_then_dedupe(self):
        with tempfile.TemporaryDirectory() as d:
            r = cal.request_block("2026-12-18", "2026-12-19", "Offsite", False, "", d)
            self.assertEqual(r["status"], "needs_confirmation")
            r = cal.request_block("2026-12-18", "2026-12-19", "Offsite", True, "", d)
            self.assertEqual(r["status"], "dry_run"); self.assertEqual(r["request"]["days"], 2)
            ics = next(pathlib.Path(d).glob("block_*.ics")).read_text()
            self.assertIn("DTSTART;VALUE=DATE:20261218", ics); self.assertIn("DTEND;VALUE=DATE:20261220", ics)
            self.assertIn("X-MICROSOFT-CDO-BUSYSTATUS:OOF", ics)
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
                         {"list_teams_chats", "triage_unread", "get_all_unread", "get_chat_messages",
                          "prepare_chat_summary", "import_pasted_chat", "block_calendar"})
        m2 = FastMCP("t2"); register(m2, prefix="teams_")
        self.assertIn("teams_block_calendar", {t.name for t in asyncio.run(m2.list_tools())})


if __name__ == "__main__":
    unittest.main(verbosity=2)
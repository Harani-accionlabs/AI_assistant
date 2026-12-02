import asyncio
import json
import types
import unittest

from leave_assistant.agent import (MAX_STEPS, NUDGE, READ_ONLY_TOOLS, SYSTEM_PROMPT, WRITE_REFUSAL, WRITE_REMINDER,
                                   Reply, ToolCall, clean_args, clean_history, needs_tool, run_agent, tools_for_llm)


def tool(name, props=None):
    return types.SimpleNamespace(name=name, description=name,
                                 inputSchema={"type": "object", "properties": props or {}})


# what the server offers: the read tools AND some write tools that must never reach the model
SERVER_TOOLS = [tool("get_today"), tool("get_my_balance"),
                tool("preview_leave", {"leave_type": {}, "start_date": {}, "end_date": {}, "days": {}}),
                tool("apply_leave"), tool("approve_leave"), tool("cancel_leave")]
TOOLS = tools_for_llm(SERVER_TOOLS)


class ScriptedLLM:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    async def chat(self, messages, tools=None):
        self.calls.append((list(messages), tools))
        return self.replies.pop(0)


class Runner:
    def __init__(self, result="OK", fail=False):
        self.calls, self.result, self.fail = [], result, fail

    async def __call__(self, name, args):
        self.calls.append((name, args))
        if self.fail:
            raise RuntimeError("server crashed")
        return self.result


def run(llm, runner, message, history=()):
    return asyncio.run(run_agent(llm, runner, TOOLS, list(history), message, org="Acme"))


ALLOWED = json.dumps({"allowed": True, "leave_type_name": "Wellness Leave", "start_date": "2026-12-11",
                      "end_date": "2026-12-11", "working_days": 1, "reasons": [], "warnings": [],
                      "balances": [{"year": "2026", "remaining_after": 11}]})
REFUSED = json.dumps({"allowed": False, "reasons": ["The start date is in the past."], "warnings": []})


class SafetyTests(unittest.TestCase):
    def test_only_read_tools_are_offered_to_the_model(self):
        self.assertEqual({t["function"]["name"] for t in TOOLS}, {"get_today", "get_my_balance", "preview_leave"})
        self.assertTrue({t["function"]["name"] for t in TOOLS} <= READ_ONLY_TOOLS)

    def test_a_write_tool_call_is_refused_never_run_and_the_model_is_steered_to_a_preview(self):
        llm = ScriptedLLM([Reply("", [ToolCall("apply_leave", {"leave_type": "wellness"})]),      # tries to save
                           Reply("I cannot save leave. Please use the Leave panel."),            # no read tool used
                           Reply("", [ToolCall("preview_leave", {"leave_type": "wellness", "start_date": "friday"})]),
                           Reply("Allowed. Apply in the company system, then save it in the Leave panel.")])
        runner = Runner(ALLOWED)
        out = run(llm, runner, "Apply my leave for friday")
        self.assertEqual([name for name, _ in runner.calls], ["preview_leave"])            # apply_leave never ran
        self.assertIn("not available", llm.calls[1][0][-1]["content"])                     # the model was told so
        self.assertEqual(llm.calls[2][0][-1], {"role": "user", "content": NUDGE})          # and nudged to use a read tool
        self.assertTrue(all(u.startswith("preview_leave") for u in out.used))
        self.assertIn("✅ Server check", out.text)

    def test_arguments_the_tool_does_not_define_are_removed(self):
        llm = ScriptedLLM([Reply("", [ToolCall("get_my_balance", {"user_id": "bob", "user": "bob"})]), Reply("12 days")])
        runner = Runner("[]")
        run(llm, runner, "How many leaves do I have?")
        self.assertEqual(runner.calls, [("get_my_balance", {})])

    def test_defined_arguments_are_kept_exactly_as_the_model_gave_them(self):
        args = {"leave_type": "wellness", "start_date": "next friday", "extra": 1}
        self.assertEqual(clean_args(args, TOOLS[2]["function"]["parameters"]),
                         {"leave_type": "wellness", "start_date": "next friday"})

    def test_system_prompt_forbids_saving_and_date_maths(self):
        self.assertIn("cannot save", SYSTEM_PROMPT)
        self.assertIn("Never convert or calculate dates", SYSTEM_PROMPT)


class LoopTests(unittest.TestCase):
    def test_tool_result_goes_back_to_the_model_and_footer_lists_the_tool(self):
        llm = ScriptedLLM([Reply("", [ToolCall("get_my_balance", {})]), Reply("You have 12 wellness days.")])
        runner = Runner('[{"remaining": 12}]')
        out = run(llm, runner, "How many wellness leaves do I have left?")
        self.assertIn("You have 12 wellness days.", out.text)
        self.assertIn("🔧 Tools used: get_my_balance({})", out.text)
        second_call_messages = llm.calls[1][0]
        self.assertEqual(second_call_messages[-1], {"role": "tool", "tool_name": "get_my_balance",
                                                    "content": '[{"remaining": 12}]'})
        self.assertIn("Acme", second_call_messages[0]["content"])

    def test_the_servers_verdict_is_shown_even_if_the_model_gets_it_wrong(self):
        llm = ScriptedLLM([Reply("", [ToolCall("preview_leave", {"leave_type": "wl", "start_date": "next friday"})]),
                           Reply("Sure, go ahead and take 3 days!")])
        out = run(llm, Runner(ALLOWED), "Can I take next friday off as wellness leave?")
        self.assertIn("✅ Server check: Wellness Leave 2026-12-11 to 2026-12-11, 1 working day(s), allowed.", out.text)
        self.assertIn("11 day(s) left in 2026", out.text)

    def test_a_refusal_from_the_server_is_shown(self):
        llm = ScriptedLLM([Reply("", [ToolCall("preview_leave", {"leave_type": "wl", "start_date": "yesterday"})]),
                           Reply("That should be fine.")])
        out = run(llm, Runner(REFUSED), "Can I take yesterday off as wellness leave?")
        self.assertIn("❌ Server check: not allowed. The start date is in the past.", out.text)

    def test_model_that_skips_tools_is_nudged_once(self):
        llm = ScriptedLLM([Reply("You have 12 days."), Reply("", [ToolCall("get_my_balance", {})]), Reply("12 left.")])
        out = run(llm, Runner("[]"), "How many wellness leaves do I have?")
        self.assertEqual(llm.calls[1][0][-1], {"role": "user", "content": NUDGE})
        self.assertEqual(out.used, ["get_my_balance({})"])
        self.assertNotIn("⚠️", out.text)

    def test_still_no_tool_after_the_nudge_gets_a_warning(self):
        llm = ScriptedLLM([Reply("12 days."), Reply("Really, 12 days.")])
        out = run(llm, Runner(), "How many wellness leaves do I have?")
        self.assertIn("⚠️ No tool was used", out.text)

    def test_small_talk_is_not_nudged_and_has_no_warning(self):
        llm = ScriptedLLM([Reply("Hello! How can I help with leave?")])
        out = run(llm, Runner(), "hello")
        self.assertEqual(len(llm.calls), 1)
        self.assertNotIn("⚠️", out.text)

    def test_a_crashing_tool_does_not_crash_the_chat(self):
        llm = ScriptedLLM([Reply("", [ToolCall("get_my_balance", {})]), Reply("Sorry, I could not read your balance.")])
        out = run(llm, Runner(fail=True), "How many leaves do I have?")
        self.assertIn("Tool error: server crashed", llm.calls[1][0][-1]["content"])
        self.assertIn("Sorry", out.text)

    def test_a_model_that_never_stops_calling_tools_is_cut_off(self):
        replies = [Reply("", [ToolCall("get_today", {})]) for _ in range(MAX_STEPS)] + [Reply("Here is what I found.")]
        llm = ScriptedLLM(replies)
        out = run(llm, Runner("today"), "What is the leave policy?")
        self.assertIsNone(llm.calls[-1][1])                      # the last call allows no tools
        self.assertEqual(len(out.used), MAX_STEPS)
        self.assertIn("Here is what I found.", out.text)

    def test_empty_answer_gets_a_polite_fallback(self):
        out = run(ScriptedLLM([Reply("")]), Runner(), "hello")
        self.assertIn("could not finish", out.text)

    def test_long_tool_results_are_trimmed(self):
        llm = ScriptedLLM([Reply("", [ToolCall("get_today", {})]), Reply("ok")])
        run(llm, Runner("x" * 20000), "What is the leave policy?")
        self.assertLessEqual(len(llm.calls[1][0][-1]["content"]), 3000)


class WriteRequestTests(unittest.TestCase):
    def test_plain_save_requests_are_answered_at_once_without_the_model(self):
        for msg in ("Please save that leave for me.", "save it", "Can you cancel my leave?", "Approve leave 1234",
                    "kindly submit this", "Go ahead and record it"):
            llm = ScriptedLLM([])                                    # any model call would raise
            out = run(llm, Runner(), msg)
            self.assertEqual(out.text, WRITE_REFUSAL, msg)
            self.assertEqual((llm.calls, out.used), ([], []), msg)

    def test_questions_about_applying_still_go_through_the_model_with_a_reminder(self):
        llm = ScriptedLLM([Reply("", [ToolCall("preview_leave", {"leave_type": "wl", "start_date": "friday"})]),
                           Reply("It looks fine.")])
        out = run(llm, Runner(ALLOWED), "Can I apply for wellness leave on friday?")
        self.assertIn(WRITE_REMINDER, out.text)
        self.assertIn("✅ Server check", out.text)

    def test_no_reminder_when_the_user_is_not_talking_about_saving(self):
        llm = ScriptedLLM([Reply("", [ToolCall("get_my_balance", {})]), Reply("12 left.")])
        self.assertNotIn(WRITE_REMINDER, run(llm, Runner("[]"), "How many leaves do I have?").text)

    def test_the_reminder_is_not_fed_back_to_the_model_as_history(self):
        h = [{"role": "assistant", "content": "Looks fine.\n\nℹ️ I can only check and explain. To save, use the Leave tab."}]
        self.assertEqual(clean_history(h), [{"role": "assistant", "content": "Looks fine."}])

    def test_the_prompt_tells_the_model_to_pass_a_number_of_days(self):
        self.assertIn("pass it as days and leave end_date empty", SYSTEM_PROMPT)

    def test_days_argument_reaches_the_tool_and_a_made_up_one_does_not(self):
        llm = ScriptedLLM([Reply("", [ToolCall("preview_leave", {"leave_type": "special", "start_date": "next Monday",
                                                                  "days": 5, "user_id": "bob"})]), Reply("Not allowed.")])
        runner = Runner(REFUSED)
        run(llm, runner, "Can I take 5 days of special leave starting next Monday?")
        self.assertEqual(runner.calls, [("preview_leave", {"leave_type": "special", "start_date": "next Monday", "days": 5})])


class HistoryTests(unittest.TestCase):
    def test_footers_and_empty_messages_are_removed_from_history(self):
        history = [{"role": "user", "content": "balance?"},
                   {"role": "assistant", "content": "12 left.\n\n✅ Server check: x\n\n🔧 Tools used: get_my_balance({})"},
                   {"role": "assistant", "content": ""},
                   {"role": "user", "content": [{"type": "text", "text": "thanks"}]}]
        self.assertEqual(clean_history(history), [{"role": "user", "content": "balance?"},
                                                  {"role": "assistant", "content": "12 left."},
                                                  {"role": "user", "content": "thanks"}])

    def test_history_is_sent_to_the_model(self):
        llm = ScriptedLLM([Reply("Yes.")])
        run(llm, Runner(), "and sick?", [{"role": "user", "content": "balance?"}, {"role": "assistant", "content": "12"}])
        self.assertEqual([m["role"] for m in llm.calls[0][0]], ["system", "user", "assistant", "user"])

    def test_which_messages_need_a_tool(self):
        for yes in ("How many leaves do I have?", "Can I take Friday off?", "what is the wellness policy"):
            self.assertTrue(needs_tool(yes), yes)
        for no in ("hello", "thanks!", "Good morning"):
            self.assertFalse(needs_tool(no), no)


if __name__ == "__main__":
    unittest.main()

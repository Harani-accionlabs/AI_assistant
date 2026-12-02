"""The web page: a Chat tab (AI agent, read-only) and a Leave tab (buttons that save, approve and cancel).

    python -m leave_assistant.web          then open the address it prints

PILOT ONLY: the "Signed in as" box is not real sign-in, because anyone can type any name. Keep this on
127.0.0.1 (the default) until company sign-in is added.
"""
if not __package__:
    raise SystemExit("This file is part of a package and cannot be run directly. "
                     "From the project folder run:  python -m leave_assistant.web")

import gradio as gr

from . import ui_actions as ui
from .agent import clean_history
from .bootstrap import clean_user_id, default_user, make_service
from .hub import AgentHub
from .llm import OllamaLLM

svc = make_service()
hub = AgentHub(OllamaLLM())


def who(text):
    try:
        return clean_user_id(text)
    except ValueError as e:
        raise gr.Error(str(e))


def respond(message, history, user):
    text = message if isinstance(message, str) else (message or {}).get("text", "")
    return hub.ask(who(user), text, history)


def refresh(user):
    u = who(user)
    return (ui.balance_rows(svc, u), ui.leave_rows(svc, u),
            gr.Dropdown(choices=ui.leave_choices(svc, u), value=None))


def do_preview(user, type_key, start, end):
    return ui.preview(svc, who(user), type_key, start, end)


def do_save(user, type_key, start, end, reason):
    u = who(user)
    return (ui.record_applied(svc, u, type_key, start, end, reason),) + refresh(user)


def do_change(user, leave_id, action, confirmed):
    if action == "cancel" and not confirmed:
        return (("Tick the box to confirm the cancellation.",) + refresh(user))
    return (ui.change_status(svc, who(user), leave_id, action),) + refresh(user)


with gr.Blocks(title="Leave Assistant") as demo:
    gr.Markdown(f"## Leave Assistant\n{svc.policy['organization']}")
    user_box = gr.Textbox(label="Signed in as (pilot only: not real sign-in)", value=default_user())

    with gr.Tab("Chat"):
        gr.Markdown("Ask about your balance, the policy, or whether you can take leave. "
                    "The assistant can only **read and check**. Saving is done in the Leave tab.")
        gr.ChatInterface(respond, additional_inputs=[user_box], examples=[
            ["How many wellness leaves do I have left?", default_user()],
            ["Can I take next Friday off as wellness leave?", default_user()],
            ["What is the leave policy?", default_user()],
        ])

    with gr.Tab("Leave"):
        gr.Markdown("Check a request, and after you apply in the company system, save it here. "
                    "Dates can be `2026-12-15`, `15 December` or `next Friday`.")
        with gr.Row():
            type_box = gr.Dropdown(label="Leave type", choices=ui.type_choices(svc))
            start_box = gr.Textbox(label="Start date", placeholder="next Friday")
            end_box = gr.Textbox(label="End date (optional)")
        reason_box = gr.Textbox(label="Reason (optional)")
        with gr.Row():
            preview_btn = gr.Button("Check")
            save_btn = gr.Button("Save: I applied in the company system", variant="primary")
        result = gr.Markdown()

        gr.Markdown("**Balance (current leave year)**")
        balance_table = gr.Dataframe(headers=["Type", "Year", "Entitled", "Used", "Awaiting approval", "Remaining"],
                                     interactive=False)
        gr.Markdown("**My leaves**")
        leaves_table = gr.Dataframe(headers=["Id", "Type", "Start", "End", "Status", "Reason"], interactive=False)

        gr.Markdown("**Change a leave**")
        pick = gr.Dropdown(label="Leave", choices=[])
        sure = gr.Checkbox(label="I want to cancel this leave")
        with gr.Row():
            approve_btn = gr.Button("Mark approved (manager approved it)")
            reject_btn = gr.Button("Mark rejected")
            cancel_btn = gr.Button("Cancel", variant="stop")
            refresh_btn = gr.Button("Refresh")

        tables = [balance_table, leaves_table, pick]
        preview_btn.click(do_preview, [user_box, type_box, start_box, end_box], result)
        save_btn.click(do_save, [user_box, type_box, start_box, end_box, reason_box], [result] + tables)
        approve_btn.click(lambda u, p: do_change(u, p, "approve", True), [user_box, pick], [result] + tables)
        reject_btn.click(lambda u, p: do_change(u, p, "reject", True), [user_box, pick], [result] + tables)
        cancel_btn.click(lambda u, p, c: do_change(u, p, "cancel", c), [user_box, pick, sure], [result] + tables)
        refresh_btn.click(refresh, user_box, tables)
        user_box.change(refresh, user_box, tables)
        demo.load(refresh, user_box, tables)

if __name__ == "__main__":
    demo.launch()

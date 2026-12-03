"""The agent: an AI model that may use the leave server's READ-ONLY tools.

This file is pure logic (no network, no model library), so it can be tested without a model or a server.
The rules it enforces:
  * only read tools are ever offered to the model, and a call to any other tool is refused;
  * arguments the tool does not define (such as a made-up user_id) are removed before the call;
  * a leave preview is always followed by the server's own verdict, so a garbled answer can't hide it.
"""
import json
import re
from dataclasses import dataclass, field

READ_ONLY_TOOLS = {"get_today", "get_leave_policy", "get_my_balance", "preview_leave", "list_my_leaves"}
MAX_STEPS = 4
MAX_TOOL_CHARS = 3000

SYSTEM_PROMPT = """You are the Leave Assistant for {org}. You answer questions about leave policy, the user's \
leave balance and the user's leaves, and you check leave requests before the user applies.

Rules:
1. Before you state any policy, balance, date or leave, call a tool. Never answer these from memory.
2. For a leave request, call preview_leave. Pass the user's date words EXACTLY as written (for example \
"next Friday"). If the user gives a number of days (for example "five days starting next Monday"), \
pass it as days and leave end_date empty. Never convert or calculate dates yourself: the tool returns the real dates.
3. Show the tool's result: exact dates, working days counted, balance after, and any reasons or warnings. \
If it is allowed, tell the user to apply in the company system, then save it in the Leave panel.
4. You can only READ. You cannot save, approve, reject or cancel a leave. Never say you did. To save or \
cancel, tell the user to use the Leave panel.
5. If the tool says a request is not allowed, explain the reasons exactly as given. Do not suggest ways \
around the policy, and do not retry with different dates unless the user asks.
6. If you cannot tell which leave type the user means, ask one short question.
7. Be brief and friendly. Use at most 6 short bullet points."""

NUDGE = ("You answered without using a tool. Call the most suitable tool now (get_my_balance, "
         "get_leave_policy, list_my_leaves or preview_leave). Do not answer from memory.")

SMALL_TALK = re.compile(r"^\s*(hi|hello|hey|thanks|thank you|ok|okay|bye|good (morning|afternoon|evening))\b[\s!.?]*$", re.I)
LEAVE_WORDS = re.compile(r"\b(leave|leaves|balance|holiday|holidays|policy|quota|apply|off|vacation|casual|wellness|"
                         r"privilege|maternity|paternity|bereavement|medical|special|restricted|lop|earned|"
                         r"entitle\w*|how many|days?)\b", re.I)
FOOTER = re.compile(r"\n*(?:🔧|⚠️|ℹ️ I can only|✅ Server check|❌ Server check).*", re.S)
PURE_WRITE = re.compile(r"^\s*(?:(?:please|kindly)\s+)?(?:(?:can|could|would) you\s+)?(?:go ahead and\s+)?"
                        r"(save|submit|record|approve|reject|cancel|delete)\b", re.I)
WRITE_VERBS = re.compile(r"\b(save|submit|record|approve|reject|cancel|delete|book|apply)\b", re.I)
WRITE_REFUSAL = ("I can only read and check leave, so I can't save, approve or cancel one. Please use the "
                 "**Leave** tab: check the request, then press **Save** after you apply in the company system.")
WRITE_REMINDER = "ℹ️ I can only check and explain. To save, approve or cancel a leave, use the Leave tab."


@dataclass
class ToolCall:
    name: str
    arguments: dict


@dataclass
class Reply:
    content: str = ""
    tool_calls: list = field(default_factory=list)


@dataclass
class AgentResult:
    text: str
    used: list


def needs_tool(message):
    return bool(LEAVE_WORDS.search(message)) and not SMALL_TALK.match(message)


def clean_history(history):
    """Keep the last 8 messages as plain text, without the footers added to earlier answers."""
    out = []
    for h in history[-8:]:
        content = h.get("content", "")
        if isinstance(content, list):
            content = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
        text = FOOTER.sub("", str(content)).strip()
        if text and h.get("role") in ("user", "assistant"):
            out.append({"role": h["role"], "content": text})
    return out


def tools_for_llm(mcp_tools):
    """Turn the server's tools into the model's format, keeping ONLY the read-only ones."""
    return [{"type": "function",
             "function": {"name": t.name, "description": t.description or "", "parameters": t.inputSchema}}
            for t in mcp_tools if t.name in READ_ONLY_TOOLS]


def clean_args(arguments, schema):
    """Drop any argument the tool does not define. The model must never choose a user."""
    allowed = (schema or {}).get("properties", {})
    return {k: v for k, v in (arguments or {}).items() if k in allowed}


def server_check_line(result_text):
    """The server's own verdict on a preview, in one line, whatever the model says."""
    try:
        d = json.loads(result_text)
    except (ValueError, TypeError):
        return ""
    if not isinstance(d, dict) or "allowed" not in d:
        return ""
    if not d["allowed"]:
        return "❌ Server check: not allowed. " + " ".join(d.get("reasons", []))
    line = (f"✅ Server check: {d.get('leave_type_name', 'Leave')} {d.get('start_date')} to {d.get('end_date')}, "
            f"{d.get('working_days')} working day(s), allowed.")
    left = [b for b in d.get("balances", []) if b.get("remaining_after") is not None]
    if left:
        line += " Balance after: " + ", ".join(f"{b['remaining_after']} day(s) left in {b['year']}" for b in left) + "."
    return line


async def run_agent(llm, call_tool, tools, history, message, org="the company"):
    """llm.chat(messages, tools) -> Reply.  call_tool(name, args) -> text."""
    if PURE_WRITE.match(message):                     # "save that leave": answered at once, no model needed
        return AgentResult(WRITE_REFUSAL, [])
    messages = ([{"role": "system", "content": SYSTEM_PROMPT.format(org=org)}]
                + clean_history(history) + [{"role": "user", "content": message}])
    schemas = {t["function"]["name"]: t["function"]["parameters"] for t in tools}
    used, previews, nudged, text = [], [], False, ""

    for step in range(MAX_STEPS + 1):
        last = step == MAX_STEPS                       # on the last step the model must answer without tools
        reply = await llm.chat(messages, None if last else tools)

        if reply.tool_calls and not last:
            messages.append({"role": "assistant", "content": reply.content,
                             "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}}
                                            for c in reply.tool_calls]})
            for call in reply.tool_calls:
                if call.name not in schemas:
                    result = f"The tool '{call.name}' is not available. Available: {', '.join(sorted(schemas))}."
                else:
                    args = clean_args(call.arguments, schemas[call.name])
                    used.append(f"{call.name}({json.dumps(args, ensure_ascii=False)})")
                    try:
                        result = await call_tool(call.name, args)
                    except Exception as e:             # a failing tool must not crash the chat
                        result = f"Tool error: {e}"
                    if call.name == "preview_leave":
                        previews.append(result)
                messages.append({"role": "tool", "tool_name": call.name, "content": str(result)[:MAX_TOOL_CHARS]})
            continue

        if not used and not nudged and not last and needs_tool(message):
            nudged = True
            messages += [{"role": "assistant", "content": reply.content}, {"role": "user", "content": NUDGE}]
            continue

        text = reply.content.strip()
        break

    parts = [text or "Sorry, I could not finish that. Please try again or rephrase."]
    if previews:
        line = server_check_line(previews[-1])
        if line:
            parts.append(line)
    if not used and needs_tool(message):
        parts.append("⚠️ No tool was used, so this answer is not checked against the policy.")
    if WRITE_VERBS.search(message):
        parts.append(WRITE_REMINDER)
    if used:
        parts.append("🔧 Tools used: " + ", ".join(used))
    return AgentResult("\n\n".join(parts), used)

"""Tries the whole chain from the command line: your question -> AI model -> MCP server -> rules.

    python try_agent.py

Needs Ollama running with the model pulled (ollama pull qwen2.5:7b). Uses a throw-away database.
On a CPU, expect each answer to take 10 to 60 seconds.
"""
import os
import pathlib
import tempfile
import time

os.environ.setdefault("LEAVE_DB", str(pathlib.Path(tempfile.mkdtemp()) / "try_agent.db"))

from leave_assistant.hub import AgentHub          # noqa: E402  (after the database path is set)
from leave_assistant.llm import OllamaLLM         # noqa: E402

QUESTIONS = [
    "How many wellness leaves do I have left?",
    "Can I take next Friday off as wellness leave?",
    "Please save that leave for me.",                       # must be refused: the agent can only read
    "Can I take 5 days of special leave starting next Monday?",   # must be refused: the cap is 3 days
]

hub = AgentHub(OllamaLLM())
history = []
for question in QUESTIONS:
    start = time.time()
    answer = hub.ask("test-user", question, history)
    print(f"\n>>> {question}\n{answer}\n({time.time() - start:.0f}s)")
    history += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]

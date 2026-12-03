"""The only file that knows which AI model is used. To switch models, change this file only."""
import os

from .agent import Reply, ToolCall


class OllamaLLM:
    """A local model through Ollama (free, runs on this computer)."""

    def __init__(self, model=None):
        self.model = model or os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")

    async def chat(self, messages, tools=None):
        import ollama
        response = await ollama.AsyncClient().chat(
            model=self.model, messages=messages, tools=tools, keep_alive="30m",
            options={"num_ctx": 4096, "temperature": 0.1, "repeat_penalty": 1.1, "num_predict": 500})
        msg = response.message
        calls = [ToolCall(c.function.name, dict(c.function.arguments)) for c in (msg.tool_calls or [])]
        return Reply(msg.content or "", calls)

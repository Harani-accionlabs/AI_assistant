"""Teams assistant MCP server with ZERO third-party packages (Python standard library only).

Nothing to pip install: no 'mcp' package, no 'requests', no virtual environment needed.
It speaks the MCP protocol itself (JSON-RPC over stdin/stdout) and offers the same tools as teams_server.py.

Run:  python leave_assistant/teams_server_lite.py
It also does not import leave_assistant/__init__.py, so it cannot be broken by the rest of the project.
"""
import importlib
import inspect
import json
import sys
import types
from pathlib import Path

# Load the sibling modules as a private package, without running the project's own __init__.py.
_PKG = "_teams_lite"
_pkg = types.ModuleType(_PKG)
_pkg.__path__ = [str(Path(__file__).resolve().parent)]
sys.modules[_PKG] = _pkg
teams_tools = importlib.import_module(f"{_PKG}.teams_tools")

DEFAULT_PROTOCOL = "2025-06-18"
_JSON_TYPES = {str: "string", int: "integer", bool: "boolean", float: "number"}


def _schema(fn):
    props, required = {}, []
    for p in inspect.signature(fn).parameters.values():
        props[p.name] = {"type": _JSON_TYPES.get(p.annotation, "string")}
        if p.default is inspect.Parameter.empty:
            required.append(p.name)
        else:
            props[p.name]["default"] = p.default
    out = {"type": "object", "properties": props}
    if required:
        out["required"] = required
    return out


def _coerce(fn, args):
    """Clients usually send correct types; be forgiving if a number or boolean arrives as text."""
    params = inspect.signature(fn).parameters
    clean = {}
    for key, value in (args or {}).items():
        want = params[key].annotation if key in params else str
        if want is int and not isinstance(value, int):
            value = int(value)
        elif want is bool and not isinstance(value, bool):
            value = str(value).strip().lower() in ("true", "1", "yes")
        elif want is str and not isinstance(value, str):
            value = str(value)
        clean[key] = value
    return clean


class MiniMCP:
    """Just enough of the MCP protocol: initialize, tools and prompts, over newline-delimited JSON."""

    def __init__(self, name):
        self.name, self.tools, self.prompts = name, {}, {}

    def tool(self, name=None):
        def deco(fn):
            self.tools[name or fn.__name__] = fn
            return fn
        return deco

    def prompt(self, name=None):
        def deco(fn):
            self.prompts[name or fn.__name__] = fn
            return fn
        return deco

    # ---- protocol
    def handle(self, msg):
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:                      # notifications (e.g. notifications/initialized) get no reply
            return None
        try:
            if method == "initialize":
                result = {"protocolVersion": params.get("protocolVersion") or DEFAULT_PROTOCOL,
                          "capabilities": {"tools": {"listChanged": False}, "prompts": {"listChanged": False}},
                          "serverInfo": {"name": self.name, "version": "1.0.0"}}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": [{"name": n, "description": (inspect.getdoc(f) or "").strip(),
                                     "inputSchema": _schema(f)} for n, f in self.tools.items()]}
            elif method == "tools/call":
                result = self._call(params)
            elif method == "prompts/list":
                result = {"prompts": [{"name": n, "description": (inspect.getdoc(f) or "").strip(),
                                       "arguments": [{"name": a, "required": True}
                                                     for a in inspect.signature(f).parameters]}
                                      for n, f in self.prompts.items()]}
            elif method == "prompts/get":
                fn = self.prompts.get(params.get("name"))
                if fn is None:
                    return self._error(mid, -32602, "Unknown prompt")
                text = fn(**(params.get("arguments") or {}))
                result = {"messages": [{"role": "user", "content": {"type": "text", "text": text}}]}
            else:
                return self._error(mid, -32601, f"Method not found: {method}")
        except KeyError as e:
            return self._error(mid, -32602, f"Unknown name: {e}")
        except Exception as e:  # never crash the server on one bad request
            return self._error(mid, -32603, f"{e.__class__.__name__}: {e}")
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def _call(self, params):
        fn = self.tools[params["name"]]
        try:
            out = fn(**_coerce(fn, params.get("arguments")))
            return {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=True)}], "isError": False}
        except Exception as e:  # tool errors are reported to the model, not raised
            return {"content": [{"type": "text", "text": f"{e.__class__.__name__}: {e}"}], "isError": True}

    @staticmethod
    def _error(mid, code, message):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}

    def run(self):
        for stream in (sys.stdin, sys.stdout):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            reply = self.handle(msg)
            if reply is not None:
                sys.stdout.write(json.dumps(reply) + "\n")
                sys.stdout.flush()


mcp = MiniMCP("teams-assistant")
teams_tools.register(mcp)

if __name__ == "__main__":
    print("teams-assistant (no dependencies) starting", file=sys.stderr)
    mcp.run()
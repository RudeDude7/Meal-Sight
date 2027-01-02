# ruff: noqa: E501
"""Write docs/API_REFERENCE.md from the code: the MCP tools, the REST routes and the WebSocket messages.

Nothing in the document is typed by hand. The MCP tools are read with `ast` from the three server modules (no import,
so no database and no key is needed); the REST routes come from the FastAPI application's own route table; the
WebSocket messages come from the pydantic models in `mealsight.api.messages`. The backend test
`tests/test_api_reference.py` fails when the committed file differs from what this script generates.

Usage (from mealsight/backend): PYTHONPATH=. python ../scripts/gen_api_reference.py
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "docs" / "API_REFERENCE.md"
SERVERS = ("recipe_engine", "pantry_manager", "user_intelligence")
SERVER_DIR = ROOT / "backend" / "mealsight" / "mcp_servers"

# Importing the application builds its settings object, which refuses to exist without the three keys. Routes do
# not depend on their values, so placeholders keep the output identical on every machine.
for _name in ("MISTRAL_API_KEY", "GROQ_API_KEY", "OPENWEATHER_API_KEY"):
    os.environ.setdefault(_name, "placeholder-not-a-key")


def _first_paragraph(doc: str | None) -> str:
    if not doc:
        return ""
    text = " ".join(doc.strip().split("\n\n")[0].split())
    return text if len(text) <= 220 else text[:217].rsplit(" ", 1)[0] + "..."


def _is_tool(node: ast.AST) -> bool:
    if not isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
        return False
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Attribute) and target.attr == "tool":
            return True
    return False


def mcp_tools(server: str) -> list[tuple[str, str, str]]:
    tree = ast.parse((SERVER_DIR / server / "server.py").read_text())
    rows: list[tuple[str, str, str]] = []
    for node in tree.body:
        if _is_tool(node):
            assert isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef)
            params = ast.unparse(node.args)
            rows.append((node.name, params, _first_paragraph(ast.get_docstring(node))))
    return sorted(rows)


def rest_routes() -> tuple[list[tuple[str, str, str, str]], list[str]]:
    """HTTP operations from the application's OpenAPI document; WebSocket paths from the websocket router."""
    from fastapi.routing import APIWebSocketRoute

    from mealsight.api.app import app
    from mealsight.api.routers import ws

    http: list[tuple[str, str, str, str]] = []
    for path, operations in app.openapi()["paths"].items():
        for method, operation in operations.items():
            http.append(
                (
                    path,
                    method.upper(),
                    operation.get("summary", ""),
                    _first_paragraph(operation.get("description")),
                )
            )
    sockets = [route.path for route in ws.router.routes if isinstance(route, APIWebSocketRoute)]
    return sorted(http), sorted(sockets)


def ws_messages() -> tuple[int, list[tuple[str, str, list[tuple[str, str]], str]]]:
    from mealsight.api.messages import MESSAGE_CLASSES_BY_TYPE, WS_PROTOCOL_VERSION, BaseWSMessage

    shared = set(BaseWSMessage.model_fields)
    rows = []
    for type_name, cls in MESSAGE_CLASSES_BY_TYPE.items():
        fields = [
            (name, str(field.annotation).replace("typing.", "").replace("<class '", "").replace("'>", ""))
            for name, field in cls.model_fields.items()
            if name not in shared
        ]
        rows.append((type_name, cls.__name__, fields, _first_paragraph(cls.__doc__)))
    return WS_PROTOCOL_VERSION, rows


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def render() -> str:
    out: list[str] = []
    add = out.append
    add("# API reference")
    add("")
    add("**Generated** by `scripts/gen_api_reference.py` from the code. Do not edit by hand: a backend test")
    add(
        "(`tests/test_api_reference.py`) fails when this file differs from what the script writes. To refresh it, run"
    )
    add("`PYTHONPATH=. python ../scripts/gen_api_reference.py` from `mealsight/backend`.")
    add("")
    tools = {server: mcp_tools(server) for server in SERVERS}
    http, sockets = rest_routes()
    version, messages = ws_messages()
    total = sum(len(rows) for rows in tools.values())
    per_server = ", ".join(server.replace("_", "-") + " " + str(len(tools[server])) for server in SERVERS)
    add(
        f"{total} MCP tools ({per_server}), "
        f"{len(http)} REST operations, {len(sockets)} WebSocket endpoint(s), {len(messages)} WebSocket message types."
    )
    add("")
    add("## MCP tools")
    add("")
    add(
        "Three FastMCP servers run as stdio subprocesses of the API. The agent and the REST layer call them; nothing"
    )
    add("outside the backend does. Descriptions are the first paragraph of each tool's docstring.")
    for server in SERVERS:
        add("")
        add(f"### {server.replace('_', '-')} ({len(tools[server])} tools)")
        add("")
        add("| Tool | Parameters | What it does |")
        add("|---|---|---|")
        for name, params, doc in tools[server]:
            add(f"| `{name}` | `{_cell(params)}` | {_cell(doc)} |")
    add("")
    add("## REST routes")
    add("")
    add("| Method | Path | Operation | What it does |")
    add("|---|---|---|---|")
    for path, method, summary, doc in http:
        add(f"| {method} | `{path}` | {_cell(summary)} | {_cell(doc)} |")
    add("")
    add("## WebSocket")
    add("")
    for path in sockets:
        add(
            f"Endpoint: `{path}`. A run is started over REST, which returns a session id; the client then subscribes here"
        )
        add("and receives the run's messages as JSON text frames. The socket is not origin-checked")
        add(
            "(`docs/KNOWN_ISSUES.md`, item 3). An unknown session id gets an `error` message and the socket is closed."
        )
    add("")
    add(
        f"Every message carries `type`, `version` (currently {version}), `session_id` and `timestamp`, plus the fields below."
    )
    add("")
    add("| `type` | Model | Extra fields | What it is |")
    add("|---|---|---|---|")
    for type_name, cls_name, fields, doc in messages:
        shown = ", ".join(f"`{n}`: `{_cell(t)}`" for n, t in fields) or "none"
        add(f"| `{type_name}` | `{cls_name}` | {shown} | {_cell(doc)} |")
    add("")
    return "\n".join(out)


def main() -> int:
    sys.path.insert(0, str(ROOT / "backend"))
    TARGET.write_text(render())
    print(f"wrote {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

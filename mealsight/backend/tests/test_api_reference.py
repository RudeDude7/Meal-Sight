"""docs/API_REFERENCE.md is generated from the code and must not drift from it (the tool counts in the
deployment guide were wrong for exactly this reason: nothing tied them to the servers)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "scripts" / "gen_api_reference.py"


def _generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("gen_api_reference", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_api_reference_is_what_the_code_generates() -> None:
    generator = _generator()
    assert generator.TARGET.read_text() == generator.render(), (
        "run: PYTHONPATH=. python ../scripts/gen_api_reference.py (from mealsight/backend)"
    )


def test_the_reference_lists_every_tool_the_servers_register() -> None:
    """A second route to the same number: the generator reads `ast`; this counts the decorators."""
    generator = _generator()
    for server in generator.SERVERS:
        source = (generator.SERVER_DIR / server / "server.py").read_text()
        assert len(generator.mcp_tools(server)) == source.count("@mcp.tool"), server


def test_the_deployment_guide_states_the_real_tool_counts() -> None:
    generator = _generator()
    counts = [len(generator.mcp_tools(server)) for server in generator.SERVERS]
    guide = (generator.ROOT / "docs" / "DEPLOYMENT.md").read_text()
    expected = f"{counts[0]}, {counts[1]} and {counts[2]} MCP tools"
    assert expected in guide, f"DEPLOYMENT.md should say '{expected}'"

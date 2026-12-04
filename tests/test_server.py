"""The MCP layer: four tools, descriptions, and error envelopes an agent can act on."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from paper_radar_mcp import sources
from paper_radar_mcp.server import mcp

EXPECTED_TOOLS = {"search_papers", "daily_digest", "get_paper_details", "export_markdown"}


def _call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = asyncio.run(mcp.call_tool(name, arguments))
    assert result.content, f"{name} returned no content"
    return json.loads(result.content[0].text)


def test_server_exposes_four_tools() -> None:
    tools = asyncio.run(mcp.list_tools())
    assert {tool.name for tool in tools} == EXPECTED_TOOLS
    for tool in tools:
        assert tool.description, f"{tool.name} has no description"


def test_blank_query_returns_an_error_envelope() -> None:
    body = _call("search_papers", {"query": "   "})
    assert "error" in body
    assert body["hint"] == "Check the argument and try again."


def test_search_papers_through_mcp(monkeypatch) -> None:
    from tests.conftest import ARXIV_FEED

    monkeypatch.setattr(sources, "fetch_arxiv", lambda *a, **k: sources.parse_arxiv(ARXIV_FEED))
    body = _call("search_papers", {"query": "protein", "sources": ["arxiv"], "max_results": 2})
    assert body["count"] == 2
    assert body["results"][0]["source"] == "arxiv"


def test_bad_identifier_is_explained() -> None:
    body = _call("get_paper_details", {"identifier": "the paper about antibodies"})
    assert "Cannot tell what" in body["error"]

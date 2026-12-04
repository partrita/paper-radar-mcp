"""Live checks against the real APIs. Skipped unless PAPER_RADAR_LIVE=1.

    PAPER_RADAR_LIVE=1 pytest -m live
"""

from __future__ import annotations

import os

import pytest

from paper_radar_mcp import papers, sources
from paper_radar_mcp.sources import SOURCE_LABELS

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.getenv("PAPER_RADAR_LIVE") != "1", reason="set PAPER_RADAR_LIVE=1 to call the APIs"
    ),
]


@pytest.mark.parametrize("name", ["arxiv", "biorxiv", "pubmed"])
def test_each_source_answers(name: str) -> None:
    fetcher = sources.FETCHERS[name]
    records = fetcher("antibody", max_results=2, days=120)
    if not records:
        pytest.skip(f"{SOURCE_LABELS[name]} returned no hits for the window")
    assert records[0]["title"]
    assert records[0]["url"]


def test_combined_search_and_detail() -> None:
    body = papers.search_papers("protein language model", days=180, max_results=3)
    assert body["count"] >= 1, body.get("warnings")
    assert body["results"][0]["date"]
    paper = papers.get_paper_details(body["results"][0]["id"])
    assert paper["title"]
    assert paper["abstract"]

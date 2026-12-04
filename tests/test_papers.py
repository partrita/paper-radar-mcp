"""Merging, digest, detail lookup and Markdown rendering. Network calls are stubbed."""

from __future__ import annotations

import datetime as dt

import pytest

from paper_radar_mcp import papers, sources
from tests.conftest import ARXIV_FEED, EFETCH_XML, EPMC_JSON, ESUMMARY_JSON


def test_normalize_title_ignores_case_and_punctuation() -> None:
    assert papers.normalize_title("GROVE: a protein model!") == "grove a protein model"


def test_dedupe_prefers_doi_and_merges_sources(monkeypatch) -> None:
    monkeypatch.setattr(sources, "fetch_arxiv", lambda *a, **k: sources.parse_arxiv(ARXIV_FEED))
    monkeypatch.setattr(
        sources, "fetch_biorxiv", lambda *a, **k: sources.parse_europepmc(EPMC_JSON)
    )
    monkeypatch.setattr(
        sources,
        "fetch_pubmed",
        lambda *a, **k: sources.parse_pubmed_summary(ESUMMARY_JSON),
    )
    result = papers.search_papers("protein language model", max_results=10)
    assert result["found"] == 4  # 6 hits, two pairs merged
    grove = result["results"][0]
    assert grove["source"] == "arxiv"
    assert grove["also_in"] == ["biorxiv"]
    assert grove["date"] == "2026-12-04"
    # The longer abstract (from Europe PMC) wins.
    assert grove["abstract"].startswith("Preprint version of the GROVE model")
    scaling = [item for item in result["results"] if "Scaling laws" in item["title"]][0]
    assert scaling["also_in"] == ["biorxiv"]


def test_search_is_newest_first(monkeypatch) -> None:
    monkeypatch.setattr(sources, "fetch_arxiv", lambda *a, **k: sources.parse_arxiv(ARXIV_FEED))
    monkeypatch.setattr(sources, "fetch_biorxiv", lambda *a, **k: [])
    monkeypatch.setattr(sources, "fetch_pubmed", lambda *a, **k: [])
    dates = [item["date"] for item in papers.search_papers(
        "protein", chosen_sources=["arxiv"], max_results=5)["results"]]
    assert dates == sorted(dates, reverse=True)


def test_one_failing_source_becomes_a_warning(monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise sources.SourceError("arxiv: HTTP 503")

    monkeypatch.setattr(sources, "fetch_arxiv", boom)
    monkeypatch.setattr(
        sources, "fetch_biorxiv", lambda *a, **k: sources.parse_europepmc(EPMC_JSON)
    )
    monkeypatch.setattr(sources, "fetch_pubmed", lambda *a, **k: [])
    result = papers.search_papers("antibody", max_results=5)
    assert result["count"] == 2
    assert result["warnings"] == [{"source": "arxiv", "error": "arxiv: HTTP 503"}]


def test_search_respects_source_selection(monkeypatch) -> None:
    called: list[str] = []

    def record(name, value):
        def inner(*args, **kwargs):
            called.append(name)
            return value

        return inner

    monkeypatch.setattr(sources, "fetch_arxiv", record("arxiv", []))
    monkeypatch.setattr(sources, "fetch_biorxiv", record("biorxiv", []))
    monkeypatch.setattr(sources, "fetch_pubmed", record("pubmed", []))
    result = papers.search_papers("x", chosen_sources=["pubmed"], max_results=3)
    assert called == ["pubmed"]
    assert result["sources"] == ["pubmed"]


def test_search_rejects_unknown_source() -> None:
    with pytest.raises(ValueError, match="Unknown source"):
        papers.search_papers("x", chosen_sources=["scopus"])


def test_search_rejects_blank_query() -> None:
    with pytest.raises(ValueError):
        papers.search_papers("  ")


def test_daily_digest_groups_and_dedupes(monkeypatch) -> None:
    calls: list[str] = []

    def fake_arxiv(query, **kwargs):
        calls.append(query)
        return sources.parse_arxiv(ARXIV_FEED)

    monkeypatch.setattr(sources, "fetch_arxiv", fake_arxiv)
    monkeypatch.setattr(sources, "fetch_biorxiv", lambda *a, **k: [])
    monkeypatch.setattr(sources, "fetch_pubmed", lambda *a, **k: [])
    digest = papers.daily_digest(
        ["protein language model", "antibody developability"],
        days=2,
        today=dt.date(2026, 12, 5),
    )
    assert calls == ["protein language model", "antibody developability"]
    assert digest["generated"] == "2026-12-05"
    assert digest["total"] == 2  # the second keyword adds nothing new
    assert digest["sections"][0]["count"] == 2
    assert digest["sections"][1]["papers"] == []


def test_daily_digest_limits(monkeypatch) -> None:
    with pytest.raises(ValueError):
        papers.daily_digest([])
    with pytest.raises(ValueError, match="8 keywords"):
        papers.daily_digest([f"k{index}" for index in range(9)])


@pytest.mark.parametrize(
    ("identifier", "expected"),
    [
        ("2612.05134", "arxiv"),
        ("arXiv:2612.05134v2", "arxiv"),
        ("10.1101/2026.12.01.123456", "doi"),
        ("PPR1384125", "biorxiv"),
        ("PMC7654321", "biorxiv"),
        ("39000001", "pubmed"),
    ],
)
def test_classify_identifier(identifier: str, expected: str) -> None:
    assert papers.classify_identifier(identifier) == expected


def test_classify_identifier_rejects_nonsense() -> None:
    with pytest.raises(ValueError):
        papers.classify_identifier("my favourite paper")


def test_get_paper_details_routes_by_identifier(monkeypatch) -> None:
    monkeypatch.setattr(
        sources,
        "fetch_arxiv_by_id",
        lambda value: {"source": "arxiv", "id": value, "abstract": "a"},
    )
    monkeypatch.setattr(
        sources,
        "fetch_europepmc_by_id",
        lambda value: {"source": "biorxiv", "id": value, "abstract": "b"},
    )
    monkeypatch.setattr(
        sources, "fetch_pubmed_by_id", lambda value: {"source": "pubmed", "id": value}
    )
    doi = papers.get_paper_details("10.1101/2026.12.01.123456")
    assert doi["looked_up_as"] == "doi"
    assert doi["source"] == "biorxiv"

    arxiv = papers.get_paper_details("2612.05134")
    assert arxiv["looked_up_as"] == "arxiv"

    pubmed = papers.get_paper_details("39000001")
    assert pubmed["looked_up_as"] == "pubmed"
    assert "No abstract" in pubmed["abstract"]  # explains the gap instead of lying


def test_get_paper_details_rejects_unknown_source() -> None:
    with pytest.raises(ValueError, match="Unknown source"):
        papers.get_paper_details("2612.05134", source="hal")


def test_render_markdown_contains_links_and_abstracts(monkeypatch) -> None:
    from tests.conftest import FakeHTTP

    fake = FakeHTTP(
        routes={
            sources.ARXIV_API: ARXIV_FEED,
            sources.EUROPEPMC_API: EPMC_JSON,
            sources.NCBI_ESEARCH: '{"esearchresult": {"idlist": []}}',
        }
    )
    monkeypatch.setattr(sources, "_http_get", fake)
    body = papers.render_markdown(
        "protein language model", days=7, max_results=2, today=dt.date(2026, 12, 5)
    )
    markdown = body["markdown"]
    assert markdown.startswith("# Paper radar — protein language model")
    assert "generated 2026-12-05" in markdown
    assert "[2612.05134](https://arxiv.org/abs/2612.05134)" in markdown
    assert "also in bioRxiv" in markdown
    assert "[10.1101/2026.12.01.123456](https://doi.org/10.1101/2026.12.01.123456)" in markdown
    assert "et al." in markdown
    assert body["count"] == 2
    # PubMed returned no ids; that is not an error and must not add a warning.
    assert "warnings" not in body


def test_render_markdown_reports_source_warnings(monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise sources.SourceError("eutils: HTTP 429")

    monkeypatch.setattr(sources, "fetch_arxiv", lambda *a, **k: [])
    monkeypatch.setattr(sources, "fetch_biorxiv", lambda *a, **k: [])
    monkeypatch.setattr(sources, "fetch_pubmed", boom)
    body = papers.render_markdown("x", max_results=3)
    assert "No papers matched" in body["markdown"]
    assert "pubmed: eutils: HTTP 429" in body["markdown"]
    assert body["warnings"][0]["source"] == "pubmed"


def test_pubmed_detail_through_fake_http(monkeypatch) -> None:
    from tests.conftest import FakeHTTP

    fake = FakeHTTP(routes={sources.NCBI_EFETCH: EFETCH_XML})
    monkeypatch.setattr(sources, "_http_get", fake)
    record = papers.get_paper_details("39000001")
    assert record["title"].startswith("Impact of antibody formats")
    assert record["date"] == "2024-06-23"
    assert record["venue"] == "mAbs"


def test_europepmc_detail_through_fake_http(monkeypatch) -> None:
    from tests.conftest import FakeHTTP

    fake = FakeHTTP(routes={sources.EUROPEPMC_API: EPMC_JSON})
    monkeypatch.setattr(sources, "_http_get", fake)
    record = papers.get_paper_details("10.1101/2026.12.01.123456")
    assert record["id"] == "PPR1384125"
    assert record["looked_up_as"] == "doi"
    _, params = fake.calls[0]
    assert params["query"].startswith('DOI:"10.1101')

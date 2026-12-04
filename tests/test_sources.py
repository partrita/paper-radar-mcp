"""Parser and query-builder tests for the three sources. No network."""

from __future__ import annotations

import datetime as dt
import re

import pytest

from paper_radar_mcp import sources
from tests.conftest import ARXIV_FEED, EFETCH_XML, EPMC_JSON, ESEARCH_JSON, ESUMMARY_JSON


def test_arxiv_query_quotes_plain_text() -> None:
    assert sources.arxiv_query("protein  language   model") == (
        'all:"protein" AND all:"language" AND all:"model"'
    )


def test_arxiv_query_passes_field_syntax_through() -> None:
    raw = 'ti:"antibody" AND abs:developability'
    assert sources.arxiv_query(raw) == raw


def test_arxiv_query_rejects_empty() -> None:
    with pytest.raises(ValueError):
        sources.arxiv_query("   ")


def test_arxiv_params_add_date_window() -> None:
    params = sources.arxiv_search_params(
        "protein language model", max_results=3, days=3, today=dt.date(2026, 12, 5)
    )
    assert params["max_results"] == 3
    assert params["sortBy"] == "submittedDate"
    assert "submittedDate:[202612020000 TO 202612052359]" in params["search_query"]


def test_arxiv_params_without_window_sort_by_relevance() -> None:
    params = sources.arxiv_search_params("protein", max_results=100)
    assert params["sortBy"] == "relevance"
    assert params["max_results"] == 50  # clamped to the API ceiling


def test_parse_arxiv_fields() -> None:
    records = sources.parse_arxiv(ARXIV_FEED, abstract_chars=60)
    assert len(records) == 2
    first = records[0]
    assert first["id"] == "2612.05134"  # version suffix removed
    assert first["url"] == "https://arxiv.org/abs/2612.05134"
    assert first["doi"] == "10.1101/2026.12.01.123456"
    assert first["date"] == "2026-12-04"
    assert first["author_count"] == 4
    assert len(first["authors"]) == 3
    assert first["category"] == "q-bio.BM"
    assert first["venue"] == "bioRxiv 2026"
    assert first["abstract"].endswith("…")
    assert len(first["abstract"]) == 60


def test_parse_arxiv_second_entry_has_no_doi_or_journal() -> None:
    second = sources.parse_arxiv(ARXIV_FEED)[1]
    assert second["id"] == "2611.99887"
    assert "doi" not in second
    assert second["venue"] == "arXiv preprint"
    assert second["date"] == "2026-11-29"


def test_parse_arxiv_rejects_html() -> None:
    with pytest.raises(sources.SourceError):
        sources.parse_arxiv("<html>rate limited</html>")


def test_europepmc_query_restricts_to_biorxiv_preprints() -> None:
    query = sources.europepmc_query("antibody", days=2, today=dt.date(2026, 12, 5))
    assert 'PUBLISHER:"bioRxiv"' in query
    assert "SRC:PPR" in query
    assert "FIRST_PDATE:[2026-12-03 TO 2026-12-05]" in query


def test_parse_europepmc_fields() -> None:
    records = sources.parse_europepmc(EPMC_JSON)
    assert len(records) == 2
    first = records[0]
    assert first["source"] == "biorxiv"
    assert first["id"] == "PPR1384125"
    assert first["url"] == "https://doi.org/10.1101/2026.12.01.123456"
    assert first["date"] == "2026-12-02"
    assert first["author_count"] == 4
    assert first["cited_by"] == 3
    assert first["preprint"] is True


def test_parse_europepmc_falls_back_to_europepmc_url_without_doi() -> None:
    second = sources.parse_europepmc(EPMC_JSON)[1]
    assert second["url"] == "https://europepmc.org/article/PPR/PPR1399000"
    assert "doi" not in second


def test_parse_europepmc_rejects_non_json() -> None:
    with pytest.raises(sources.SourceError):
        sources.parse_europepmc("<html>")


def test_pubmed_term_builds_date_filter() -> None:
    term = sources.pubmed_term("antibody", days=5, today=dt.date(2026, 12, 5))
    assert term == '(antibody) AND (2026/11/30[dp] : 2026/12/05[dp])'


def test_pubmed_term_without_window_is_unchanged() -> None:
    assert sources.pubmed_term("  bispecific antibody ") == "bispecific antibody"


def test_parse_pubmed_search_ids() -> None:
    assert sources.parse_pubmed_search(ESEARCH_JSON) == ["39000001", "39000002"]


def test_parse_pubmed_summary_fields() -> None:
    records = sources.parse_pubmed_summary(ESUMMARY_JSON)
    assert len(records) == 2
    first = records[0]
    assert first["source"] == "pubmed"
    assert first["id"] == "39000001"
    assert first["doi"] == "10.1080/19420862.2024.2361234"
    assert first["date"] == "2024-06-23"
    assert first["author_count"] == 4  # the editor is not an author
    assert first["venue"] == "mAbs"
    assert first["volume"] == "16"
    assert "abstract" not in first  # search results stay small


def test_parse_pubmed_article_joins_structured_abstract() -> None:
    record = sources.parse_pubmed_article(EFETCH_XML)
    assert record["id"] == "39000001"
    assert record["doi"] == "10.1080/19420862.2024.2361234"
    assert record["date"] == "2024-06-23"
    assert "Antibody format affects Fc function." in record["abstract"]
    assert "Formats differed by up to ten-fold." in record["abstract"]
    assert record["authors"] == ["Montenegro MF", "Teruel JA"]


def test_parse_pubmed_article_rejects_empty_set() -> None:
    with pytest.raises(sources.SourceError):
        sources.parse_pubmed_article("<PubmedArticleSet></PubmedArticleSet>")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-12-04T20:00:00Z", "2026-12-04"),
        ("2026-12-02", "2026-12-02"),
        ("2024 Jun 23", "2024-06-23"),
        ("2024", "2024-01-01"),
        ("", None),
    ],
)
def test_iso_date(raw: str, expected: str | None) -> None:
    assert sources.iso_date(raw) == expected


def test_fetch_arxiv_uses_expected_params(http) -> None:
    records = sources.fetch_arxiv("protein language model", max_results=2, days=1,
                                  today=dt.date(2026, 12, 5))
    assert len(records) == 2
    url, params = http.calls[0]
    assert url == sources.ARXIV_API
    assert params["max_results"] == 2
    assert params["search_query"].startswith('all:"protein"')


def test_fetch_biorxiv_requests_core_records(http) -> None:
    records = sources.fetch_biorxiv("antibody", max_results=2)
    assert len(records) == 2
    _, params = http.calls[0]
    assert params["resultType"] == "core"
    assert params["pageSize"] == 2
    assert "SRC:PPR" in params["query"]


def test_fetch_pubmed_makes_two_calls(http) -> None:
    records = sources.fetch_pubmed("antibody", max_results=2)
    assert len(records) == 2
    urls = [url for url, _ in http.calls]
    assert urls == [sources.NCBI_ESEARCH, sources.NCBI_ESUMMARY]


def test_fetch_pubmed_skips_summary_without_ids(monkeypatch) -> None:
    from tests.conftest import FakeHTTP

    fake = FakeHTTP(routes={sources.NCBI_ESEARCH: '{"esearchresult": {"idlist": []}}'})
    monkeypatch.setattr(sources, "_http_get", fake)
    assert sources.fetch_pubmed("nothing") == []
    assert len(fake.calls) == 1


def test_http_layer_reports_status(monkeypatch) -> None:
    class Response:
        status_code = 429
        text = "slow down"

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, params):
            return Response()

    monkeypatch.setattr(sources.httpx, "Client", lambda **kwargs: Client())
    with pytest.raises(sources.SourceError, match="429"):
        sources._http_get("https://example.org", {})


def test_source_labels_cover_all_sources() -> None:
    assert set(sources.SOURCE_LABELS) == set(sources.SOURCES)
    assert all(re.fullmatch(r"[A-Za-z ]+", label) for label in sources.SOURCE_LABELS.values())

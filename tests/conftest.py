"""Canned API responses and a fake HTTP layer so the parsers can be tested offline."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest

ARXIV_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <title>arXiv Query: search_query=all:"protein language model"</title>
  <opensearch:totalResults xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">374</opensearch:totalResults>
  <entry>
    <id>http://arxiv.org/abs/2612.05134v1</id>
    <updated>2026-12-04T20:00:00Z</updated>
    <published>2026-12-04T20:00:00Z</published>
    <title>GROVE: a protein language model for antibody developability</title>
    <summary>We present GROVE, a protein language model trained on paired heavy and light
      chain sequences. It predicts developability liabilities from sequence alone.</summary>
    <author><name>Jiyoon Park</name></author>
    <author><name>Minseo Kim</name></author>
    <author><name>Alex Chen</name></author>
    <author><name>Sara Ahmed</name></author>
    <arxiv:primary_category term="q-bio.BM" scheme="http://arxiv.org/schemas/atom"/>
    <arxiv:doi>10.1101/2026.12.01.123456</arxiv:doi>
    <arxiv:journal_ref>bioRxiv 2026</arxiv:journal_ref>
    <arxiv:comment>12 pages, 4 figures</arxiv:comment>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2611.99887v2</id>
    <updated>2026-11-30T09:00:00Z</updated>
    <published>2026-11-29T09:00:00Z</published>
    <title>Scaling laws for antibody affinity prediction</title>
    <summary>A study of how model size and data volume trade off for affinity regression.</summary>
    <author><name>Daniel Wu</name></author>
    <author><name>Hana Lee</name></author>
  </entry>
</feed>
"""

EPMC_JSON = json.dumps(
    {
        "version": "6.9",
        "hitCount": 2,
        "resultList": {
            "result": [
                {
                    "id": "PPR1384125",
                    "source": "PPR",
                    "doi": "10.1101/2026.12.01.123456",
                    "title": "GROVE: a protein language model for antibody developability",
                    "authorString": "Park J., Kim M., Chen A.",
                    "authorList": {
                        "author": [
                            {"fullName": "Park J."},
                            {"fullName": "Kim M."},
                            {"fullName": "Chen A."},
                            {"fullName": "Ahmed S."},
                        ]
                    },
                    "firstPublicationDate": "2026-12-02",
                    "abstractText": (
                        "Preprint version of the GROVE model, with the full preprocessing "
                        "pipeline, the paired-chain training set and an external validation "
                        "panel that the arXiv record only summarises."
                    ),
                    "journalTitle": "bioRxiv",
                    "citedByCount": 3,
                },
                {
                    "id": "PPR1399000",
                    "source": "PPR",
                    "doi": None,
                    "title": "Scaling laws for antibody affinity prediction",
                    "authorString": "Wu D., Lee H.",
                    "firstPublicationDate": "2026-11-28",
                    "abstractText": "Preprint of the scaling-law study.",
                    "journalTitle": "bioRxiv",
                },
            ]
        },
    },
    ensure_ascii=False,
)

ESEARCH_JSON = """{"header": {"type": "esearch"}, "esearchresult": {
  "count": "2", "retmax": "2", "idlist": ["39000001", "39000002"]}}"""

ESUMMARY_JSON = """{"header": {"type": "esummary"}, "result": {
  "uids": ["39000001", "39000002"],
  "39000001": {
    "uid": "39000001",
    "pubdate": "2024 Jun 23",
    "source": "mAbs",
    "authors": [
      {"name": "Montenegro MF", "authtype": "Author"},
      {"name": "Teruel JA", "authtype": "Author"},
      {"name": "García-Molina P", "authtype": "Author"},
      {"name": "Tudela J", "authtype": "Author"},
      {"name": "Montenegro MF", "authtype": "Editor"}
    ],
    "title": "Impact of antibody formats on Fc effector function.",
    "articleids": [
      {"idtype": "pubmed", "value": "39000001"},
      {"idtype": "doi", "value": "10.1080/19420862.2024.2361234"}
    ],
    "volume": "16",
    "pages": "2361234"
  },
  "39000002": {
    "uid": "39000002",
    "pubdate": "2024",
    "source": "Front Immunol",
    "authors": [{"name": "Olsen LR", "authtype": "Author"}],
    "title": "Bispecific antibodies in oncology: a review.",
    "articleids": [{"idtype": "pubmed", "value": "39000002"}]
  }
}}"""

EFETCH_XML = """<?xml version="1.0"?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID Version="1">39000001</PMID>
      <Article>
        <Journal>
          <JournalIssue>
            <PubDate><Year>2024</Year><Month>Jun</Month><Day>23</Day></PubDate>
          </JournalIssue>
          <Title>mAbs</Title>
        </Journal>
        <ArticleTitle>Impact of antibody formats on Fc effector function.</ArticleTitle>
        <Abstract>
          <AbstractText Label="BACKGROUND">Antibody format affects Fc function.</AbstractText>
          <AbstractText Label="RESULTS">Formats differed by up to ten-fold.</AbstractText>
        </Abstract>
        <AuthorList>
          <Author><LastName>Montenegro</LastName><Initials>MF</Initials></Author>
          <Author><LastName>Teruel</LastName><Initials>JA</Initials></Author>
        </AuthorList>
      </Article>
    </MedlineCitation>
    <PubmedData>
      <ArticleIdList>
        <ArticleId IdType="pubmed">39000001</ArticleId>
        <ArticleId IdType="doi">10.1080/19420862.2024.2361234</ArticleId>
      </ArticleIdList>
    </PubmedData>
  </PubmedArticle>
</PubmedArticleSet>"""


@dataclass
class FakeHTTP:
    """Serves canned bodies by URL and records the parameters used."""

    routes: dict[str, Any] = field(default_factory=dict)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def __call__(self, url: str, params: dict[str, Any]) -> str:
        self.calls.append((url, dict(params)))
        if url not in self.routes:
            raise AssertionError(f"unexpected HTTP call: {url} {params}")
        body = self.routes[url]
        return body if isinstance(body, str) else str(body)


@pytest.fixture
def http(monkeypatch: pytest.MonkeyPatch) -> FakeHTTP:
    from paper_radar_mcp import sources

    fake = FakeHTTP(
        routes={
            sources.ARXIV_API: ARXIV_FEED,
            sources.EUROPEPMC_API: EPMC_JSON,
            sources.NCBI_ESEARCH: ESEARCH_JSON,
            sources.NCBI_ESUMMARY: ESUMMARY_JSON,
            sources.NCBI_EFETCH: EFETCH_XML,
        }
    )
    monkeypatch.setattr(sources, "_http_get", fake)
    return fake

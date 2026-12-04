"""Clients for the three free literature sources behind paper-radar-mcp.

* **arXiv** — Atom feed at ``export.arxiv.org`` (preprints in physics, CS, q-bio, …).
* **bioRxiv via Europe PMC** — the Europe PMC REST API restricted to preprint records
  (``SRC:PPR``) published by bioRxiv, which is the only reliable way to search bioRxiv by
  keyword and date.
* **PubMed** — NCBI E-utilities (``esearch`` / ``esummary`` / ``efetch``).

No API keys are needed. Every parser is a pure function over the response body so the test
suite can run without network access; only the ``fetch_*`` functions touch the network.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, timedelta
from typing import Any
from xml.etree import ElementTree

import httpx

ARXIV_API = "https://export.arxiv.org/api/query"
EUROPEPMC_API = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
NCBI_ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
NCBI_ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
NCBI_EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"

USER_AGENT = "paper-radar-mcp/0.1 (+https://github.com/partrita/paper-radar-mcp)"
SOURCES = ("arxiv", "biorxiv", "pubmed")
SOURCE_LABELS = {"arxiv": "arXiv", "biorxiv": "bioRxiv", "pubmed": "PubMed"}

ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
_BOOLEAN = re.compile(r"\b(AND|OR|ANDNOT)\b|\b(ti|abs|all|au|cat|co|jr|rn|id|submittedDate):")
_YEAR = re.compile(r"(19|20)\d{2}")
_MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}


class SourceError(RuntimeError):
    """A source was unreachable or returned a payload that could not be parsed."""


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def _timeout() -> float:
    try:
        return float(os.getenv("PAPER_RADAR_TIMEOUT", "25"))
    except ValueError:
        return 25.0


def _http_get(url: str, params: dict[str, Any]) -> str:
    headers = {"User-Agent": USER_AGENT}
    contact = os.getenv("NCBI_EMAIL", "").strip()
    if contact and "ncbi" in url:
        params = {**params, "email": contact}
    try:
        with httpx.Client(timeout=_timeout(), headers=headers, follow_redirects=True) as client:
            response = client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise SourceError(f"{url}: {type(exc).__name__}") from None
    if response.status_code != 200:
        raise SourceError(f"{url}: HTTP {response.status_code}")
    return response.text


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def iso_date(value: str | None) -> str | None:
    """Normalise the date formats the three sources use to ``YYYY-MM-DD``."""
    text = _clean(value)
    if not text:
        return None
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    match = re.match(r"(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})", text)
    if match:
        return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    match = re.match(r"(\d{4})\s+([A-Za-z]{3})(?:\s+(\d{1,2}))?", text)
    if match and match.group(2).lower() in _MONTHS:
        day = int(match.group(3) or 1)
        return f"{match.group(1)}-{_MONTHS[match.group(2).lower()]:02d}-{day:02d}"
    match = re.match(r"(\d{4})[/.-](\d{1,2})\b", text)
    if match:
        return f"{match.group(1)}-{int(match.group(2)):02d}-01"
    match = _YEAR.search(text)
    return f"{match.group(0)}-01-01" if match else None


def year_of(value: str | None) -> int | None:
    iso = iso_date(value)
    return int(iso[:4]) if iso else None


def _authors(names: list[str], limit: int = 3) -> list[str]:
    return [name for name in names[:limit] if name]


def paper(
    *,
    source: str,
    identifier: str,
    title: str,
    authors: list[str],
    published: str | None,
    url: str,
    doi: str | None = None,
    venue: str | None = None,
    abstract: str | None = None,
    extra: dict[str, Any] | None = None,
    abstract_chars: int = 600,
) -> dict[str, Any]:
    """Build one compact record; empty fields are dropped."""
    body: dict[str, Any] = {
        "source": source,
        "id": identifier,
        "title": _clean(title) or "(untitled)",
        "authors": _authors(authors),
        "author_count": len(authors),
        "date": iso_date(published),
        "url": url,
    }
    if doi:
        body["doi"] = doi.lower()
    if venue:
        body["venue"] = _clean(venue)
    text = _clean(abstract)
    if text:
        if abstract_chars > 0 and len(text) > abstract_chars:
            text = text[: abstract_chars - 1] + "…"
        body["abstract"] = text
    if extra:
        body.update({key: value for key, value in extra.items() if value not in (None, "", [])})
    return body


def window(days: int, today: date | None = None) -> tuple[date, date]:
    end = today or date.today()
    return end - timedelta(days=max(days, 1)), end


# ---------------------------------------------------------------------------
# arXiv
# ---------------------------------------------------------------------------


def arxiv_query(query: str) -> str:
    """Turn free text into an arXiv ``search_query``.

    Text that already uses arXiv syntax (``ti:``, ``abs:``, ``AND`` …) passes through.
    Plain text becomes an AND of quoted terms, which avoids arXiv's surprising
    space-handling inside a single field.
    """
    text = _clean(query)
    if not text:
        raise ValueError("query must not be empty")
    if _BOOLEAN.search(text):
        return text
    terms = [term.replace('"', "") for term in re.split(r"\s+", text) if term]
    return " AND ".join(f'all:"{term}"' for term in terms)


def arxiv_search_params(
    query: str,
    *,
    max_results: int = 10,
    days: int | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "search_query": arxiv_query(query),
        "start": 0,
        "max_results": min(max(max_results, 1), 50),
    }
    if days:
        start, end = window(days, today)
        params["search_query"] += (
            f" AND submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359]"
        )
        params["sortBy"] = "submittedDate"
        params["sortOrder"] = "descending"
    else:
        params["sortBy"] = "relevance"
    return params


def _arxiv_id(raw: str) -> str:
    value = raw.rsplit("/abs/", 1)[-1].strip()
    return re.sub(r"v\d+$", "", value)


def parse_arxiv(body: str, *, abstract_chars: int = 600) -> list[dict[str, Any]]:
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        raise SourceError("arXiv returned a body that is not Atom XML") from None
    if not root.tag.endswith("feed"):
        raise SourceError("arXiv returned something other than an Atom feed")
    papers: list[dict[str, Any]] = []
    for entry in root.findall("a:entry", ATOM):
        identifier = _arxiv_id(entry.findtext("a:id", default="", namespaces=ATOM))
        title = entry.findtext("a:title", default="", namespaces=ATOM)
        published = entry.findtext("a:published", default="", namespaces=ATOM)
        summary = entry.findtext("a:summary", default="", namespaces=ATOM)
        authors = [
            _clean(author.findtext("a:name", default="", namespaces=ATOM))
            for author in entry.findall("a:author", ATOM)
        ]
        category = entry.findtext("arxiv:primary_category", default="", namespaces=ATOM)
        if not category:
            node = entry.find("arxiv:primary_category", ATOM)
            category = node.get("term", "") if node is not None else ""
        doi = _clean(entry.findtext("arxiv:doi", default="", namespaces=ATOM)) or None
        journal = _clean(entry.findtext("arxiv:journal_ref", default="", namespaces=ATOM))
        comment = _clean(entry.findtext("arxiv:comment", default="", namespaces=ATOM))
        if not identifier or not title:
            continue
        papers.append(
            paper(
                source="arxiv",
                identifier=identifier,
                title=title,
                authors=authors,
                published=published,
                url=f"https://arxiv.org/abs/{identifier}",
                doi=doi,
                venue=journal or "arXiv preprint",
                abstract=summary,
                extra={"category": category or None, "comment": comment[:120] or None},
                abstract_chars=abstract_chars,
            )
        )
    return papers


def fetch_arxiv(
    query: str,
    *,
    max_results: int = 10,
    days: int | None = None,
    today: date | None = None,
    abstract_chars: int = 600,
) -> list[dict[str, Any]]:
    params = arxiv_search_params(query, max_results=max_results, days=days, today=today)
    return parse_arxiv(_http_get(ARXIV_API, params), abstract_chars=abstract_chars)


def fetch_arxiv_by_id(identifier: str) -> dict[str, Any]:
    raw = re.sub(r"^arxiv:", "", identifier.strip(), flags=re.I)
    body = _http_get(ARXIV_API, {"id_list": raw, "max_results": 1})
    papers = parse_arxiv(body, abstract_chars=4000)
    if not papers:
        raise SourceError(f"arXiv has no entry for {identifier}")
    return papers[0]


# ---------------------------------------------------------------------------
# bioRxiv through Europe PMC
# ---------------------------------------------------------------------------


def europepmc_query(
    query: str,
    *,
    days: int | None = None,
    publishers: tuple[str, ...] = ("bioRxiv",),
    today: date | None = None,
) -> str:
    text = _clean(query)
    if not text:
        raise ValueError("query must not be empty")
    parts = [f"({text})", "SRC:PPR"]
    if publishers:
        joined = " OR ".join(f'PUBLISHER:"{name}"' for name in publishers)
        parts.append(f"({joined})")
    if days:
        start, end = window(days, today)
        parts.append(f"FIRST_PDATE:[{start.isoformat()} TO {end.isoformat()}]")
    return " AND ".join(parts)


def _europepmc_url(record: dict[str, Any]) -> str:
    doi = _clean(record.get("doi"))
    if doi:
        return f"https://doi.org/{doi}"
    return f"https://europepmc.org/article/PPR/{record.get('id', '')}"


def parse_europepmc(
    body: str, *, abstract_chars: int = 600, source: str = "biorxiv"
) -> list[dict[str, Any]]:
    try:
        payload = json.loads(body)
    except ValueError:
        raise SourceError("Europe PMC returned a body that is not JSON") from None
    if not isinstance(payload, dict):
        raise SourceError("Europe PMC returned an unexpected payload")
    if "resultList" not in payload:
        raise SourceError(
            f"Europe PMC response has no results ({payload.get('message') or 'unknown error'})"
        )
    papers: list[dict[str, Any]] = []
    for record in payload["resultList"].get("result", []) or []:
        identifier = _clean(record.get("id"))
        title = _clean(record.get("title"))
        if not identifier or not title:
            continue
        names = [
            _clean(author.get("fullName") or author.get("authorId"))
            for author in (record.get("authorList") or {}).get("author", []) or []
        ]
        if not names:
            names = [_clean(name) for name in _clean(record.get("authorString")).split(",")]
        papers.append(
            paper(
                source=source,
                identifier=identifier,
                title=title,
                authors=[name for name in names if name],
                published=record.get("firstPublicationDate") or record.get("pubYear"),
                url=_europepmc_url(record),
                doi=_clean(record.get("doi")) or None,
                venue=_clean(record.get("journalTitle")) or "bioRxiv",
                abstract=record.get("abstractText"),
                extra={
                    "cited_by": record.get("citedByCount"),
                    "preprint": record.get("source") == "PPR",
                },
                abstract_chars=abstract_chars,
            )
        )
    return papers


def fetch_biorxiv(
    query: str,
    *,
    max_results: int = 10,
    days: int | None = None,
    today: date | None = None,
    abstract_chars: int = 600,
) -> list[dict[str, Any]]:
    params = {
        "query": europepmc_query(query, days=days, today=today),
        "format": "json",
        "pageSize": min(max(max_results, 1), 50),
        "resultType": "core",
        "sort": "P_PDATE_D desc",
    }
    body = _http_get(EUROPEPMC_API, params)
    return parse_europepmc(body, abstract_chars=abstract_chars)


def fetch_europepmc_by_id(identifier: str) -> dict[str, Any]:
    value = identifier.strip()
    query = f"DOI:\"{value}\"" if value.lower().startswith("10.") else f"EXT_ID:{value}"
    params = {"query": query, "format": "json", "pageSize": 1, "resultType": "core"}
    papers = parse_europepmc(_http_get(EUROPEPMC_API, params), abstract_chars=4000)
    if not papers:
        raise SourceError(f"Europe PMC has no record for {identifier}")
    return papers[0]


# ---------------------------------------------------------------------------
# PubMed
# ---------------------------------------------------------------------------


def pubmed_term(query: str, *, days: int | None = None, today: date | None = None) -> str:
    text = _clean(query)
    if not text:
        raise ValueError("query must not be empty")
    if not days:
        return text
    start, end = window(days, today)
    return f"({text}) AND ({start:%Y/%m/%d}[dp] : {end:%Y/%m/%d}[dp])"


def parse_pubmed_search(esearch_body: str) -> list[str]:
    try:
        payload = json.loads(esearch_body)
    except ValueError:
        raise SourceError("PubMed esearch returned a body that is not JSON") from None
    result = payload.get("esearchresult") if isinstance(payload, dict) else None
    if result is None:
        raise SourceError("PubMed esearch response has no esearchresult")
    return [str(uid) for uid in result.get("idlist", []) or []]


def parse_pubmed_summary(body: str) -> list[dict[str, Any]]:
    try:
        payload = json.loads(body)
    except ValueError:
        raise SourceError("PubMed esummary returned a body that is not JSON") from None
    result = payload.get("result") if isinstance(payload, dict) else None
    if result is None:
        raise SourceError("PubMed esummary response has no result")
    papers: list[dict[str, Any]] = []
    for uid in result.get("uids", []) or []:
        record = result.get(uid)
        if not isinstance(record, dict):
            continue
        authors = [
            _clean(author.get("name"))
            for author in record.get("authors", []) or []
            if author.get("authtype") == "Author"
        ]
        doi = None
        for article_id in record.get("articleids", []) or []:
            if article_id.get("idtype") == "doi":
                doi = doi or _clean(article_id.get("value"))
        journal = _clean(record.get("source")) or _clean(record.get("fulljournalname"))
        papers.append(
            paper(
                source="pubmed",
                identifier=str(uid),
                title=record.get("title", ""),
                authors=authors,
                published=record.get("pubdate") or record.get("epubdate"),
                url=f"https://pubmed.ncbi.nlm.nih.gov/{uid}/",
                doi=doi,
                venue=journal or "PubMed",
                abstract=None,
                extra={
                    "volume": _clean(record.get("volume")) or None,
                    "pages": _clean(record.get("pages")) or None,
                },
            )
        )
    return papers


def fetch_pubmed(
    query: str,
    *,
    max_results: int = 10,
    days: int | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    term = pubmed_term(query, days=days, today=today)
    search = _http_get(
        NCBI_ESEARCH,
        {
            "db": "pubmed",
            "term": term,
            "retmax": min(max(max_results, 1), 50),
            "sort": "date",
            "retmode": "json",
        },
    )
    uids = parse_pubmed_search(search)
    if not uids:
        return []
    summary = _http_get(
        NCBI_ESUMMARY, {"db": "pubmed", "id": ",".join(uids), "retmode": "json"}
    )
    return parse_pubmed_summary(summary)


def parse_pubmed_article(body: str) -> dict[str, Any]:
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        raise SourceError("PubMed efetch returned a body that is not XML") from None
    article = root.find(".//PubmedArticle")
    if article is None:
        raise SourceError("PubMed efetch response has no PubmedArticle")
    pmid = article.findtext(".//PMID", default="")
    title = _clean("".join(article.find(".//ArticleTitle").itertext())) if (
        article.find(".//ArticleTitle") is not None
    ) else ""
    abstract = _clean(
        " ".join(
            "".join(node.itertext())
            for node in article.findall(".//Abstract/AbstractText")
        )
    )
    journal = _clean(article.findtext(".//Journal/Title", default=""))
    year = (
        article.findtext(".//JournalIssue/PubDate/Year")
        or article.findtext(".//JournalIssue/PubDate/MedlineDate")
        or ""
    )
    month = article.findtext(".//JournalIssue/PubDate/Month") or ""
    day = article.findtext(".//JournalIssue/PubDate/Day") or ""
    published = " ".join(part for part in (year, month, day) if part)
    doi = None
    for node in article.findall(".//ArticleId"):
        if node.get("IdType") == "doi":
            doi = _clean(node.text)
            break
    authors: list[str] = []
    for author in article.findall(".//AuthorList/Author"):
        last = _clean(author.findtext("LastName", default=""))
        initials = _clean(author.findtext("Initials", default=""))
        collective = _clean(author.findtext("CollectiveName", default=""))
        name = f"{last} {initials}".strip() or collective
        if name:
            authors.append(name)
    if not pmid or not title:
        raise SourceError("PubMed efetch response is missing the PMID or title")
    return paper(
        source="pubmed",
        identifier=pmid,
        title=title,
        authors=authors,
        published=published,
        url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        doi=doi,
        venue=journal or "PubMed",
        abstract=abstract,
        abstract_chars=4000,
    )


def fetch_pubmed_by_id(identifier: str) -> dict[str, Any]:
    body = _http_get(
        NCBI_EFETCH,
        {"db": "pubmed", "id": identifier.strip(), "rettype": "abstract", "retmode": "xml"},
    )
    return parse_pubmed_article(body)


FETCHERS = {
    "arxiv": fetch_arxiv,
    "biorxiv": fetch_biorxiv,
    "pubmed": fetch_pubmed,
}

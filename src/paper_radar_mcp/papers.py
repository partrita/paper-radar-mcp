"""Merging, de-duplication, digests and Markdown rendering on top of ``sources``.

The three sources overlap heavily: the same bioRxiv preprint is often on arXiv and later in
PubMed, so a search merges hits by DOI (or normalised title when there is no DOI), keeps one
record and lists the other places it was found in ``also_in``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from typing import Any

from . import sources
from .sources import SOURCE_LABELS, SOURCES, SourceError

_ARXIV_ID = re.compile(r"^(arxiv:)?\d{4}\.\d{4,5}(v\d+)?$", re.I)
_DOI = re.compile(r"^10\.\d{4,9}/\S+$")
_PREPRINT_ID = re.compile(r"^(PPR|PMC)\d+$", re.I)


def normalize_title(title: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]+", " ", title.casefold()).strip()


def dedupe_key(record: dict[str, Any]) -> str:
    doi = (record.get("doi") or "").lower().removeprefix("https://doi.org/")
    if doi:
        return f"doi:{doi.rstrip('.')}"
    return f"title:{normalize_title(record.get('title', ''))}"


def _merge(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for record in records:
        key = dedupe_key(record)
        current = merged.get(key)
        if current is None:
            merged[key] = dict(record)
            order.append(key)
            continue
        other = record["source"]
        if other != current["source"]:
            also = current.setdefault("also_in", [])
            if other not in also:
                also.append(other)
        if len(record.get("abstract", "")) > len(current.get("abstract", "")):
            current["abstract"] = record["abstract"]
        if not current.get("doi") and record.get("doi"):
            current["doi"] = record["doi"]
        if (record.get("date") or "") > (current.get("date") or ""):
            current["date"] = record["date"]
        current["author_count"] = max(current.get("author_count", 0), record.get("author_count", 0))
    return [merged[key] for key in order]


def _check_sources(chosen: Iterable[str] | None) -> list[str]:
    if not chosen:
        return list(SOURCES)
    wanted: list[str] = []
    for name in chosen:
        key = name.strip().lower()
        if key not in SOURCES:
            raise ValueError(f"Unknown source {name!r}; use {', '.join(SOURCES)}.")
        if key not in wanted:
            wanted.append(key)
    return wanted


def search_papers(
    query: str,
    *,
    chosen_sources: Iterable[str] | None = None,
    days: int | None = None,
    max_results: int = 5,
    abstract_chars: int = 600,
    today: date | None = None,
) -> dict[str, Any]:
    """Search every requested source, merge duplicates and return the newest hits."""
    text = query.strip()
    if not text:
        raise ValueError("query must not be empty")
    limit = min(max(max_results, 1), 25)
    wanted = _check_sources(chosen_sources)

    collected: list[dict[str, Any]] = []
    warnings: list[dict[str, str]] = []
    for name in wanted:
        try:
            if name == "arxiv":
                hits = sources.fetch_arxiv(
                    text, max_results=limit, days=days, today=today,
                    abstract_chars=abstract_chars,
                )
            elif name == "biorxiv":
                hits = sources.fetch_biorxiv(
                    text, max_results=limit, days=days, today=today,
                    abstract_chars=abstract_chars,
                )
            else:
                hits = sources.fetch_pubmed(text, max_results=limit, days=days, today=today)
        except (SourceError, ValueError) as exc:
            warnings.append({"source": name, "error": str(exc)})
            continue
        collected.extend(hits)

    unique = _merge(collected)
    unique.sort(
        key=lambda item: (item.get("date") or "", item.get("source") == "arxiv"),
        reverse=True,
    )
    body: dict[str, Any] = {
        "query": text,
        "sources": wanted,
        "days": days,
        "found": len(unique),
        "count": len(unique[:limit]),
        "results": unique[:limit],
    }
    if warnings:
        body["warnings"] = warnings
    return body


def daily_digest(
    keywords: Iterable[str],
    *,
    days: int = 3,
    per_keyword: int = 4,
    chosen_sources: Iterable[str] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Run one dated search per keyword and group the results for a morning briefing."""
    cleaned = [keyword.strip() for keyword in keywords if keyword and keyword.strip()]
    if not cleaned:
        raise ValueError("Give at least one keyword")
    if len(cleaned) > 8:
        raise ValueError("At most 8 keywords per digest")
    wanted = _check_sources(chosen_sources)
    per = min(max(per_keyword, 1), 10)

    sections: list[dict[str, Any]] = []
    warnings: list[dict[str, str]] = []
    seen: set[str] = set()
    for keyword in cleaned:
        result = search_papers(
            keyword,
            chosen_sources=wanted,
            days=days,
            max_results=per,
            abstract_chars=400,
            today=today,
        )
        papers = []
        for record in result["results"]:
            key = dedupe_key(record)
            if key in seen:
                continue  # shown once, under the first keyword that found it
            seen.add(key)
            papers.append(record)
        sections.append(
            {"keyword": keyword, "count": len(papers), "papers": papers}
        )
        for warning in result.get("warnings", []):
            if warning not in warnings:
                warnings.append(warning)

    body: dict[str, Any] = {
        "generated": (today or date.today()).isoformat(),
        "days": days,
        "sources": wanted,
        "keywords": cleaned,
        "total": sum(section["count"] for section in sections),
        "sections": sections,
    }
    if warnings:
        body["warnings"] = warnings
    return body


def classify_identifier(value: str) -> str:
    """Guess which source an identifier belongs to."""
    text = value.strip()
    if _ARXIV_ID.match(text):
        return "arxiv"
    if _DOI.match(text):
        return "doi"
    if _PREPRINT_ID.match(text):
        return "biorxiv"
    if text.isdigit() and len(text) <= 9:
        return "pubmed"
    raise ValueError(
        f"Cannot tell what {value!r} is: pass an arXiv id (2612.05134), a DOI "
        "(10.1101/...), a bioRxiv/Europe PMC id (PPR…) or a PMID."
    )


def get_paper_details(identifier: str, source: str = "auto") -> dict[str, Any]:
    """Full metadata and abstract for one paper, looked up in the right source."""
    kind = classify_identifier(identifier) if source == "auto" else source.strip().lower()
    if kind == "doi":
        record = sources.fetch_europepmc_by_id(identifier)
    elif kind == "arxiv":
        record = sources.fetch_arxiv_by_id(identifier)
    elif kind == "biorxiv":
        record = sources.fetch_europepmc_by_id(identifier)
    elif kind == "pubmed":
        record = sources.fetch_pubmed_by_id(identifier)
    else:
        raise ValueError(
            f"Unknown source {source!r}; use auto, arxiv, biorxiv or pubmed."
        )
    body = {**record, "looked_up_as": kind}
    if not record.get("abstract"):
        body["abstract"] = "No abstract in this record; open the URL for the full text."
    return body


def _author_line(names: list[str], total: int) -> str:
    if not names:
        return "—"
    suffix = f" et al. ({total})" if total > len(names) else ""
    return ", ".join(names) + suffix


def render_markdown(
    query: str,
    *,
    chosen_sources: Iterable[str] | None = None,
    days: int | None = 7,
    max_results: int = 10,
    today: date | None = None,
) -> dict[str, Any]:
    """Search and format the hits as a Markdown brief that can be pasted anywhere."""
    result = search_papers(
        query,
        chosen_sources=chosen_sources,
        days=days,
        max_results=min(max(max_results, 1), 25),
        abstract_chars=500,
        today=today,
    )
    generated = (today or date.today()).isoformat()
    labels = ", ".join(SOURCE_LABELS[name] for name in result["sources"])
    window_text = f"last {days} days" if days else "all time"
    lines = [
        f"# Paper radar — {query.strip()}",
        "",
        f"_{result['count']} of {result['found']} unique hits · {window_text} · "
        f"generated {generated} · sources: {labels}_",
        "",
    ]
    if not result["results"]:
        lines.append("No papers matched this query in the selected sources and window.")
        lines.append("")
    for index, record in enumerate(result["results"], start=1):
        label = SOURCE_LABELS.get(record["source"], record["source"])
        also = record.get("also_in") or []
        if also:
            label += " · also in " + ", ".join(SOURCE_LABELS.get(name, name) for name in also)
        lines.append(f"## {index}. {record['title']}")
        lines.append("")
        lines.append(
            f"- **Source:** {label} · {record.get('date') or 'date unknown'} · "
            f"[{record['id']}]({record['url']})"
        )
        authors = _author_line(record.get("authors", []), record.get("author_count", 0))
        lines.append(f"- **Authors:** {authors}")
        if record.get("venue"):
            lines.append(f"- **Venue:** {record['venue']}")
        if record.get("doi"):
            lines.append(f"- **DOI:** [{record['doi']}](https://doi.org/{record['doi']})")
        if record.get("abstract"):
            lines.append("")
            lines.append(f"> {record['abstract']}")
        lines.append("")
    if result.get("warnings"):
        lines.append("---")
        lines.append("")
        lines.append(
            "**Source warnings:** "
            + "; ".join(f"{item['source']}: {item['error']}" for item in result["warnings"])
        )
        lines.append("")
    markdown = "\n".join(lines).rstrip() + "\n"
    body: dict[str, Any] = {
        "query": query.strip(),
        "count": result["count"],
        "found": result["found"],
        "markdown": markdown,
    }
    if result.get("warnings"):
        body["warnings"] = result["warnings"]
    return body

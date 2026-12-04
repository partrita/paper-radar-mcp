"""FastMCP entry point for paper-radar-mcp.

Four tools: one search across arXiv, bioRxiv (Europe PMC) and PubMed, one daily digest
grouped by keyword, one detail lookup, and one Markdown export. No API keys are needed; a
source that fails is reported in ``warnings`` while the others still answer.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

try:  # MCP Python SDK 2.x
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:  # MCP Python SDK 1.x
    from mcp.server.fastmcp import FastMCP  # type: ignore[no-redef]

from pydantic import Field

from . import papers
from .sources import SourceError

SourceName = Literal["arxiv", "biorxiv", "pubmed"]

INSTRUCTIONS = """\
Use this server for literature questions in the life sciences: what is new on bioRxiv,
what has arXiv posted about protein models, what PubMed has published on a target.

- search_papers searches arXiv, bioRxiv (through Europe PMC) and PubMed, merges duplicates
  and returns the newest hits with title, authors, date, DOI and a shortened abstract.
- daily_digest groups the last few days of hits by keyword for a briefing.
- get_paper_details takes an arXiv id, DOI, bioRxiv/Europe PMC id or PMID and returns the
  full abstract and metadata.
- export_markdown returns the same results as a ready-to-paste Markdown brief.

Abstracts are truncated in list responses to save context; use get_paper_details for the
full text of one paper. Always cite the DOI or URL you got back, and say which source a
claim came from — a preprint is not peer reviewed.
"""

mcp = FastMCP("paper-radar-mcp", instructions=INSTRUCTIONS)


def _failure(exc: Exception) -> dict[str, Any]:
    body: dict[str, Any] = {
        "error": str(exc) or type(exc).__name__,
        "source": "arxiv, biorxiv, pubmed",
    }
    if isinstance(exc, SourceError):
        body["hint"] = "The source may be rate limiting or down; retry or use another source."
    elif isinstance(exc, ValueError):
        body["hint"] = "Check the argument and try again."
    return body


@mcp.tool()
def search_papers(
    query: Annotated[
        str,
        Field(
            description=(
                "Free-text query, e.g. 'antibody language model' or "
                "'\"bispecific antibody\" AND HER2'. arXiv field syntax (ti:, abs:, AND) is "
                "passed through as-is."
            )
        ),
    ],
    sources: Annotated[
        list[SourceName] | None,
        Field(
            description=(
                "Sources to search: arxiv (preprints), biorxiv (bioRxiv preprints via "
                "Europe PMC) and pubmed (indexed literature). Omit for all three."
            )
        ),
    ] = None,
    days: Annotated[
        int | None,
        Field(ge=1, le=3650, description="Only papers from the last N days. Omit for all time."),
    ] = None,
    max_results: Annotated[
        int, Field(ge=1, le=25, description="Papers to return after merging duplicates.")
    ] = 5,
) -> dict[str, Any]:
    """Search arXiv, bioRxiv and PubMed together and return de-duplicated, newest-first hits.

    Duplicates across sources are merged by DOI (or normalised title) and the other
    sources are listed in `also_in`. Each record has source, id, title, up to three authors
    with the total count, date, url, doi, venue and a shortened abstract. PubMed records
    have no abstract here — call get_paper_details when you need it.
    """
    try:
        return papers.search_papers(
            query, chosen_sources=sources, days=days, max_results=max_results
        )
    except Exception as exc:  # noqa: BLE001 - reported to the agent
        return _failure(exc)


@mcp.tool()
def daily_digest(
    keywords: Annotated[
        list[str],
        Field(
            min_length=1,
            max_length=8,
            description="Keywords or short queries, one digest section each (max 8).",
        ),
    ],
    days: Annotated[
        int, Field(ge=1, le=30, description="Window in days, e.g. 1 for since yesterday.")
    ] = 3,
    per_keyword: Annotated[
        int, Field(ge=1, le=10, description="Papers shown per keyword after de-duplication.")
    ] = 4,
    sources: Annotated[
        list[SourceName] | None,
        Field(description="Sources to search; omit for all three."),
    ] = None,
) -> dict[str, Any]:
    """Build a dated digest: one section per keyword, each with the newest matching papers.

    A paper that matches two keywords appears once, under the first keyword. Use this for a
    morning literature briefing or a weekly lab update.
    """
    try:
        return papers.daily_digest(
            keywords, days=days, per_keyword=per_keyword, chosen_sources=sources
        )
    except Exception as exc:  # noqa: BLE001
        return _failure(exc)


@mcp.tool()
def get_paper_details(
    identifier: Annotated[
        str,
        Field(
            description=(
                "arXiv id (2612.05134), DOI (10.1101/2026.11.30.770395), bioRxiv/Europe PMC "
                "id (PPR1384125) or PMID (39000001)."
            )
        ),
    ],
    source: Annotated[
        Literal["auto", "arxiv", "biorxiv", "pubmed"],
        Field(description="Where to look. 'auto' infers it from the identifier's shape."),
    ] = "auto",
) -> dict[str, Any]:
    """Full metadata and untruncated abstract for one paper.

    Use it after search_papers or daily_digest when a result matters and you need the whole
    abstract, the journal, or the DOI to cite.
    """
    try:
        return papers.get_paper_details(identifier, source=source)
    except Exception as exc:  # noqa: BLE001
        return _failure(exc)


@mcp.tool()
def export_markdown(
    query: Annotated[str, Field(description="Same query syntax as search_papers.")],
    days: Annotated[
        int | None,
        Field(ge=1, le=3650, description="Only papers from the last N days. Omit for all time."),
    ] = 7,
    max_results: Annotated[
        int, Field(ge=1, le=25, description="Papers to include in the document.")
    ] = 10,
    sources: Annotated[
        list[SourceName] | None,
        Field(description="Sources to search; omit for all three."),
    ] = None,
) -> dict[str, Any]:
    """Return the search results as a Markdown brief with headings, links and abstracts.

    Useful when the answer should become a note, a Slack post or a file. The markdown is a
    plain string in the `markdown` field; nothing is written to disk.
    """
    try:
        return papers.render_markdown(
            query, chosen_sources=sources, days=days, max_results=max_results
        )
    except Exception as exc:  # noqa: BLE001
        return _failure(exc)


def main() -> None:
    """Run the server over stdio (the transport MCP clients launch)."""
    mcp.run()


if __name__ == "__main__":
    main()

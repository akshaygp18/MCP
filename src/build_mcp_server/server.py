"""MCP server exposing the GNews API.

Built on the MCP Python SDK's high-level server interface. In SDK 2.x that
class is ``MCPServer`` -- the same decorator-based interface previously named
``FastMCP``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated

import httpx
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from . import gnews
from .gnews import (
    Category,
    Country,
    GNewsError,
    Language,
    NewsResult,
    NullableField,
    SearchField,
    SortBy,
)

INSTRUCTIONS = """\
Access live news through the GNews API.

- `search_news` finds articles matching a keyword query. The query supports
  quoted phrases ("apple watch") and the logical operators AND, OR and NOT.
- `get_top_headlines` returns the current headlines for a category, optionally
  narrowed by country, language or keyword.

Both tools return article metadata plus a URL; on free GNews plans the
`content` field is truncated, so open the URL when the full text matters.
"""


@dataclass
class AppContext:
    """Objects shared across tool calls for the lifetime of the server."""

    client: httpx.AsyncClient


@asynccontextmanager
async def lifespan(_server: MCPServer) -> AsyncIterator[AppContext]:
    """Hold a single pooled HTTP client open for the whole session."""
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20.0),
        headers={"User-Agent": "build-mcp-server/0.1.0 (+https://gnews.io)"},
    ) as client:
        yield AppContext(client=client)


server = MCPServer(
    name="gnews",
    title="GNews",
    version="0.1.0",
    instructions=INSTRUCTIONS,
    website_url="https://gnews.io/",
    lifespan=lifespan,
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True)

# The SDK injects the request context into any parameter annotated with Context.
ToolContext = Context[AppContext, None]


def _http(ctx: ToolContext) -> httpx.AsyncClient:
    return ctx.request_context.lifespan_context.client


@server.tool(
    title="Search news articles",
    annotations=READ_ONLY,
)
async def search_news(
    ctx: ToolContext,
    query: Annotated[
        str,
        Field(
            description=(
                "Keywords to search for (max 200 characters). Supports quoted "
                'phrases and the operators AND, OR, NOT -- e.g. '
                '\'"climate summit" AND (paris OR brussels) NOT sport\'.'
            ),
            max_length=gnews.MAX_QUERY_LENGTH,
        ),
    ],
    language: Annotated[
        Language | None,
        Field(description="Restrict results to this 2-letter language code."),
    ] = None,
    country: Annotated[
        Country | None,
        Field(description="Restrict results to publishers in this 2-letter country code."),
    ] = None,
    max_articles: Annotated[
        int,
        Field(description="How many articles to return (1-100, plan dependent).", ge=1, le=100),
    ] = 10,
    search_in: Annotated[
        list[SearchField] | None,
        Field(description="Article fields to match the query against. Defaults to title and description."),
    ] = None,
    sort_by: Annotated[
        SortBy,
        Field(description="'publishedAt' for newest first, 'relevance' for best match first."),
    ] = "publishedAt",
    from_date: Annotated[
        str | None,
        Field(description="Only articles published at or after this ISO 8601 date/datetime, e.g. 2026-07-18 or 2026-07-18T21:32:58Z."),
    ] = None,
    to_date: Annotated[
        str | None,
        Field(description="Only articles published at or before this ISO 8601 date/datetime."),
    ] = None,
    page: Annotated[
        int,
        Field(description="Result page, 1-based. Paging is capped at 1000 articles.", ge=1),
    ] = 1,
    nullable: Annotated[
        list[NullableField] | None,
        Field(description="Fields allowed to come back empty; widens the result set."),
    ] = None,
    truncate_content: Annotated[
        bool,
        Field(description="Truncate the 'content' field. Always on for free plans."),
    ] = False,
) -> NewsResult:
    """Search worldwide news articles by keyword.

    Use this when looking for coverage of a specific topic, company, person or
    event. For "what's in the news right now" with no particular subject, use
    get_top_headlines instead.
    """
    gnews.check_query(query)
    params = {
        "q": query,
        "lang": language,
        "country": country,
        "max": max_articles,
        "in": ",".join(search_in) if search_in else None,
        "sortby": sort_by,
        "from": gnews.normalize_datetime(from_date, "from_date"),
        "to": gnews.normalize_datetime(to_date, "to_date"),
        "page": page,
        "nullable": ",".join(nullable) if nullable else None,
        "truncate": "content" if truncate_content else None,
    }
    return await gnews.request(_http(ctx), "search", params)


@server.tool(
    title="Get top headlines",
    annotations=READ_ONLY,
)
async def get_top_headlines(
    ctx: ToolContext,
    category: Annotated[
        Category,
        Field(description="Headline category to pull from."),
    ] = "general",
    language: Annotated[
        Language | None,
        Field(description="Restrict results to this 2-letter language code."),
    ] = None,
    country: Annotated[
        Country | None,
        Field(description="Restrict results to publishers in this 2-letter country code."),
    ] = None,
    max_articles: Annotated[
        int,
        Field(description="How many articles to return (1-100, plan dependent).", ge=1, le=100),
    ] = 10,
    query: Annotated[
        str | None,
        Field(
            description="Optional keywords to filter the headlines (max 200 characters).",
            max_length=gnews.MAX_QUERY_LENGTH,
        ),
    ] = None,
    from_date: Annotated[
        str | None,
        Field(description="Only articles published at or after this ISO 8601 date/datetime."),
    ] = None,
    to_date: Annotated[
        str | None,
        Field(description="Only articles published at or before this ISO 8601 date/datetime."),
    ] = None,
    page: Annotated[
        int,
        Field(description="Result page, 1-based. Paging is capped at 1000 articles.", ge=1),
    ] = 1,
    nullable: Annotated[
        list[NullableField] | None,
        Field(description="Fields allowed to come back empty; widens the result set."),
    ] = None,
    truncate_content: Annotated[
        bool,
        Field(description="Truncate the 'content' field. Always on for free plans."),
    ] = False,
) -> NewsResult:
    """Get the current top headlines for a category.

    Use this for "what's happening" style questions, or to browse a beat such
    as business or technology. To chase a specific topic, use search_news.
    """
    gnews.check_query(query)
    params = {
        "category": category,
        "lang": language,
        "country": country,
        "max": max_articles,
        "q": query,
        "from": gnews.normalize_datetime(from_date, "from_date"),
        "to": gnews.normalize_datetime(to_date, "to_date"),
        "page": page,
        "nullable": ",".join(nullable) if nullable else None,
        "truncate": "content" if truncate_content else None,
    }
    return await gnews.request(_http(ctx), "top-headlines", params)


__all__ = ["server", "GNewsError"]

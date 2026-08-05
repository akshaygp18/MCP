"""Thin async client for the GNews API (https://gnews.io/).

Covers the two v4 endpoints exposed by this MCP server:

* ``GET /api/v4/search``        -- keyword search across the news index
* ``GET /api/v4/top-headlines`` -- current headlines by category
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timezone
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

BASE_URL = "https://gnews.io/api/v4"
API_KEY_ENV = "GNEWS_API_KEY"

# Value sets taken from the GNews documentation. Modelling them as Literals
# means the enum lands in the generated tool schema, so callers get the valid
# options up front instead of a 400 from the API.
Language = Literal[
    "ar", "bn", "zh", "nl", "en", "fr", "de", "el", "he", "hi", "id", "it",
    "ja", "ml", "mr", "no", "pt", "pa", "ro", "ru", "es", "sv", "ta", "te",
    "tr", "uk",
]
Country = Literal[
    "ar", "au", "bd", "br", "ca", "cn", "co", "eg", "fr", "de", "gr", "hk",
    "in", "id", "ie", "il", "it", "jp", "my", "mx", "nl", "no", "pk", "pe",
    "ph", "pt", "ro", "ru", "sg", "es", "se", "ch", "tw", "tr", "ua", "gb",
    "us",
]
Category = Literal[
    "general", "world", "nation", "business", "technology", "entertainment",
    "sports", "science", "health",
]
SearchField = Literal["title", "description", "content"]
NullableField = Literal["description", "content", "image"]
SortBy = Literal["publishedAt", "relevance"]

MAX_QUERY_LENGTH = 200

# Documented GNews error codes, mapped to something an LLM can act on.
_STATUS_MESSAGES = {
    400: "Bad request: the GNews API rejected one of the query parameters.",
    401: f"Unauthorized: the API key in ${API_KEY_ENV} is missing or invalid.",
    403: (
        "Forbidden: your GNews plan does not allow this request "
        "(e.g. too many articles requested, or a paid-only parameter)."
    ),
    429: "Rate limited: the daily request quota for your GNews plan is exhausted.",
    500: "GNews returned an internal server error.",
    503: "GNews is temporarily unavailable.",
}


class GNewsError(RuntimeError):
    """Raised when GNews rejects a request or returns an unusable response."""


class Source(BaseModel):
    """Publisher an article came from."""

    model_config = ConfigDict(populate_by_name=True)

    id: str | None = None
    name: str | None = None
    url: str | None = None
    country: str | None = None


class Article(BaseModel):
    """A single news article as returned by GNews."""

    model_config = ConfigDict(populate_by_name=True)

    id: str | None = None
    title: str | None = None
    description: str | None = None
    content: str | None = None
    url: str | None = None
    image: str | None = None
    published_at: str | None = Field(default=None, validation_alias="publishedAt")
    lang: str | None = None
    source: Source | None = None


class NewsResult(BaseModel):
    """Normalised payload returned by both GNews endpoints."""

    total_articles: int = Field(
        description="Total articles matching the query across all pages."
    )
    returned: int = Field(description="Number of articles in this response.")
    articles: list[Article]


def api_key() -> str:
    """Return the configured GNews API key, or raise a clear error."""
    key = os.environ.get(API_KEY_ENV, "").strip()
    if not key:
        raise GNewsError(
            f"No GNews API key configured. Set the ${API_KEY_ENV} environment "
            "variable (a free key is available at https://gnews.io/)."
        )
    return key


def normalize_datetime(value: str | None, field: str) -> str | None:
    """Coerce a date/datetime string into the ``YYYY-MM-DDThh:mm:ssZ`` form GNews wants."""
    if value is None:
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        parsed: datetime | date = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = date.fromisoformat(raw)
        except ValueError as exc:
            raise GNewsError(
                f"'{field}' must be an ISO 8601 date or datetime "
                f"(e.g. 2025-07-18 or 2025-07-18T21:32:58Z), got {value!r}."
            ) from exc
    if isinstance(parsed, datetime):
        moment = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    else:
        moment = datetime(parsed.year, parsed.month, parsed.day, tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_query(query: str | None) -> None:
    if query is not None and len(query) > MAX_QUERY_LENGTH:
        raise GNewsError(
            f"Search query is {len(query)} characters; GNews allows at most "
            f"{MAX_QUERY_LENGTH}."
        )


_APIKEY_RE = re.compile(r"(apikey=)[^&\s]+", re.IGNORECASE)


def redact(text: str) -> str:
    """Strip the API key out of anything that may be surfaced or logged.

    The key travels in the query string, so httpx error messages that quote the
    URL would otherwise leak it to the MCP client.
    """
    return _APIKEY_RE.sub(r"\1***", text)


def _error_detail(response: httpx.Response) -> str:
    """Pull GNews' own error strings out of the body when present."""
    try:
        body = response.json()
    except ValueError:
        return response.text.strip()[:300]
    if isinstance(body, dict):
        errors = body.get("errors") or body.get("error")
        if isinstance(errors, list):
            return "; ".join(str(item) for item in errors)
        if errors:
            return str(errors)
    return ""


async def request(
    client: httpx.AsyncClient,
    endpoint: Literal["search", "top-headlines"],
    params: dict[str, Any],
) -> NewsResult:
    """Call a GNews endpoint and parse the response into a :class:`NewsResult`."""
    query = {k: v for k, v in params.items() if v is not None}
    query["apikey"] = api_key()

    try:
        response = await client.get(f"{BASE_URL}/{endpoint}", params=query)
    except httpx.TimeoutException as exc:
        raise GNewsError(redact(f"Request to GNews timed out: {exc}")) from exc
    except httpx.HTTPError as exc:
        raise GNewsError(redact(f"Could not reach GNews: {exc}")) from exc

    if response.is_error:
        message = _STATUS_MESSAGES.get(
            response.status_code, f"GNews returned HTTP {response.status_code}."
        )
        detail = _error_detail(response)
        raise GNewsError(redact(f"{message} {detail}".strip()))

    try:
        payload = response.json()
    except ValueError as exc:
        raise GNewsError("GNews returned a response that was not valid JSON.") from exc

    articles = [Article.model_validate(item) for item in payload.get("articles", [])]
    return NewsResult(
        total_articles=int(payload.get("totalArticles", len(articles))),
        returned=len(articles),
        articles=articles,
    )

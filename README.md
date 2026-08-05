# GNews MCP server

An MCP server that exposes the [GNews API](https://gnews.io/) as tools, built on the
high-level server interface of the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).

> **Naming note:** the high-level interface is `MCPServer` in SDK 2.x — the class
> that was called `FastMCP` in 1.x. Same decorator-based API, new name.

## Tools

| Tool | GNews endpoint | Use for |
| --- | --- | --- |
| `search_news` | `GET /api/v4/search` | Coverage of a specific topic, company, person or event |
| `get_top_headlines` | `GET /api/v4/top-headlines` | "What's happening now", or browsing a beat |

Both return structured output: `total_articles`, `returned`, and an `articles`
list of `{id, title, description, content, url, image, published_at, lang, source}`.

### `search_news`

| Parameter | Default | Notes |
| --- | --- | --- |
| `query` *(required)* | — | Max 200 chars. Supports quoted phrases and `AND` / `OR` / `NOT` |
| `language` | any | 2-letter code, enumerated in the schema |
| `country` | any | 2-letter code, enumerated in the schema |
| `max_articles` | 10 | 1–100, capped by your plan |
| `search_in` | title + description | Any of `title`, `description`, `content` |
| `sort_by` | `publishedAt` | Or `relevance` |
| `from_date` / `to_date` | — | Any ISO 8601 date or datetime; normalised for the API |
| `page` | 1 | Paging is capped at 1000 articles |
| `nullable` | — | Any of `description`, `content`, `image` |
| `truncate_content` | `false` | Always on for free plans regardless |

### `get_top_headlines`

Same parameters, minus `search_in` and `sort_by`, plus:

| Parameter | Default | Notes |
| --- | --- | --- |
| `category` | `general` | `general`, `world`, `nation`, `business`, `technology`, `entertainment`, `sports`, `science`, `health` |
| `query` | — | Optional keyword filter over the headlines |

## Setup

Get a free API key at [gnews.io](https://gnews.io/) and put it in `.env`:

```
GNEWS_API_KEY=your_key_here
```

Install and run:

```bash
uv sync
uv run build-mcp-server     # or: uv run python -m build_mcp_server
```

The server speaks MCP over stdio.

## Client configuration

Claude Desktop (`claude_desktop_config.json`) or any other stdio MCP client:

```json
{
  "mcpServers": {
    "gnews": {
      "command": "uv",
      "args": ["--directory", "F:\\Agentic AI\\build_mcp_server", "run", "build-mcp-server"],
      "env": { "GNEWS_API_KEY": "your_key_here" }
    }
  }
}
```

Claude Code:

```bash
claude mcp add gnews --env GNEWS_API_KEY=your_key_here -- uv run --directory "F:\Agentic AI\build_mcp_server" build-mcp-server
```

## Layout

- [src/build_mcp_server/server.py](src/build_mcp_server/server.py) — `MCPServer` instance, lifespan, and the two tools
- [src/build_mcp_server/gnews.py](src/build_mcp_server/gnews.py) — GNews HTTP client, response models, parameter value sets
- [src/build_mcp_server/__init__.py](src/build_mcp_server/__init__.py) — entry point

## Notes on the free plan

- 100 requests/day; exceeding it returns HTTP 429, surfaced as a readable tool error.
- `max_articles` above 10 and some parameters are rejected with HTTP 403.
- `content` is always truncated — follow the article `url` for full text.
- Search results are delayed relative to `top-headlines`, so a query can report a
  large `total_articles` while returning few or no articles for a narrow filter.

The API key travels in the GNews query string, so the server lowers httpx's
request logging and redacts `apikey=` from any error text before it reaches the
client.

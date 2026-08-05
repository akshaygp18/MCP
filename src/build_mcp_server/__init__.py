"""MCP server exposing the GNews API as tools."""

from __future__ import annotations

import logging

from dotenv import load_dotenv

from .server import server



def main() -> None:
    """Entry point: load configuration and serve over stdio."""
    load_dotenv()
    # httpx logs each request URL at INFO, and the GNews key travels in the
    # query string -- keep it out of the client's log stream.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    server.run(transport="stdio")


__all__ = ["main", "server"]

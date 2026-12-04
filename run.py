"""Convenience entrypoint that ensures Windows SelectorEventLoop for psycopg3 async."""

from __future__ import annotations

import asyncio
import sys

import uvicorn

from app.config import get_settings

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.backend_host,
        port=settings.backend_port,
        reload=settings.environment == "development",
        reload_includes=[".env"],
        loop="asyncio",
    )


if __name__ == "__main__":
    main()

import asyncio


def selector_loop() -> asyncio.AbstractEventLoop:
    """Give psycopg socket readiness notifications on native Windows."""
    return asyncio.SelectorEventLoop()

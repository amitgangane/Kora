"""FastAPI app entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend import applog
from backend.routes import router

# .env wins over variables already set, so a terminal opened before .env was
# edited cannot make the server use old values.
load_dotenv(override=True)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    handler = applog.start()
    yield
    applog.stop(handler)


app = FastAPI(title="Desktop Assistant", version="0.1.0", lifespan=lifespan)
app.include_router(router)

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def chat_page() -> FileResponse:
    """The chat window. It holds no secrets; the browser asks the user for the key."""
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={
            # Only our own scripts may run, and no other site may embed the page.
            "Content-Security-Policy": (
                "default-src 'self'; img-src 'self' data:; base-uri 'none'; "
                "form-action 'self'; frame-ancestors 'none'"
            ),
            "Cache-Control": "no-cache",
        },
    )

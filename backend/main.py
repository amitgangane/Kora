"""FastAPI app entry point."""

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.routes import router

# .env wins over variables already set, so a terminal opened before .env was
# edited cannot make the server use old values.
load_dotenv(override=True)

app = FastAPI(title="Desktop Assistant", version="0.1.0")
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

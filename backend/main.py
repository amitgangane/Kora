"""FastAPI app entry point."""

from dotenv import load_dotenv
from fastapi import FastAPI

from backend.routes import router

# .env wins over variables already set, so a terminal opened before .env was
# edited cannot make the server use old values.
load_dotenv(override=True)

app = FastAPI(title="Desktop Assistant", version="0.1.0")
app.include_router(router)

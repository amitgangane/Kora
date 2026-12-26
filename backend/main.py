"""FastAPI app entry point."""

from dotenv import load_dotenv
from fastapi import FastAPI

from backend.routes import router

load_dotenv()

app = FastAPI(title="Desktop Assistant", version="0.1.0")
app.include_router(router)

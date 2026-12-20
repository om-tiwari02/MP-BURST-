from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles
from .database import engine, mongo_enabled
from .mongo import database
from pymongo.errors import PyMongoError, DuplicateKeyError
from fastapi.responses import JSONResponse
from . import models
from .migrations import migrate_existing_schema
from .routers import tests, views, chat, auth, planner
import os
import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.middleware.httpsredirect import HTTPSRedirectMiddleware
from .security import protect, initialize_limits
from .services.scheduler import tick

# Create database tables
if not mongo_enabled():
    models.Base.metadata.create_all(bind=engine)
    migrate_existing_schema()

async def schedule_loop():
    while True:
        try:
            await run_in_threadpool(tick)
        except Exception as exc:
            logging.getLogger(__name__).error("Scheduler tick failed (%s)", type(exc).__name__)
        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app):
    initialize_limits()
    task = asyncio.create_task(schedule_loop()) if os.getenv("SCHEDULER_ENABLED", "0") == "1" and os.getenv("VERCEL") != "1" else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(title="MP BURST", lifespan=lifespan)
app.middleware("http")(protect)
if os.getenv("APP_ENV") == "production":
    from urllib.parse import urlsplit
    base = urlsplit(os.getenv("APP_BASE_URL", ""))
    if base.scheme != "https" or not base.hostname or base.path not in ("", "/"):
        raise RuntimeError("Production requires APP_BASE_URL=https://your-domain with no path.")
    if not mongo_enabled():
        raise RuntimeError("Production requires DB_BACKEND=mongodb.")
    app.add_middleware(HTTPSRedirectMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[base.hostname])

# Mount static files
static_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
app.mount("/static", StaticFiles(directory=static_dir), name="static")

# Include routers
app.include_router(auth.router)
app.include_router(tests.router)
app.include_router(views.router)
app.include_router(chat.router)
app.include_router(planner.router)


@app.exception_handler(PyMongoError)
async def database_failure(request, exc):
    if isinstance(exc, DuplicateKeyError):
        return JSONResponse({"detail": "This record already exists."}, status_code=409)
    if exc.has_error_label("TransientTransactionError"):
        return JSONResponse({"detail": "The data changed during this request. Please retry."}, status_code=409)
    return JSONResponse({"detail": "Database unavailable. Please retry shortly."}, status_code=503)

@app.get("/api/health")
def read_root():
    if mongo_enabled():
        database().command("ping")
    return {"status": "healthy", "message": "MP BURST API is running",
            "database": "mongodb" if mongo_enabled() else "sqlite"}

@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)

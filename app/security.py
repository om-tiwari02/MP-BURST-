"""Request protections shared by all workers through the configured database."""
import logging
import os
import time
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from sqlalchemy import Table, Column, String, Integer, MetaData, delete
from sqlalchemy.dialects.sqlite import insert
from pymongo import ReturnDocument
from .database import engine, mongo_enabled
from .mongo import database

limits = {
    "/login": (10, 60), "/register": (5, 3600),
    "/forgot-password": (5, 3600), "/forgot-password/reset": (10, 60),
    "/login/verify": (10, 60), "/login/resend": (5, 300),
    "/api/chat": (20, 60),
}
rate_table = Table("request_limits", MetaData(), Column("key", String, primary_key=True),
                   Column("count", Integer, nullable=False), Column("expires", Integer, nullable=False))


def initialize_limits():
    if not mongo_enabled():
        rate_table.create(engine, checkfirst=True)


def consume_limit(path, client, now=None):
    limit, window = limits[path]
    now = time.time() if now is None else now
    bucket = int(now) // window
    end = (bucket + 1) * window
    key = f"{path}:{client}:{bucket}"
    if mongo_enabled():
        record = database().request_limits.find_one_and_update(
            {"_id": key}, {"$inc": {"count": 1}, "$setOnInsert": {
                "expires_at": datetime.utcfromtimestamp(end) + timedelta(minutes=1)}},
            upsert=True, return_document=ReturnDocument.AFTER)
        count = record["count"]
    else:
        with engine.begin() as conn:
            conn.execute(delete(rate_table).where(rate_table.c.expires < int(now)))
            statement = insert(rate_table).values(key=key, count=1, expires=end)
            statement = statement.on_conflict_do_update(
                index_elements=[rate_table.c.key], set_={"count": rate_table.c.count + 1})
            count = conn.execute(statement.returning(rate_table.c.count)).scalar_one()
    return max(1, end - int(now)) if count > limit else 0


def origin(value):
    parsed = urlsplit(value)
    return parsed.scheme.lower(), parsed.netloc.lower()


async def protect(request, call_next):
    started = time.monotonic()
    production = os.getenv("APP_ENV") == "production"
    unsafe = request.method not in ("GET", "HEAD", "OPTIONS")
    if unsafe:
        expected = origin(os.getenv("APP_BASE_URL") or str(request.base_url))
        supplied = request.headers.get("origin") or request.headers.get("referer")
        cross_site = request.headers.get("sec-fetch-site") == "cross-site"
        if cross_site or (supplied and origin(supplied) != expected) or (production and not supplied):
            return JSONResponse({"detail": "Please submit this request from the MP BURST website."}, status_code=403)
    if request.method == "POST" and request.url.path in limits:
        try:
            retry = await run_in_threadpool(consume_limit, request.url.path,
                                            request.client.host if request.client else "unknown")
        except Exception as exc:
            logging.getLogger(__name__).error("Request limit storage unavailable (%s)", type(exc).__name__)
            return JSONResponse({"detail": "Service temporarily unavailable. Please retry shortly."}, status_code=503)
        if retry:
            return JSONResponse({"detail": "Too many requests. Please wait before trying again."},
                                status_code=429, headers={"Retry-After": str(retry)})
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.cookies.get("access_token") or request.url.path.startswith(("/login", "/forgot-password")):
        response.headers["Cache-Control"] = "no-store"
    if production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    logging.getLogger("mpburst.requests").info("%s %s status=%s duration_ms=%d", request.method,
        request.url.path, response.status_code, (time.monotonic()-started)*1000)
    return response

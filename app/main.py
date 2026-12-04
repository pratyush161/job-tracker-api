import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from app.api.router import api_router
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.core.security_middleware import SecurityMiddleware
from app.db.init_db import init_db
from app.db.migrate import is_up_to_date
from app.db.session import engine, wait_for_db
from app.scheduler import scheduler_loop

configure_logging(settings.LOG_LEVEL)
logger = logging.getLogger("job_tracker.app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "Starting %s v%s (environment=%s, embedded_scheduler=%s)",
        settings.PROJECT_NAME, settings.VERSION, settings.ENVIRONMENT.value, settings.ENABLE_SCHEDULER,
    )
    await asyncio.to_thread(wait_for_db)  # the DB container may still be starting
    if settings.AUTO_CREATE_TABLES:
        logger.warning("AUTO_CREATE_TABLES is on (development only): creating tables from the models")
        await asyncio.to_thread(init_db)
    elif not await asyncio.to_thread(is_up_to_date):
        # Refuse to serve traffic against an un-migrated schema
        raise RuntimeError("Database schema is not at the latest migration. Run: python -m app.db.migrate")

    stop = asyncio.Event()
    task = None
    if settings.ENABLE_SCHEDULER:
        task = asyncio.create_task(scheduler_loop(settings.SCHEDULER_INTERVAL_SECONDS, stop))
    try:
        yield
    finally:
        stop.set()
        if task:
            try:
                await asyncio.wait_for(task, timeout=30)
            except asyncio.TimeoutError:
                task.cancel()
        logger.info("Application shutdown complete")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Track job applications, status history, interviews, reminders and statistics.",
    lifespan=lifespan,
)



app.add_middleware(SecurityMiddleware, max_bytes=settings.MAX_REQUEST_BYTES)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,  # explicit list; wildcard is rejected in production by Settings
    allow_credentials=False,  # auth uses Bearer tokens, not cookies
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- error handling: consistent {"detail": ...} bodies, no internals leaked ------------------------
@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError):
    # FastAPI's default body echoes the submitted values (``input``) - that would reflect passwords
    # back to the client and into proxy logs. Only location/message/type are returned.
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.exception_handler(OperationalError)
async def db_unavailable_handler(_: Request, exc: OperationalError):
    logger.error("Database unavailable: %s", type(exc.orig).__name__ if exc.orig else "OperationalError")
    return JSONResponse(status_code=503, content={"detail": "Service temporarily unavailable"})


@app.exception_handler(IntegrityError)
async def integrity_error_handler(_: Request, exc: IntegrityError):
    logger.warning("Unhandled integrity error: %s", type(exc.orig).__name__ if exc.orig else "IntegrityError")
    return JSONResponse(status_code=409, content={"detail": "The request conflicts with existing data"})


@app.exception_handler(DBAPIError)
async def dbapi_error_handler(_: Request, exc: DBAPIError):
    logger.exception("Database error")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.include_router(api_router, prefix=settings.API_V1_PREFIX)


@app.get("/", tags=["Health"], include_in_schema=False)
def root():
    return {"name": settings.PROJECT_NAME, "version": settings.VERSION, "docs": "/docs"}


@app.get("/health/live", tags=["Health"])
def liveness():
    """Process is up (does not touch the database)."""
    return {"status": "ok"}


@app.get("/health/worker", tags=["Health"])
def worker_health():
    """Monitoring: is at least one reminder worker alive, and are reminders failing or overdue?"""
    from app.db.session import SessionLocal
    from app.services import worker_service

    try:
        with SessionLocal() as db:
            status_ = worker_service.get_worker_status(db, settings.SCHEDULER_INTERVAL_SECONDS)
    except Exception:
        logger.error("Worker health check failed: database unreachable")
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return JSONResponse(status_code=200 if status_["alive_workers"] > 0 else 503, content=status_)


@app.get("/health", tags=["Health"])
def health():
    """Readiness: the database must answer. Returns 503 otherwise (used by the Docker healthcheck)."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        logger.error("Health check failed: database unreachable")
        return JSONResponse(status_code=503, content={"status": "unavailable", "detail": "database unreachable"})
    return {"status": "ok"}

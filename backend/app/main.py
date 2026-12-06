"""FastAPI application factory."""

import hmac
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import __version__
import asyncio

from app.api import ai, calendar, chat, dashboard, google, users, telegram, programs, data, weather, habits, notifications, notion, schedule, school, settings, tasks
from app.integrations.google_calendar.auth import GoogleAuth, GoogleAuthError
from app.integrations.google_calendar.event_service import NeedsScope
from app.integrations.google_calendar.client import GoogleApiError, GoogleCalendarClient
from app.integrations.google_calendar.sync_service import CalendarSync
from app.db.session import SessionLocal
from app.services import notifications as notifications_svc
from app.config import Config, get_config
from app.db.session import dispose_db, init_db
from app.logging_setup import setup_logging
from app.services.common import Invalid, NotFound
from app.services.llm.ollama import OllamaProvider
from sqlalchemy.exc import IntegrityError
from app.watchdog import start_parent_watchdog
from app.channels.telegram.bot import TelegramBot
from app.api import canvas as canvas_api
from app.api import assistant as assistant_api
from app.api import academic as academic_api
from app.api import agent as agent_api
from app.api import videos as videos_api
from app.api import openui as openui_api
from app.api import openui_web as openui_web_api
from app.integrations.canvas.state import CanvasState

log = logging.getLogger("proto_1")

APP_ID = "proto_1"  # BackendManager checks this to recognise "our" backend on the port


async def _reminder_loop(interval: float = 60.0) -> None:
    """Create due reminders every minute, in a worker thread so the API stays responsive."""

    def run_once():
        with SessionLocal() as db:
            notifications_svc.scan(db)
            notifications_svc.prune(db)
        with SessionLocal() as db:  # focus history: freeze finished days (a no-op once up to date)
            from app.services import focus as focus_svc
            try:
                focus_svc.snapshot_missing(db)
            except Exception:
                log.exception("Daily snapshot failed")

    while True:
        try:
            await asyncio.to_thread(run_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Reminder scan failed")
        await asyncio.sleep(interval)


async def _canvas_loop(app, check_every: float = 60.0) -> None:
    """Keep the Canvas copy fresh (interval set in Settings → Canvas, default 30 min). Never raises: a Canvas
    failure is recorded in the sync history and must not affect anything else."""
    await asyncio.sleep(20)
    while True:
        try:
            await app.state.canvas.sync.ensure_fresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Canvas background sync failed")
        await asyncio.sleep(check_every)


async def _assistant_loop(app, interval: float = 60.0) -> None:
    """The background assistant: briefings, suggestions and check-ins (see services/assistant.py)."""
    from app.services import assistant
    await asyncio.sleep(30)
    while True:
        try:
            await assistant.tick(app.state)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Assistant tick failed")
        await asyncio.sleep(interval)


async def _insights_loop(app, interval: float = 300.0) -> None:
    """Dashboard insights from the local AI, once in the morning and once in the evening (see services/insights.py)."""
    from app.services import insights
    await asyncio.sleep(90)
    while True:
        try:
            await insights.tick(app.state)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Insights tick failed")
        await asyncio.sleep(interval)


async def _ollama_idle_loop(app, interval: float = 60.0) -> None:
    """Idle mode: quit the local AI after a while without use (services/llm/power.py)."""
    from app.db.session import SessionLocal
    from app.services import settings as settings_svc
    while True:
        await asyncio.sleep(interval)
        try:
            power = getattr(app.state.llm, "power", None)
            if power is None:
                continue
            with SessionLocal() as db:
                ai = settings_svc.get_ai(db, app.state.config)
            await power.check_idle(ai.ollama_url, ai.idle_minutes, ai.idle_stop)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Idle check failed")


async def _academic_jobs_loop(app, idle: float = 3.0) -> None:
    """Background academic work (indexing documents, embeddings, transcription), one job at a time."""
    from app.academic import jobs
    await asyncio.sleep(5)
    while True:
        try:
            ran = await jobs.run_next(app.state)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Academic job loop failed")
            ran = False
        await asyncio.sleep(0.2 if ran else idle)


async def _calendar_loop(app, interval: float = 300.0) -> None:
    """Keep the Google Calendar copy fresh in the background (every 5 minutes when connected)."""
    await asyncio.sleep(5)
    while True:
        await app.state.gsync.ensure_fresh(max_age=interval - 10)
        await asyncio.sleep(interval)


async def _agent_loop(app) -> None:
    """The agent: runs queued tasks (max 1–2 at a time) and sends queued Telegram messages promptly."""
    from app.channels.telegram import delivery
    runner = app.state.agent_runner
    await asyncio.sleep(2)
    runner.recover()
    from app.agent.files import ensure_workspace
    ensure_workspace()
    while True:
        try:
            runner.start_queued()
            await delivery.flush(getattr(app.state, "telegram", None))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Agent loop failed")
        await asyncio.sleep(3)


def _web_dir() -> "Path | None":
    """Where the built web app is: PROTO_1_WEB_DIR (set by the Mac app for the bundled copy), else web/dist in the
    repository (development). None when it hasn't been built."""
    import os
    from pathlib import Path
    env = os.environ.get("PROTO_1_WEB_DIR")
    path = Path(env) if env else Path(__file__).resolve().parents[2] / "web" / "dist"
    return path if (path / "index.html").is_file() else None


def create_app(config: Config | None = None, db_url: str | None = None, notion_transport=None,
               google_transport=None, telegram_transport=None, weather_transport=None, canvas_transport=None,
               agent_transport=None) -> FastAPI:
    config = config or get_config()
    instance_id = uuid.uuid4().hex

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config.data_dir.mkdir(parents=True, exist_ok=True)
        setup_logging(config.log_dir, config.dev)
        if db_url is None:
            from app.services.backup import apply_pending_restore
            if apply_pending_restore(config.db_path, config.data_dir):
                log.info("Restored the database from a backup (the previous one is in backups/)")
        init_db(db_url or f"sqlite:///{config.db_path}")
        from app.services import videos as videos_svc
        videos_svc.THUMB_DIR = config.data_dir / "videos"   # local thumbnail copies
        try:
            from app.services import tasks as tasks_svc
            with SessionLocal() as db:
                if moved := tasks_svc.migrate_categories(db):
                    log.info("To-Do: moved %d categorised tasks into projects", moved)
                tasks_svc.prune_deleted(db)
        except Exception:  # never block startup on this
            log.exception("To-Do project migration failed")
        from app.services.llm.power import OllamaPower
        app.state.llm = OllamaProvider(power=OllamaPower())
        app.state.notion = notion.NotionState(config.notion_token, transport=notion_transport)
        app.state.google = GoogleAuth(transport=google_transport)
        app.state.gcal = GoogleCalendarClient(app.state.google, transport=google_transport,
                                              backoff=0.0 if google_transport else 0.5)
        app.state.gsync = CalendarSync(app.state.google, app.state.gcal)

        def _forget_google():
            with SessionLocal() as db:
                CalendarSync.clear_all(db)
        app.state.on_google_disconnect = _forget_google
        app.state.canvas = CanvasState(config, transport=canvas_transport)
        from app.academic import bootstrap as academic_bootstrap
        academic_bootstrap.start(app.state)
        app.state.telegram = TelegramBot(app.state, transport=telegram_transport)
        from app.integrations.weather.service import WeatherService
        app.state.weather = WeatherService(transport=weather_transport)
        if config.auth_token is None:
            log.warning("PROTO_1_AUTH_TOKEN not set: API auth disabled (development only)")
        if config.parent_pid:
            start_parent_watchdog(config.parent_pid)
        reminders = asyncio.create_task(_reminder_loop()) if config.reminders else None
        calendar_sync = asyncio.create_task(_calendar_loop(app)) if config.reminders else None
        canvas_sync = asyncio.create_task(_canvas_loop(app)) if config.reminders else None
        from app.services import assistant as assistant_svc
        if not any(isinstance(c, assistant_svc.TelegramForward) for c in notifications_svc.CHANNELS):
            notifications_svc.CHANNELS.append(assistant_svc.TelegramForward())
        assistant_task = asyncio.create_task(_assistant_loop(app)) if config.reminders else None
        jobs_task = asyncio.create_task(_academic_jobs_loop(app)) if config.reminders else None
        insights_task = asyncio.create_task(_insights_loop(app)) if config.reminders else None
        idle_task = asyncio.create_task(_ollama_idle_loop(app)) if config.reminders else None
        from app.agent.runner import Runner
        from app.agent import scheduler as agent_scheduler
        from app.agent import tools as agent_tools
        agent_tools.register_app_tools()
        app.state.agent_transport = agent_transport
        app.state.agent_runner = Runner(app.state)
        agent_task = asyncio.create_task(_agent_loop(app)) if config.reminders else None
        agent_sched = asyncio.create_task(agent_scheduler.loop(app.state)) if config.reminders else None
        log.info("Backend started (instance %s, dev=%s)", instance_id[:8], config.dev)
        yield
        if reminders:
            reminders.cancel()
        if calendar_sync:
            calendar_sync.cancel()
        if canvas_sync:
            canvas_sync.cancel()
        if assistant_task:
            assistant_task.cancel()
        if jobs_task:
            jobs_task.cancel()
        for t in (agent_task, agent_sched, insights_task, idle_task):
            if t:
                t.cancel()
        for t in list(app.state.agent_runner.running.values()):
            t.cancel()  # tasks keep status "running" and resume from their checkpoint next start
        await app.state.telegram.aclose()
        await app.state.weather.aclose()
        await app.state.canvas.aclose()
        await app.state.gcal.aclose()
        await app.state.llm.aclose()
        if app.state.notion.client:
            await app.state.notion.client.aclose()
        dispose_db()
        log.info("Backend stopped cleanly")

    app = FastAPI(title="proto_1 backend", version=__version__, lifespan=lifespan,
                  docs_url="/docs" if config.dev else None, redoc_url=None, openapi_url="/openapi.json" if config.dev else None)
    app.state.config = config

    # Reject requests whose Host header isn't localhost (blocks DNS-rebinding attacks from web pages).
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    expected = config.auth_token.get_secret_value().encode() if config.auth_token else None

    @app.middleware("http")
    async def auth_and_timing(request: Request, call_next):
        start = time.perf_counter()
        if expected is not None and request.url.path.startswith("/api"):
            header = request.headers.get("authorization", "")
            token = header.removeprefix("Bearer ").encode()
            if not hmac.compare_digest(token, expected):
                return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        response = await call_next(request)
        # Path + status + time only. No bodies, no query strings (they may contain search text).
        log.info("%s %s -> %s (%.0f ms)", request.method, request.url.path, response.status_code,
                 (time.perf_counter() - start) * 1000)
        return response

    @app.exception_handler(NotFound)
    async def not_found(request: Request, exc: NotFound):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(Invalid)
    async def invalid(request: Request, exc: Invalid):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(GoogleApiError)
    async def google_api_error(request: Request, exc: GoogleApiError):
        return JSONResponse({"detail": str(exc)}, status_code=502 if (exc.status or 500) >= 500 else 400)

    @app.exception_handler(GoogleAuthError)
    async def google_auth_error(request: Request, exc: GoogleAuthError):
        return JSONResponse({"detail": str(exc), "needs_reauth": exc.reauth}, status_code=400)

    @app.exception_handler(NeedsScope)
    async def needs_scope(request: Request, exc: NeedsScope):
        return JSONResponse({"detail": str(exc), "needs_scope": True}, status_code=409)

    @app.exception_handler(IntegrityError)
    async def integrity(request: Request, exc: IntegrityError):
        return JSONResponse({"detail": "That conflicts with existing data (duplicate or missing reference)."}, status_code=409)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("Unhandled error on %s", request.url.path)
        return JSONResponse({"detail": "Internal error. See backend log for details."}, status_code=500)

    @app.get("/health")
    def health():
        # Public on purpose (no secrets): lets the Swift app tell whether the port holds our backend.
        return {"app": APP_ID, "version": __version__, "instance_id": instance_id, "status": "ok"}

    for router in (tasks.router, chat.router, ai.router, settings.router, schedule.router, school.router,
                   habits.router, dashboard.router, notion.router, notifications.router, google.router, calendar.router, users.router, telegram.router, programs.router, data.router, weather.router,
                   canvas_api.router, assistant_api.router, academic_api.router, agent_api.router, videos_api.router, openui_api.router,
                   openui_web_api.router):
        app.include_router(router, prefix="/api")
    app.include_router(google.callback_router)  # Google's sign-in redirect (public, state-checked)
    web_dir = _web_dir()
    if web_dir is not None:  # the React web app (web/): static files, no data; its API calls carry the token
        from fastapi.staticfiles import StaticFiles
        app.mount("/app", StaticFiles(directory=web_dir, html=True), name="web")
    return app

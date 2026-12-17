"""FastAPI application factory and lifecycle management."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Make application INFO diagnostics visible with both `uvicorn` and direct runs.
_log_level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
logging.basicConfig(
    level=_log_level,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
_root_logger = logging.getLogger()
_root_logger.setLevel(_log_level)
for _handler in _root_logger.handlers:
    if _handler.level > _log_level:
        _handler.setLevel(_log_level)

from .api.middleware import RateLimitMiddleware
from .api.routes.analysis import router as analysis_router
from .api.routes.auth import router as auth_router
from .api.routes.chat import router as chat_router, service as chat_service
from .api.routes.health import router as health_router
from .api.routes.history import router as history_router
from .api.routes.mood import router as mood_router
from .config import settings
from .db.connection import check_database, client, ensure_indexes
from .services.mail_service import MailService

logger = logging.getLogger(__name__)
mail_service = MailService()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize shared services at startup and close the database at shutdown."""
    logger.info("Starting Lamira backend dependency checks")
    app.state.database_ready = False
    app.state.indexes_ready = False
    app.state.database_error = False
    app.state.model_error = False
    app.state.model_ready = False

    async def warmup():
        """Warm independent external dependencies without blocking app startup."""
        smtp_check = asyncio.create_task(mail_service.check_connection())
        try:
            await check_database()
            app.state.database_ready = True
            logger.info("MongoDB connection established")
            try:
                app.state.indexes_ready = await ensure_indexes()
            except Exception:
                logger.exception("Database index initialization failed")
        except Exception:
            app.state.database_error = True
            logger.exception("MongoDB is unavailable during startup")
        try:
            await chat_service.model.load()
            app.state.model_ready = chat_service.model.is_ready
            logger.info("Chat model initialization complete: ready=%s", app.state.model_ready)
        except Exception:
            app.state.model_error = True
            logger.exception("Chat model could not be loaded during startup")
        app.state.smtp_reachable = await smtp_check
        logger.info("Lamira backend dependency checks finished")

    warmup_task = asyncio.create_task(warmup())
    yield
    await warmup_task
    client.close()

app = FastAPI(title="Lamira Backend API", lifespan=lifespan)
origins = list(
    {
        origin.rstrip("/")
        for origin in (settings.frontend_url, settings.frontend_base)
        if origin
    }
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_origin_regex=r"https://.*\.vercel\.app|http://localhost:3000",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RateLimitMiddleware)
app.include_router(auth_router)
app.include_router(chat_router)
app.include_router(history_router)
app.include_router(mood_router)
app.include_router(analysis_router)
app.include_router(health_router)

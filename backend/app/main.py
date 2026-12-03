import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import Base, SessionLocal, engine
from .routers import activation, advisor, auth_platform, calls, dashboard
from . import instance, jobs, services  # noqa: F401  (services registers event handlers)


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        d = {"ts": self.formatTime(r), "level": r.levelname, "msg": r.getMessage()}
        d.update(getattr(r, "ctx", {}))
        return json.dumps(d)


_h = logging.StreamHandler()
_h.setFormatter(JsonFormatter())
log = logging.getLogger("brokeriq")
log.addHandler(_h)
log.setLevel(logging.INFO)

@asynccontextmanager
async def lifespan(_app):
    worker = None
    if get_settings().job_worker == "embedded":
        worker = jobs.Worker()
        worker.start()
        log.info("embedded job worker started", extra={"ctx": {"worker": worker.id}})
    yield
    if worker:
        worker.stop()


app = FastAPI(title="BrokerIQ API", version="0.1.0", lifespan=lifespan,
              description="Unified API for Dormant Customer Activation, AI Call Monitoring and the AI Advisor Assistant.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"], allow_methods=["*"], allow_headers=["*"],
                   allow_credentials=True)  # httpOnly cookie auth; origin list above is explicit (never "*")


@app.middleware("http")
async def access_log(request: Request, call_next):
    rid, t0 = uuid.uuid4().hex[:8], time.time()
    resp = await call_next(request)
    resp.headers["X-Request-ID"] = rid
    resp.headers["X-Content-Type-Options"] = "nosniff"
    log.info("request", extra={"ctx": {"rid": rid, "method": request.method, "path": request.url.path,
                                       "status": resp.status_code, "ms": int((time.time() - t0) * 1000)}})
    return resp


if get_settings().environment == "dev":
    Base.metadata.create_all(engine)  # dev convenience only; every other environment applies Alembic migrations
else:
    from sqlalchemy import inspect as _inspect
    if "alembic_version" not in _inspect(engine).get_table_names():
        raise RuntimeError("Database has no migration history. Run `alembic upgrade head` (new database) or "
                           "`alembic stamp head` (existing database already at the current schema) before starting.")
instance.verify(engine, SessionLocal)  # refuse to run against another dedicated instance's database or keys
for r in (auth_platform.router, activation.router, calls.router, advisor.router, dashboard.router):
    app.include_router(r, prefix="/api")


@app.get("/api/health")
def health():
    s = get_settings()
    from .services import make_llm
    from .db import SessionLocal
    with SessionLocal() as db:
        llm = make_llm(db)
    return {"status": "ok", **instance.info(), "environment": s.environment, "llm_mode": "mock" if llm.is_mock else llm.provider,
            "stt_mode": "openai-whisper" if s.openai_api_key and s.stt_provider != "mock" else "mock"}

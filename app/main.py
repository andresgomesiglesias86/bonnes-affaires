import logging
import secrets
from base64 import b64decode
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import Response
from sqlmodel import Session

from . import config, settings_store as st
from .db import engine, init_db
from .scheduler import apply_schedule, scheduler
from .web import router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with Session(engine) as s:
        times = st.scan_times(s)
    scheduler.start()
    apply_schedule(times)
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(title="Veille bonnes affaires", lifespan=lifespan)


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    """Authentification HTTP Basic si APP_PASSWORD est défini (recommandé hors réseau local)."""
    if config.APP_PASSWORD and request.url.path != "/health":
        ok = False
        header = request.headers.get("authorization", "")
        if header.lower().startswith("basic "):
            try:
                user, _, pwd = b64decode(header[6:]).decode().partition(":")
                ok = (secrets.compare_digest(user, config.APP_USERNAME or "admin")
                      and secrets.compare_digest(pwd, config.APP_PASSWORD))
            except Exception:  # noqa: BLE001
                ok = False
        if not ok:
            return Response("Authentification requise", status_code=401, headers={"WWW-Authenticate": 'Basic realm="Veille"'})
    return await call_next(request)


@app.get("/health")
def health():
    return {"ok": True, "scheduler": scheduler.running}


app.include_router(router)

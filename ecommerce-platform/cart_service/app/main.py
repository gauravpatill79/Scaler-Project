import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api.dependencies import get_cart_cache
from app.api.routes import router as cart_router
from app.api.security import check_secrets
from app.infrastructure.db.database import Database

logger = logging.getLogger(__name__)

check_secrets()

@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Best-effort: /ready reports Mongo problems, and the worker also
    # creates the indexes.
    try:
        Database.instance().ensure_indexes()
    except Exception:
        logger.exception("Could not ensure cart indexes at startup")
    yield


app = FastAPI(title="Cart Service", version="1.0.0", lifespan=lifespan)
app.include_router(cart_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/ready")
def readiness_check():
    checks = {}
    try:
        Database.instance().ping()
        checks["mongodb"] = "ok"
    except Exception as exc:
        checks["mongodb"] = str(exc)
    try:
        get_cart_cache().ping()
        checks["redis"] = "ok"
    except Exception as exc:
        checks["redis"] = str(exc)
    if any(v != "ok" for v in checks.values()):
        return JSONResponse(status_code=503, content={"status": "unavailable", **checks})
    return {"status": "ready", **checks}

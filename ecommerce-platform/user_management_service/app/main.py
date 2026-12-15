import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api.routes import router as user_router
from app.api.security import check_secrets
from app.infrastructure.db.database import Database
from app.services.admin_bootstrap import check_admin_bootstrap

logger = logging.getLogger(__name__)

check_secrets()
check_admin_bootstrap()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    email, password = os.getenv("ADMIN_BOOTSTRAP_EMAIL"), os.getenv("ADMIN_BOOTSTRAP_PASSWORD")
    if email and password:
        from app.api.dependencies import get_password_hasher, get_user_repository
        from app.services.admin_bootstrap import ensure_admin

        try:
            ensure_admin(get_user_repository(), get_password_hasher(), email, password)
        except Exception:
            logger.exception("Could not create the bootstrap administrator")
    yield


app = FastAPI(title="User Management Service", version="1.0.0", lifespan=lifespan)
app.include_router(user_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/ready")
def readiness_check():
    # Kafka is deliberately not checked: publishes are best-effort after the
    # database commit, so the API can serve requests while the broker is down.
    try:
        Database.instance().ping()
    except Exception as exc:
        return JSONResponse(status_code=503, content={"status": "unavailable", "mysql": str(exc)})
    return {"status": "ready", "mysql": "ok"}

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api.dependencies import get_search_indexer
from app.api.routes import router as product_router
from app.api.security import check_secrets
from app.infrastructure.db.database import Database

check_secrets()

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # The index must exist with its explicit mapping before the first product
    # is indexed; otherwise Elasticsearch creates it with dynamic mapping.
    # Failure is not fatal here because /ready retries it.
    try:
        get_search_indexer().ensure_index()
    except Exception:
        logger.exception("Could not ensure the search index at startup")
    yield


app = FastAPI(title="Product Catalog Service", version="1.0.0", lifespan=lifespan)
app.include_router(product_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/ready")
def readiness_check():
    checks = {}
    try:
        Database.instance().ping()
        checks["mysql"] = "ok"
    except Exception as exc:
        checks["mysql"] = str(exc)
    try:
        get_search_indexer().ensure_index()
        checks["elasticsearch"] = "ok"
    except Exception as exc:
        checks["elasticsearch"] = str(exc)
    if any(v != "ok" for v in checks.values()):
        return JSONResponse(status_code=503, content={"status": "unavailable", **checks})
    return {"status": "ready", **checks}

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api.routes import router as notification_router
from app.api.security import check_secrets
from app.infrastructure.db.database import Database

check_secrets()

app = FastAPI(title="Notification Service", version="1.0.0")
app.include_router(notification_router)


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

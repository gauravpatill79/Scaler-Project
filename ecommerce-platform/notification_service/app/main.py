from fastapi import FastAPI

from app.api.routes import router as notification_router

app = FastAPI(title="Notification Service", version="1.0.0")
app.include_router(notification_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}

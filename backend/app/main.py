from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import get_db
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.routers.equipment import router as equipment_router
from app.routers.telemetry import router as telemetry_router
from app.routers.gateways import router as gateways_router
from app.routers.anomalies import router as anomalies_router
from app.routers.knowledge import router as knowledge_router
from app.routers.auth import router as auth_router
from app.routers.audit import router as audit_router
from app.routers.devices import router as devices_router
from app.routers.work_orders import router as work_orders_router
from app.routers.downtime import router as downtime_router
from app.routers.analytics import router as analytics_router
from app.routers.notifications import router as notifications_router
from app.routers.parts_labor import router as parts_labor_router
from app.routers.purchasing import router as purchasing_router
from app.routers.factory_settings import router as factory_settings_router
from app.routers.sla import router as sla_router
from app.routers.preventive import router as preventive_router

if settings.app_env == "production" and (
    len(settings.jwt_secret_key) < 32
    or settings.jwt_secret_key in {
        "development-only-change-this-secret-before-deploying",
        "replace-with-a-long-random-secret",
    }
):
    raise RuntimeError("JWT_SECRET_KEY must be set to a unique secret in production.")

app = FastAPI(
    telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False},
    title=settings.app_name,
    version="1.0.0",
    docs_url=None if settings.app_env == "production" else "/docs",
    redoc_url=None if settings.app_env == "production" else "/redoc",
    openapi_url=None if settings.app_env == "production" else "/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "service": "plantpulse-api", "version": "1.0.0"}


@app.get("/ready", tags=["system"])
def readiness(db: Session = Depends(get_db)):
    """Dependency readiness check; returns no credentials or infrastructure details."""
    database_ready = False
    try:
        db.execute(text("SELECT 1"))
        database_ready = True
    except Exception:
        db.rollback()

    storage_root = Path(settings.rag_storage_dir).expanduser()
    storage_ready = storage_root.is_dir()
    if storage_ready:
        import os
        storage_ready = os.access(storage_root, os.R_OK | os.W_OK)

    checks = {
        "database": "ready" if database_ready else "unavailable",
        "document_storage": "ready" if storage_ready else "unavailable",
    }
    if not all((database_ready, storage_ready)):
        raise HTTPException(
            status_code=503,
            detail={"status": "not_ready", "checks": checks},
        )
    return {"status": "ready", "checks": checks}

app.include_router(equipment_router, prefix=settings.api_v1_prefix)
app.include_router(telemetry_router, prefix=settings.api_v1_prefix)
app.include_router(gateways_router, prefix=settings.api_v1_prefix)
app.include_router(anomalies_router, prefix=settings.api_v1_prefix)
app.include_router(knowledge_router, prefix=settings.api_v1_prefix)
app.include_router(auth_router, prefix=settings.api_v1_prefix)
app.include_router(audit_router, prefix=settings.api_v1_prefix)
app.include_router(devices_router, prefix=settings.api_v1_prefix)
app.include_router(sla_router, prefix=settings.api_v1_prefix)
app.include_router(preventive_router, prefix=settings.api_v1_prefix)
app.include_router(work_orders_router, prefix=settings.api_v1_prefix)
app.include_router(downtime_router, prefix=settings.api_v1_prefix)
app.include_router(analytics_router, prefix=settings.api_v1_prefix)
app.include_router(notifications_router, prefix=settings.api_v1_prefix)
app.include_router(parts_labor_router, prefix=settings.api_v1_prefix)
app.include_router(purchasing_router, prefix=settings.api_v1_prefix)
app.include_router(factory_settings_router, prefix=settings.api_v1_prefix)

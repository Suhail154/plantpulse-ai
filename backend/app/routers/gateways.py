from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import GatewayStatus

router = APIRouter(tags=["gateways"])


@router.get("/gateways/status")
def list_gateway_status(db: Session = Depends(get_db)):
    """Return last-known gateway connectivity; status is updated by gateway workers."""
    rows = db.scalars(select(GatewayStatus).order_by(GatewayStatus.gateway_id)).all()
    return [
        {
            "gateway_id": row.gateway_id,
            "protocol": row.protocol,
            "endpoint_url": row.endpoint_url,
            "status": row.status,
            "last_connected_at": row.last_connected_at,
            "last_read_at": row.last_read_at,
            "last_error": row.last_error,
            "updated_at": row.updated_at,
        }
        for row in rows
    ]

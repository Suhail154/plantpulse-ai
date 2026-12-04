import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import Factory, User
from app.routers.auth import get_current_user, require_factory_admin

router = APIRouter(prefix="/factory/settings", tags=["factory settings"])


class CurrencyUpdate(BaseModel):
    currency_code: str = Field(min_length=3, max_length=3)


@router.get("/currency")
def get_currency(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    factory = db.get(Factory, user.factory_id)
    if factory is None:
        raise HTTPException(status_code=404, detail="Factory not found.")
    return {"factory_id": str(factory.id), "currency_code": factory.currency_code}


@router.put("/currency")
def update_currency(
    payload: CurrencyUpdate,
    user: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    code = payload.currency_code.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise HTTPException(status_code=422, detail="Currency must be a three-letter ISO-style code.")
    factory = db.get(Factory, user.factory_id)
    if factory is None:
        raise HTTPException(status_code=404, detail="Factory not found.")
    previous = factory.currency_code
    factory.currency_code = code
    record_audit(db, factory_id=user.factory_id, actor_user_id=user.id,
        action="factory.currency_updated", resource_type="factory",
        resource_id=str(factory.id), details={"previous": previous, "current": code})
    db.commit()
    return {"factory_id": str(factory.id), "currency_code": code}

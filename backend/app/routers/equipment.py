import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.database import get_db
from app.audit import record_audit
from app.models import Equipment, Sensor, User
from app.routers.auth import get_current_user, require_knowledge_editor
from app.schemas import EquipmentCreate, EquipmentRead, SensorCreate, SensorRead

router = APIRouter(tags=["equipment"])

@router.post("/equipment", response_model=EquipmentRead, status_code=status.HTTP_201_CREATED)
def create_equipment(payload: EquipmentCreate, user: User = Depends(require_knowledge_editor), db: Session = Depends(get_db)):
    equipment = Equipment(factory_id=user.factory_id, **payload.model_dump())
    db.add(equipment)
    try:
        db.flush()
        record_audit(db, factory_id=user.factory_id, actor_user_id=user.id, action="equipment.created", resource_type="equipment", resource_id=str(equipment.id), details={"equipment_code": equipment.equipment_code, "equipment_type": equipment.equipment_type.value})
        db.commit()
        db.refresh(equipment)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Equipment code already exists.")
    return equipment

@router.get("/equipment", response_model=list[EquipmentRead])
def list_equipment(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Equipment).where(Equipment.factory_id == user.factory_id).order_by(Equipment.created_at.desc())).all()

@router.get("/equipment/{equipment_id}", response_model=EquipmentRead)
def get_equipment(equipment_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    equipment = db.scalar(select(Equipment).where(Equipment.id == equipment_id, Equipment.factory_id == user.factory_id))
    if equipment is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    return equipment

@router.post("/equipment/{equipment_id}/sensors", response_model=SensorRead, status_code=status.HTTP_201_CREATED)
def create_sensor(equipment_id: uuid.UUID, payload: SensorCreate, user: User = Depends(require_knowledge_editor), db: Session = Depends(get_db)):
    if db.scalar(select(Equipment).where(Equipment.id == equipment_id, Equipment.factory_id == user.factory_id)) is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    sensor = Sensor(equipment_id=equipment_id, **payload.model_dump())
    db.add(sensor)
    try:
        db.flush()
        record_audit(db, factory_id=user.factory_id, actor_user_id=user.id, action="sensor.created", resource_type="sensor", resource_id=str(sensor.id), details={"sensor_code": sensor.sensor_code, "equipment_id": str(equipment_id)})
        db.commit()
        db.refresh(sensor)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Sensor code already exists.")
    return sensor

@router.get("/equipment/{equipment_id}/sensors", response_model=list[SensorRead])
def list_sensors(equipment_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if db.scalar(select(Equipment).where(Equipment.id == equipment_id, Equipment.factory_id == user.factory_id)) is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    return db.scalars(select(Sensor).where(Sensor.equipment_id == equipment_id)).all()

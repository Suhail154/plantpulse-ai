import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Equipment, Sensor
from app.schemas import EquipmentCreate, EquipmentRead, SensorCreate, SensorRead

router = APIRouter(tags=["equipment"])

@router.post("/equipment", response_model=EquipmentRead, status_code=status.HTTP_201_CREATED)
def create_equipment(payload: EquipmentCreate, db: Session = Depends(get_db)):
    equipment = Equipment(**payload.model_dump())
    db.add(equipment)
    try:
        db.commit()
        db.refresh(equipment)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Equipment code already exists.")
    return equipment

@router.get("/equipment", response_model=list[EquipmentRead])
def list_equipment(db: Session = Depends(get_db)):
    return db.scalars(select(Equipment).order_by(Equipment.created_at.desc())).all()

@router.get("/equipment/{equipment_id}", response_model=EquipmentRead)
def get_equipment(equipment_id: uuid.UUID, db: Session = Depends(get_db)):
    equipment = db.get(Equipment, equipment_id)
    if equipment is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    return equipment

@router.post("/equipment/{equipment_id}/sensors", response_model=SensorRead, status_code=status.HTTP_201_CREATED)
def create_sensor(equipment_id: uuid.UUID, payload: SensorCreate, db: Session = Depends(get_db)):
    if db.get(Equipment, equipment_id) is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    sensor = Sensor(equipment_id=equipment_id, **payload.model_dump())
    db.add(sensor)
    try:
        db.commit()
        db.refresh(sensor)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Sensor code already exists.")
    return sensor

@router.get("/equipment/{equipment_id}/sensors", response_model=list[SensorRead])
def list_sensors(equipment_id: uuid.UUID, db: Session = Depends(get_db)):
    if db.get(Equipment, equipment_id) is None:
        raise HTTPException(status_code=404, detail="Equipment not found.")
    return db.scalars(select(Sensor).where(Sensor.equipment_id == equipment_id)).all()

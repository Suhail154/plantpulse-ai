import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from app.models import EquipmentStatus, EquipmentType

class EquipmentCreate(BaseModel):
    equipment_code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=160)
    equipment_type: EquipmentType
    manufacturer: str | None = None
    model_number: str | None = None
    location: str | None = None

class EquipmentRead(BaseModel):
    id: uuid.UUID
    equipment_code: str
    name: str
    equipment_type: EquipmentType
    manufacturer: str | None
    model_number: str | None
    location: str | None
    status: EquipmentStatus
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class SensorCreate(BaseModel):
    sensor_code: str = Field(min_length=2, max_length=64)
    measurement_type: str = Field(min_length=2, max_length=80)
    unit: str = Field(min_length=1, max_length=32)
    description: str | None = None

class SensorRead(BaseModel):
    id: uuid.UUID
    sensor_code: str
    equipment_id: uuid.UUID
    measurement_type: str
    unit: str
    description: str | None
    model_config = ConfigDict(from_attributes=True)

class SensorReadingRead(BaseModel):
    id: uuid.UUID
    event_id: str
    sensor_id: uuid.UUID
    recorded_at: datetime
    value: float
    unit: str
    source: str
    ingested_at: datetime
    model_config = ConfigDict(from_attributes=True)

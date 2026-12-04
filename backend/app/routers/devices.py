import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from pwdlib import PasswordHash
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.audit import record_audit
from app.config import settings
from app.database import get_db
from app.models import DeviceCredential, Equipment, Sensor, User
from app.routers.auth import require_factory_admin

router = APIRouter(tags=["device provisioning"])
password_hash = PasswordHash.recommended()


class DeviceCreate(BaseModel):
    sensor_id: uuid.UUID


def _new_secret() -> str:
    return secrets.token_urlsafe(32)


def _new_signing_keypair() -> tuple[str, str]:
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    return private_pem, public_pem


def _device_response(device: DeviceCredential) -> dict:
    return {
        "device_id": str(device.id),
        "factory_id": str(device.factory_id),
        "sensor_id": str(device.sensor_id),
        "device_code": device.device_code,
        "is_active": device.is_active,
        "created_at": device.created_at,
        "rotated_at": device.rotated_at,
        "revoked_at": device.revoked_at,
        "last_seen_at": device.last_seen_at,
        "has_signing_key": bool(device.public_key_pem),
        "expires_at": device.expires_at,
    }


@router.post("/devices", status_code=201)
def provision_device(
    payload: DeviceCreate,
    admin: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    sensor_record = db.execute(
        select(Sensor, Equipment.factory_id)
        .join(Equipment, Sensor.equipment_id == Equipment.id)
        .where(Sensor.id == payload.sensor_id, Equipment.factory_id == admin.factory_id)
    ).one_or_none()
    if sensor_record is None:
        raise HTTPException(status_code=404, detail="Sensor not found in this factory.")
    sensor, factory_id = sensor_record
    if db.scalar(select(DeviceCredential).where(DeviceCredential.sensor_id == sensor.id)):
        raise HTTPException(status_code=409, detail="A device credential is already registered for this sensor.")
    secret = _new_secret()
    private_key_pem, public_key_pem = _new_signing_keypair()
    device = DeviceCredential(
        factory_id=factory_id,
        sensor_id=sensor.id,
        device_code=sensor.sensor_code,
        password_hash=password_hash.hash(secret),
        public_key_pem=public_key_pem,
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.device_credential_ttl_days),
    )
    db.add(device)
    db.flush()
    record_audit(
        db, factory_id=admin.factory_id, actor_user_id=admin.id,
        action="device.provisioned", resource_type="device", resource_id=str(device.id),
        details={"device_code": device.device_code, "sensor_id": str(sensor.id)},
    )
    db.commit()
    db.refresh(device)
    response = _device_response(device)
    response["one_time_password"] = secret
    response["broker_username"] = device.device_code
    response["device_private_key_pem"] = private_key_pem
    response["signature_algorithm"] = "Ed25519"
    return response


@router.get("/devices")
def list_devices(
    admin: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    devices = db.scalars(
        select(DeviceCredential).where(DeviceCredential.factory_id == admin.factory_id)
        .order_by(DeviceCredential.created_at.desc())
    ).all()
    return [_device_response(device) for device in devices]


@router.post("/devices/{device_id}/rotate")
def rotate_device_secret(
    device_id: uuid.UUID,
    admin: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    device = db.scalar(
        select(DeviceCredential).where(
            DeviceCredential.id == device_id,
            DeviceCredential.factory_id == admin.factory_id,
        )
    )
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found.")
    secret = _new_secret()
    private_key_pem, public_key_pem = _new_signing_keypair()
    device.password_hash = password_hash.hash(secret)
    device.public_key_pem = public_key_pem
    device.rotated_at = datetime.now(timezone.utc)
    device.expires_at = datetime.now(timezone.utc) + timedelta(days=settings.device_credential_ttl_days)
    device.is_active = True
    device.revoked_at = None
    record_audit(
        db, factory_id=admin.factory_id, actor_user_id=admin.id,
        action="device.secret_rotated", resource_type="device", resource_id=str(device.id),
        details={"device_code": device.device_code},
    )
    db.commit()
    return {
        "device_id": str(device.id),
        "broker_username": device.device_code,
        "one_time_password": secret,
        "device_private_key_pem": private_key_pem,
        "signature_algorithm": "Ed25519",
    }


@router.delete("/devices/{device_id}", status_code=204)
def revoke_device(
    device_id: uuid.UUID,
    admin: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    device = db.scalar(
        select(DeviceCredential).where(
            DeviceCredential.id == device_id,
            DeviceCredential.factory_id == admin.factory_id,
        )
    )
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found.")
    device.is_active = False
    device.revoked_at = datetime.now(timezone.utc)
    record_audit(
        db, factory_id=admin.factory_id, actor_user_id=admin.id,
        action="device.revoked", resource_type="device", resource_id=str(device.id),
        details={"device_code": device.device_code},
    )
    db.commit()

import re
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.audit import record_audit
from app.models import Factory, User

router = APIRouter(prefix="/auth", tags=["authentication"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token")
password_hash = PasswordHash.recommended()
ROLES = {"factory_admin", "maintenance_engineer", "technician"}


class RegisterRequest(BaseModel):
    factory_name: str = Field(min_length=2, max_length=160)
    full_name: str = Field(min_length=2, max_length=160)
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=12, max_length=128)


class UserCreateRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=12, max_length=128)
    role: str


def _token(user: User) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "sub": str(user.id),
        "factory_id": str(user.factory_id),
        "role": user.role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def _validate_email(email: str) -> str:
    normalized = email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized):
        raise HTTPException(status_code=422, detail="A valid email address is required.")
    return normalized


def _slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:75] or "factory"
    return f"{base}-{uuid.uuid4().hex[:8]}"


@router.post("/register", status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    email = _validate_email(payload.email)
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    factory = Factory(name=payload.factory_name.strip(), slug=_slug(payload.factory_name))
    db.add(factory)
    db.flush()
    user = User(
        factory_id=factory.id,
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=password_hash.hash(payload.password),
        role="factory_admin",
    )
    db.add(user)
    db.flush()
    record_audit(db, factory_id=factory.id, actor_user_id=user.id, action="factory.registered", resource_type="factory", resource_id=str(factory.id), details={"factory_name": factory.name, "admin_email": user.email})
    db.commit()
    db.refresh(user)
    return {
        "access_token": _token(user),
        "token_type": "bearer",
        "role": user.role,
        "factory_id": str(factory.id),
        "user_id": str(user.id),
    }


@router.post("/token")
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    email = form.username.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.is_active or not password_hash.verify(form.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return {
        "access_token": _token(user),
        "token_type": "bearer",
        "role": user.role,
        "factory_id": str(user.factory_id),
        "user_id": str(user.id),
    }


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    unauthorized = HTTPException(
        status_code=401,
        detail="Invalid or expired access token.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        user_id = uuid.UUID(payload["sub"])
        factory_id = uuid.UUID(payload["factory_id"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        raise unauthorized
    user = db.get(User, user_id)
    factory = db.get(Factory, factory_id)
    if not user or not user.is_active or user.factory_id != factory_id or not factory or not factory.is_active:
        raise unauthorized
    return user


def require_knowledge_editor(user: User = Depends(get_current_user)) -> User:
    if user.role not in {"factory_admin", "maintenance_engineer"}:
        raise HTTPException(status_code=403, detail="Maintenance engineer or factory administrator role required.")
    return user


def require_factory_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "factory_admin":
        raise HTTPException(status_code=403, detail="Factory administrator role required.")
    return user


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {
        "user_id": str(user.id),
        "factory_id": str(user.factory_id),
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
    }



@router.get("/users")
def list_factory_users(
    admin: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    """List active users in the administrator's factory; never expose credential fields."""
    users = db.scalars(
        select(User)
        .where(User.factory_id == admin.factory_id)
        .order_by(User.full_name, User.email)
    ).all()
    return [
        {
            "user_id": str(user.id),
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
            "is_active": user.is_active,
        }
        for user in users
    ]

@router.post("/users", status_code=201)
def create_factory_user(
    payload: UserCreateRequest,
    admin: User = Depends(require_factory_admin),
    db: Session = Depends(get_db),
):
    email = _validate_email(payload.email)
    if payload.role not in {"maintenance_engineer", "technician"}:
        raise HTTPException(status_code=422, detail="Role must be maintenance_engineer or technician.")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    user = User(
        factory_id=admin.factory_id,
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=password_hash.hash(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.flush()
    record_audit(db, factory_id=admin.factory_id, actor_user_id=admin.id, action="user.created", resource_type="user", resource_id=str(user.id), details={"email": user.email, "role": user.role})
    db.commit()
    db.refresh(user)
    return {
        "user_id": str(user.id),
        "email": user.email,
        "role": user.role,
        "factory_id": str(user.factory_id),
    }

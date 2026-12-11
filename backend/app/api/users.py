import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.deps import admin_only, supervisor_or_admin
from app.core.security import hash_password
from app.db.enums import ActorType, Role
from app.db.models import Tenant, User
from app.db.session import get_db
from app.schemas.auth import TenantOut, UserCreate, UserOut, UserUpdate

router = APIRouter(tags=["users"])


@router.get("/users", response_model=list[UserOut])
def list_users(
    _: User = Depends(supervisor_or_admin), db: Session = Depends(get_db)
) -> list[User]:
    return list(db.scalars(select(User).order_by(User.full_name)))


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreate, admin: User = Depends(admin_only), db: Session = Depends(get_db)
) -> User:
    exists = db.scalar(select(User.id).where(func.lower(User.email) == body.email.lower()))
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "A user with this email already exists")
    user = User(
        email=body.email.lower(),
        full_name=body.full_name,
        password_hash=hash_password(body.password),
        role=body.role,
        team=body.team,
        preferred_locale=body.preferred_locale,
    )
    db.add(user)
    db.flush()
    audit.record(
        db, event="user.created", entity_type="user", entity_id=user.id,
        actor_type=ActorType.user, actor_user_id=admin.id,
        payload={"email": user.email, "role": user.role.value},
    )
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserUpdate, admin: User = Depends(admin_only),
                db: Session = Depends(get_db)) -> User:
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    changes = body.model_dump(exclude_unset=True)
    if user.id == admin.id and (changes.get("is_active") is False
                                or changes.get("role", Role.admin) != Role.admin):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "You cannot remove your own admin access")
    for field in ("full_name", "role", "team", "is_active"):
        if field in changes and (changes[field] is not None or field == "team"):
            setattr(user, field, changes[field])
    if changes.get("password"):
        user.password_hash = hash_password(changes["password"])
    db.flush()
    active_admins = db.scalar(select(func.count()).select_from(User).where(
        User.role == Role.admin, User.is_active.is_(True)))
    if not active_admins:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A workspace needs at least one admin")
    audit.record(db, event="user.updated", entity_type="user", entity_id=user.id,
                 actor_type=ActorType.user, actor_user_id=admin.id,
                 payload={"changed": sorted(k for k in changes if k != "password")
                          + (["password"] if changes.get("password") else [])})
    db.commit()
    return user


@router.get("/tenant", response_model=TenantOut)
def current_tenant(user: User = Depends(supervisor_or_admin), db: Session = Depends(get_db)):
    return db.get(Tenant, user.tenant_id)

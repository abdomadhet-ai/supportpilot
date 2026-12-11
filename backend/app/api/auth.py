from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.deps import any_staff
from app.core.security import create_access_token, hash_password, verify_password
from app.db.enums import ActorType
from app.db.models import Tenant, User
from app.db.session import get_db
from app.db.tenancy import set_tenant
from app.schemas.auth import LoginRequest, TokenResponse, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

# Compared against when the user does not exist, so timing does not reveal valid emails.
_DUMMY_HASH = hash_password("not-a-real-password")


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    tenant = db.scalar(select(Tenant).where(Tenant.slug == body.tenant))
    user = None
    if tenant is not None:
        set_tenant(db, tenant.id)
        user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))

    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not (user and ok and user.is_active):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")

    audit.record(
        db, event="user.login", entity_type="user", entity_id=user.id,
        actor_type=ActorType.user, actor_user_id=user.id,
    )
    db.commit()
    return TokenResponse(access_token=create_access_token(user.id, user.tenant_id, user.role))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(any_staff)) -> User:
    return user

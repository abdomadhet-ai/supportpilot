from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.deps import any_staff
from app.core.ratelimit import RateLimiter, get_rate_limiter
from app.core.security import create_access_token, hash_password, verify_password
from app.db.enums import ActorType
from app.db.models import Tenant, User
from app.db.session import get_db
from app.db.tenancy import set_tenant
from app.schemas.auth import LoginRequest, TokenResponse, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

# Compared against when the user does not exist, so timing does not reveal valid emails.
_DUMMY_HASH = hash_password("not-a-real-password")


LOGIN_IP_LIMIT = (30, 60)              # attempts per IP per minute
LOGIN_ACCOUNT_LIMIT = (10, 15 * 60)    # attempts per tenant+email per 15 minutes


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db),
          limiter: RateLimiter = Depends(get_rate_limiter)) -> TokenResponse:
    ip = request.client.host if request.client else "unknown"
    account = f"login:{body.tenant.lower()}:{body.email.lower()}"
    if not (limiter.allow(f"login-ip:{ip}", *LOGIN_IP_LIMIT)
            and limiter.allow(account, *LOGIN_ACCOUNT_LIMIT)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Too many sign-in attempts. Try again later.")
    tenant = db.scalar(select(Tenant).where(Tenant.slug == body.tenant))
    user = None
    if tenant is not None:
        set_tenant(db, tenant.id)
        user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))

    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not (user and ok and user.is_active):
        if tenant is not None:
            # No password or email in the log: only that a sign-in failed, and from where.
            audit.record(db, event="user.login_failed", entity_type="user",
                         entity_id=user.id if user else None, actor_type=ActorType.system,
                         payload={"ip": ip, "known_user": user is not None})
            db.commit()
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

"""Tenant settings: thresholds and rules, action policies, SLA policies (admin edits)."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.deps import admin_only, supervisor_or_admin
from app.core.tenant_settings import TenantSettings, load
from app.db.enums import ActorType, CustomerTier, PolicyMode, Priority
from app.db.models import ActionPolicy, SLAPolicy, Tenant, User
from app.db.session import get_db
from app.tools.registry import TOOLS

router = APIRouter(prefix="/settings", tags=["settings"])


class PolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    tool: str
    mode: PolicyMode
    limits: dict


class PolicyIn(BaseModel):
    mode: PolicyMode
    limits: dict = Field(default_factory=dict)


class SLAOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    customer_tier: CustomerTier
    priority: Priority
    first_response_minutes: int
    resolution_minutes: int


class SLAIn(BaseModel):
    customer_tier: CustomerTier
    priority: Priority
    first_response_minutes: int = Field(ge=1, le=60 * 24 * 30)
    resolution_minutes: int = Field(ge=1, le=60 * 24 * 90)


ALLOWED_LIMITS = {"forbidden_above", "max_auto_amount", "requires_identity_check",
                  "requires_customer_confirmation", "approver_roles"}


@router.get("", response_model=TenantSettings)
def get_settings_(user: User = Depends(supervisor_or_admin), db: Session = Depends(get_db)):
    return load(db.get(Tenant, user.tenant_id).settings)


@router.put("", response_model=TenantSettings)
def put_settings(body: TenantSettings, user: User = Depends(admin_only),
                 db: Session = Depends(get_db)):
    tenant = db.get(Tenant, user.tenant_id)
    before = tenant.settings
    tenant.settings = body.model_dump(mode="json")
    audit.record(db, event="settings.updated", entity_type="tenant", entity_id=tenant.id,
                 actor_type=ActorType.user, actor_user_id=user.id,
                 payload={"before": before, "after": tenant.settings})
    db.commit()
    return body


@router.get("/action-policies", response_model=list[PolicyOut])
def list_policies(_: User = Depends(supervisor_or_admin), db: Session = Depends(get_db)):
    rows = {p.tool: p for p in db.scalars(select(ActionPolicy))}
    return [PolicyOut.model_validate(rows[name]) if name in rows else
            PolicyOut(tool=name, mode=t.default_mode, limits={}) for name, t in TOOLS.items()]


@router.put("/action-policies/{tool}", response_model=PolicyOut)
def put_policy(tool: str, body: PolicyIn, user: User = Depends(admin_only),
               db: Session = Depends(get_db)):
    if tool not in TOOLS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown tool")
    unknown = set(body.limits) - ALLOWED_LIMITS
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"Unknown limits: {', '.join(sorted(unknown))}")
    row = db.scalar(select(ActionPolicy).where(ActionPolicy.tool == tool))
    before = {"mode": row.mode.value, "limits": row.limits} if row else None
    if row is None:
        row = ActionPolicy(tool=tool, mode=body.mode, limits=body.limits)
        db.add(row)
    else:
        row.mode, row.limits = body.mode, body.limits
    db.flush()
    audit.record(db, event="settings.action_policy_updated", entity_type="action_policy",
                 entity_id=row.id, actor_type=ActorType.user, actor_user_id=user.id,
                 payload={"tool": tool, "before": before,
                          "after": {"mode": body.mode.value, "limits": body.limits}})
    db.commit()
    return row


@router.get("/sla", response_model=list[SLAOut])
def list_sla(_: User = Depends(supervisor_or_admin), db: Session = Depends(get_db)):
    return list(db.scalars(select(SLAPolicy).order_by(SLAPolicy.customer_tier,
                                                      SLAPolicy.priority)))


@router.put("/sla", response_model=SLAOut)
def put_sla(body: SLAIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    row = db.scalar(select(SLAPolicy).where(SLAPolicy.customer_tier == body.customer_tier,
                                            SLAPolicy.priority == body.priority))
    if row is None:
        row = SLAPolicy(**body.model_dump())
        db.add(row)
    else:
        row.first_response_minutes = body.first_response_minutes
        row.resolution_minutes = body.resolution_minutes
    db.flush()
    audit.record(db, event="settings.sla_updated", entity_type="sla_policy", entity_id=row.id,
                 actor_type=ActorType.user, actor_user_id=user.id,
                 payload=body.model_dump(mode="json"))
    db.commit()
    return row

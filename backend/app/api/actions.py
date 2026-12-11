import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.tickets import ActionOut, get_ticket
from app.core.deps import any_staff
from app.db.enums import ActionStatus
from app.db.models import Action, User
from app.db.session import get_db
from app.tools import executor
from app.tools.registry import TOOLS

router = APIRouter(tags=["actions"])


class ToolInfo(BaseModel):
    name: str
    description: str
    read_only: bool
    default_mode: str
    args_schema: dict


class RunTool(BaseModel):
    tool: str = Field(max_length=100)
    args: dict = Field(default_factory=dict)


class RejectIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


def _get(db: Session, action_id: uuid.UUID) -> Action:
    a = db.scalar(select(Action).where(Action.id == action_id))
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Action not found")
    return a


@router.get("/tools", response_model=list[ToolInfo])
def list_tools(_: User = Depends(any_staff)):
    return [ToolInfo(name=t.name, description=t.description, read_only=t.read_only,
                     default_mode=t.default_mode.value, args_schema=t.args.model_json_schema())
            for t in TOOLS.values()]


@router.get("/actions", response_model=list[ActionOut])
def list_actions(status_: ActionStatus | None = Query(default=None, alias="status"),
                 _: User = Depends(any_staff), db: Session = Depends(get_db)):
    q = select(Action).order_by(Action.created_at.desc()).limit(200)
    if status_:
        q = q.where(Action.status == status_)
    return list(db.scalars(q))


@router.post("/actions/{action_id}/approve", response_model=ActionOut)
def approve(action_id: uuid.UUID, user: User = Depends(any_staff),
            db: Session = Depends(get_db)):
    action = _get(db, action_id)
    try:
        executor.approve(db, action, user)
    except executor.ActionNotAllowed as e:
        db.commit()  # keep the audit entry / forbidden status
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(e)) from None
    db.commit()
    return action


@router.post("/actions/{action_id}/reject", response_model=ActionOut)
def reject(action_id: uuid.UUID, body: RejectIn, user: User = Depends(any_staff),
           db: Session = Depends(get_db)):
    action = _get(db, action_id)
    try:
        executor.reject(db, action, user, body.reason)
    except executor.ActionNotAllowed as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    db.commit()
    return action


@router.post("/tickets/{ticket_id}/actions", response_model=ActionOut,
             status_code=status.HTTP_201_CREATED)
def run_tool(ticket_id: uuid.UUID, body: RunTool, user: User = Depends(any_staff),
             db: Session = Depends(get_db)):
    """An agent runs a tool on this ticket. The policy engine still decides."""
    ticket = get_ticket(db, ticket_id)
    action = executor.human_request(db, ticket, body.tool, body.args, user)
    db.commit()
    return action

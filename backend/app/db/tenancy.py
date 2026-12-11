"""Tenant isolation enforced at the ORM session level.

Set `session.info["tenant_id"]` (done by `app.core.deps`) and then:
- every ORM SELECT / UPDATE / DELETE on a tenant-scoped model gets `tenant_id = :tid` added,
- every new tenant-scoped row gets that tenant_id, and a row for another tenant is refused.

A session with no tenant set (seed scripts, login lookup) is unfiltered on purpose.
"""

import uuid

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.db.base import TenantScopedMixin

TENANT_KEY = "tenant_id"


class CrossTenantWriteError(RuntimeError):
    pass


def set_tenant(session: Session, tenant_id: uuid.UUID) -> None:
    session.info[TENANT_KEY] = tenant_id


@event.listens_for(Session, "do_orm_execute")
def _filter_by_tenant(state: ORMExecuteState) -> None:
    tenant_id = state.session.info.get(TENANT_KEY)
    if tenant_id is None:
        return
    if not (state.is_select or state.is_update or state.is_delete):
        return
    if state.execution_options.get("skip_tenant_filter", False):
        return
    state.statement = state.statement.options(
        with_loader_criteria(
            TenantScopedMixin,
            lambda cls: cls.tenant_id == tenant_id,
            include_aliases=True,
        )
    )


@event.listens_for(Session, "before_flush")
def _stamp_and_check_tenant(session: Session, flush_context, instances) -> None:
    tenant_id = session.info.get(TENANT_KEY)
    if tenant_id is None:
        return
    for obj in list(session.new) + list(session.dirty):
        if not isinstance(obj, TenantScopedMixin):
            continue
        if obj.tenant_id is None:
            obj.tenant_id = tenant_id
        elif obj.tenant_id != tenant_id:
            raise CrossTenantWriteError(
                f"{type(obj).__name__} belongs to another tenant; refusing to write it"
            )

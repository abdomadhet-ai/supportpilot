import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.db.enums import Role

# Light check on purpose: EmailStr rejects reserved domains such as .test used in demo data.
Email = Annotated[str, Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]


class LoginRequest(BaseModel):
    tenant: str = Field(min_length=1, max_length=64, description="Tenant slug, e.g. 'demo'")
    email: Email
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    full_name: str
    role: Role
    team: str | None
    preferred_locale: str
    is_active: bool


class UserCreate(BaseModel):
    email: Email
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=10, max_length=200)
    role: Role = Role.agent
    team: str | None = Field(default=None, max_length=64)
    preferred_locale: str = Field(default="ar", pattern="^(ar|en)$")


class TenantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    settings: dict


Slug = Annotated[str, Field(min_length=3, max_length=32,
                            pattern=r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$",
                            description="Workspace id used to sign in, e.g. 'my-store'")]


class SignupRequest(BaseModel):
    company_name: str = Field(min_length=2, max_length=200)
    workspace: Slug
    full_name: str = Field(min_length=1, max_length=200)
    email: Email
    password: str = Field(min_length=10, max_length=200)
    preferred_locale: str = Field(default="ar", pattern="^(ar|en)$")


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    role: Role | None = None
    team: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=10, max_length=200)

"""Identity seam for S2-IAM.

S2-IAM is a separate ticket; until it lands, the service trusts a small set of
headers filled in by the gateway (AUTH_MODE=stub). The production adapter only
has to replace current_principal(); every downstream check reads Principal only.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import Depends, Header

from app.config import get_settings
from app.services.errors import NotAuthenticated

# Roles of the membership-space platform that this ticket cares about.
ROLE_GROUP_EXEC = "group_exec"  # 集团管理层 - whole group
ROLE_PLATFORM_ADMIN = "platform_admin"  # 平台管理员 - whole group
ROLE_SITE_MANAGER = "site_manager"  # 会所负责人 - own site
ROLE_OPS_SUPERVISOR = "ops_supervisor"  # 运营主管 - own site
ROLE_OPS_SPECIALIST = "ops_specialist"  # 运营专员 - no dashboard scope
ROLE_DATA_ANALYST = "data_analyst"  # 数据分析岗 - publishes definitions

GROUP_ROLES = (ROLE_GROUP_EXEC, ROLE_PLATFORM_ADMIN)
SITE_ROLES = (ROLE_SITE_MANAGER, ROLE_OPS_SUPERVISOR)
DASH_ROLES = GROUP_ROLES + SITE_ROLES


@dataclass(frozen=True)
class Principal:
    id: uuid.UUID
    role: str
    org_id: uuid.UUID
    site_id: uuid.UUID | None
    display_name: str = ""


def _uuid_or_none(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


async def current_principal(
    x_user_id: str | None = Header(default=None, alias="X-Debug-User-Id"),
    x_role: str | None = Header(default=None, alias="X-Debug-Role"),
    x_org_id: str | None = Header(default=None, alias="X-Debug-Org-Id"),
    x_site_id: str | None = Header(default=None, alias="X-Debug-Site-Id"),
    x_user_name: str | None = Header(default=None, alias="X-Debug-User-Name"),
) -> Principal:
    if not x_user_id:
        raise NotAuthenticated("authentication is required before any scope check")
    role = x_role or ROLE_OPS_SPECIALIST
    org_id = _uuid_or_none(x_org_id) or get_settings().default_org_id
    return Principal(
        id=_uuid_or_none(x_user_id) or uuid.uuid4(),
        role=role,
        org_id=org_id,
        site_id=_uuid_or_none(x_site_id),
        display_name=x_user_name or "",
    )


PrincipalDep = Depends(current_principal)

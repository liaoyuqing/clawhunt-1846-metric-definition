"""require_dash_scope: the single place that decides how far a caller may see.

group_exec / platform_admin  -> whole group (org_id only)
site_manager / ops_supervisor -> own site only (org_id + site_id)
every other role             -> 403 DASH_SCOPE_FORBIDDEN
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Depends

from app.deps.identity import GROUP_ROLES, SITE_ROLES, Principal, current_principal
from app.services.errors import ScopeForbidden


@dataclass(frozen=True)
class DashScope:
    principal: Principal
    kind: str  # "group" | "site"
    org_id: Any
    site_id: Any | None

    def as_filter(self) -> dict[str, Any]:
        """Query filter injected into every fact lookup."""
        if self.kind == "site":
            return {"org_id": self.org_id, "site_id": self.site_id}
        return {"org_id": self.org_id}

    def as_cache_part(self) -> dict[str, Any]:
        """JSON-safe description of the scope, hashed into the cache key."""
        return {
            "kind": self.kind,
            "org_id": str(self.org_id),
            "site_id": str(self.site_id) if self.site_id else None,
        }

    def describe(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "org_id": str(self.org_id),
            "site_id": str(self.site_id) if self.site_id else None,
            "role": self.principal.role,
        }


def build_scope(principal: Principal) -> DashScope:
    if principal.role in GROUP_ROLES:
        return DashScope(principal=principal, kind="group", org_id=principal.org_id, site_id=None)
    if principal.role in SITE_ROLES:
        if principal.site_id is None:
            raise ScopeForbidden("site-scoped roles must carry a site")
        return DashScope(principal=principal, kind="site", org_id=principal.org_id, site_id=principal.site_id)
    raise ScopeForbidden(
        "this role has no dashboard data scope",
        extra={"role": principal.role, "allowed_roles": list(GROUP_ROLES + SITE_ROLES)},
    )


async def require_dash_scope(principal: Principal = Depends(current_principal)) -> DashScope:
    return build_scope(principal)


DashScopeDep = Depends(require_dash_scope)

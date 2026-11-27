from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from pydantic import BaseModel, Field


class MetricCreateRequest(BaseModel):
    code: str = Field(min_length=3, max_length=120, pattern=r"^[a-z][a-z0-9_]*\.[a-z0-9_.]+$")
    name: str = Field(min_length=1, max_length=200)
    layer: str = Field(min_length=1, max_length=32)
    definition: str = Field(min_length=1)
    numerator: str = ""
    denominator: str = ""
    filters: dict[str, Any] = Field(default_factory=dict)
    grain: str = "day"
    dimensions: list[str] = Field(default_factory=list)
    unit: str = "个"
    calc_ref: str
    owner_role: str = "data_analyst"
    effective_from: date | None = None
    change_note: str = ""
    org_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None


class MetricUpdateRequest(BaseModel):
    name: str | None = None
    layer: str | None = None
    definition: str | None = None
    numerator: str | None = None
    denominator: str | None = None
    filters: dict[str, Any] | None = None
    grain: str | None = None
    dimensions: list[str] | None = None
    unit: str | None = None
    calc_ref: str | None = None
    owner_role: str | None = None
    effective_from: date | None = None
    change_note: str | None = None

    def provided(self) -> dict[str, Any]:
        return dict(self.model_dump(exclude_unset=True))


class PublishRequest(BaseModel):
    version: int | None = None
    note: str = ""

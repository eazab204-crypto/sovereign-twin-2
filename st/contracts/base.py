"""Shared contract model behaviour."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict

from .canonical import canonical_json


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc)


#: A timezone-aware datetime, normalised to UTC on validation.
UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]


class ContractModel(BaseModel):
    """Base class for every contract.

    ``frozen`` makes a validated contract immutable, which is what lets a
    receipt or an event be handed around without a caller quietly editing it.
    ``extra="forbid"`` is a security property, not tidiness: a model cannot add
    an ``approved: true`` field to a request and have it survive validation.
    """

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        str_strip_whitespace=True,
        validate_default=True,
    )

    def to_json_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def to_canonical_json(self) -> str:
        return canonical_json(self.to_json_dict())

    @classmethod
    def from_json_dict(cls, data: dict[str, Any]):
        return cls.model_validate(data)

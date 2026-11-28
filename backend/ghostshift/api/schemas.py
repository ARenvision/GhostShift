"""Request models. All forbid extra fields and carry no scenario, volume, or range
field (Requirements 1.11, 9.15; design DDR on testkit isolation)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ghostshift.services.plans import MAX_WINDOW, MIN_WINDOW

Basis = Literal["neural", "baseline", "entered"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreatePlanRequest(_Request):
    window_length: StrictInt = Field(ge=MIN_WINDOW, le=MAX_WINDOW)
    basis: Basis
    # Needed only for basis "entered": one value per outcome.
    target_values: dict[str, float] | None = None


class PlaybackRequest(_Request):
    """Presentation speed only; matches ``ghostshift.services.clock.SPEEDS``."""

    speed: Literal[1, 2, 4, 8, 16, 60, 120, 250, 500]


class PlanChangeRequest(_Request):
    basis: Basis | None = None
    target_values: dict[str, float] | None = None


class RestoreRequest(_Request):
    """Workspace restore (DDR-18): the archive to restore; its name is validated by the service."""

    archive_id: str = Field(min_length=1, max_length=80)

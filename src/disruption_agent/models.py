"""
Domain models for disruption rerouting.

Every row loaded from the data files is validated by one of these Pydantic models, so the rest of
the code can trust its types (dates are ``date``, money is ``Decimal``) instead of re-checking
strings everywhere. The output models (``Route``, ``Option``, ``OptionComparison``) are what the
routing and planning code returns and what the tools hand to the agent as JSON.
All data is synthetic: customers and orders are invented.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    """Round a USD amount to cents, half up (the rule people expect on an invoice)."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


class Record(BaseModel):
    """Base for loaded records: immutable, and unknown CSV columns are rejected."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Config(Record):
    """Run settings from ``config.json``; ``today`` is fixed so results are reproducible."""

    company: str
    today: date


class LocationKind(StrEnum):
    """What kind of place a network node is."""

    FACTORY = "factory"
    PORT = "port"
    AIRPORT = "airport"
    DC = "dc"  # distribution center


class Mode(StrEnum):
    """Transport mode of a lane."""

    TRUCK = "truck"
    OCEAN = "ocean"
    AIR = "air"
    RAIL = "rail"


class DisruptionKind(StrEnum):
    """Types of disruption the planner tracks."""

    PORT_CLOSURE = "port_closure"
    LABOR_STRIKE = "labor_strike"
    STORM = "storm"


class Location(Record):
    """A node of the network: factory, port, airport or distribution center."""

    location_id: str = Field(pattern=r"^[A-Z]{3}-[A-Z]+$")
    name: str
    kind: LocationKind


class Lane(Record):
    """A directed edge of the network: one way to move goods from one location to another."""

    lane_id: str = Field(pattern=r"^L\d{2}$")
    from_id: str
    to_id: str
    mode: Mode
    transit_days: float = Field(gt=0)
    cost_per_kg_usd: Decimal = Field(ge=0)  # Decimal, not float: money must not drift


class Order(Record):
    """A customer order and the route it was planned to take."""

    order_id: str = Field(pattern=r"^SO-\d{4}$")
    customer: str
    origin_id: str
    destination_id: str
    weight_kg: Decimal = Field(gt=0)
    ship_date: date  # planned departure from the origin
    due_date: date
    planned_route: tuple[str, ...] = Field(min_length=2)
    late_penalty_per_day_usd: Decimal = Field(ge=0)
    status: Literal["open", "delivered"]

    @field_validator("planned_route", mode="before")
    @classmethod
    def _split_route(cls, value: object) -> object:
        """The CSV stores the route as ``"A;B;C"``; convert it to ``("A", "B", "C")``."""
        if isinstance(value, str):
            return tuple(part.strip().upper() for part in value.split(";") if part.strip())
        return value

    @model_validator(mode="after")
    def _route_matches_endpoints(self) -> Self:
        """A planned route that does not connect the order's endpoints is a data error."""
        if self.planned_route[0] != self.origin_id or self.planned_route[-1] != self.destination_id:
            raise ValueError("planned_route must start at origin_id and end at destination_id")
        return self


class Disruption(Record):
    """An event that blocks one location or one lane for a date range (both ends inclusive)."""

    disruption_id: str = Field(pattern=r"^DSR-\d{2}$")
    kind: DisruptionKind
    location_id: str | None = None  # set for a location disruption ...
    lane_id: str | None = None  # ... or for a lane disruption, never both
    start_date: date
    end_date: date
    description: str

    @model_validator(mode="after")
    def _check(self) -> Self:
        """Reject rows that block nothing, block two things, or end before they start."""
        if (self.location_id is None) == (self.lane_id is None):
            raise ValueError("set exactly one of location_id or lane_id")
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        return self

    @property
    def target(self) -> str:
        """The blocked location id or lane id."""
        return self.location_id or self.lane_id or ""

    def is_active(self, day: date) -> bool:
        """True when ``day`` falls inside the disruption (start and end are inclusive)."""
        return self.start_date <= day <= self.end_date


class Route(BaseModel):
    """A path through the network with its total transit time and transport cost."""

    stops: tuple[str, ...]
    lane_ids: tuple[str, ...]
    modes: tuple[Mode, ...]
    transit_days: float
    cost_per_kg_usd: Decimal  # sum of the lane rates
    weight_kg: Decimal
    transport_cost_usd: Decimal  # cost_per_kg_usd x weight_kg, rounded to cents


class OptionName(StrEnum):
    """The choices a planner compares for an affected order."""

    WAIT = "wait"
    REROUTE_FASTEST = "reroute_fastest"
    REROUTE_CHEAPEST = "reroute_cheapest"


class Option(BaseModel):
    """One way to deliver an affected order, with its dates and full cost."""

    name: OptionName
    route: Route
    departure_date: date
    arrival_date: date
    days_late: int = Field(ge=0)
    transport_cost_usd: Decimal
    late_penalty_usd: Decimal
    total_cost_usd: Decimal
    arithmetic: str  # the calculation in words, so the agent can explain it


class AffectedOrder(BaseModel):
    """An open order whose planned route crosses an active disruption."""

    order_id: str
    customer: str
    planned_route: tuple[str, ...]
    disruption_ids: list[str]
    blocked_points: list[str]  # the blocked location ids and lane ids on the route


class OptionComparison(BaseModel):
    """Wait versus reroute for one order, and the recommended option."""

    order_id: str
    customer: str
    weight_kg: Decimal
    due_date: date
    disruptions: list[str]  # one readable line per blocking disruption
    options: list[Option]
    recommended: OptionName
    reason: str

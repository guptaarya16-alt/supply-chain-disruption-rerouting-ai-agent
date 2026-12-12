"""Shared pytest fixtures and small builders for hand-made networks."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from disruption_agent.data import DisruptionStore, load_store
from disruption_agent.models import Lane, Mode

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
TODAY = date(2026, 12, 14)  # same fixed date as data/config.json


@pytest.fixture(scope="session")
def sample_store() -> DisruptionStore:
    """The synthetic sample data shipped in data/ (read-only, so one copy is shared)."""
    return load_store(DATA_DIR)


def make_lane(
    lane_id: str, from_id: str, to_id: str, days: float, cost: str, mode: Mode = Mode.TRUCK
) -> Lane:
    """A lane for hand-made test graphs; ``cost`` is USD per kg as a string (exact Decimal)."""
    return Lane(
        lane_id=lane_id,
        from_id=from_id,
        to_id=to_id,
        mode=mode,
        transit_days=days,
        cost_per_kg_usd=Decimal(cost),
    )

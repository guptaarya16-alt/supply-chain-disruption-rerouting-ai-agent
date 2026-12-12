"""
Loads the synthetic data files into validated, in-memory objects.

``DisruptionStore`` is a tiny in-memory repository. The rest of the code asks it for orders,
locations or the network instead of reading files, so the storage could become a database later
without changing the routing, planning, tools or agent.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from functools import cached_property
from itertools import pairwise
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from .models import Config, Disruption, Lane, Location, Order
from .network import Network

ModelT = TypeVar("ModelT", bound=BaseModel)


def read_csv(path: Path, model: type[ModelT]) -> list[ModelT]:
    """Read a CSV file into validated models.

    Blank cells become ``None`` so optional fields work naturally.

    Raises:
        ValueError: a row fails validation; the message names the file and row number.
    """
    records: list[ModelT] = []
    with path.open(newline="", encoding="utf-8") as handle:
        # Row 1 is the header, so the first data row is row 2 - matching what a spreadsheet shows.
        for row_number, row in enumerate(csv.DictReader(handle), start=2):
            cleaned = {key: (value.strip() or None) for key, value in row.items()}
            try:
                records.append(model.model_validate(cleaned))
            except ValidationError as exc:
                raise ValueError(f"{path.name} row {row_number}: {exc}") from exc
    return records


@dataclass
class DisruptionStore:
    """All reference data, orders and disruptions, indexed by id."""

    config: Config
    locations: dict[str, Location]
    lanes: dict[str, Lane]
    orders: dict[str, Order]  # keeps file order
    disruptions: dict[str, Disruption]

    def order(self, order_id: str) -> Order:
        """Return one order.

        Raises:
            LookupError: unknown order id (reported back to the agent, not a crash).
        """
        order = self.orders.get(order_id.upper())
        if order is None:
            raise LookupError(f"Order {order_id} was not found.")
        return order

    @cached_property
    def network(self) -> Network:
        """The graph, built once; the store is read-only, so the cache never goes stale."""
        return Network(self.locations, self.lanes.values())

    def check_references(self) -> None:
        """Fail fast when one file points at an id that another file does not define.

        Raises:
            ValueError: an unknown location or lane, or a planned route with a missing lane.
        """
        network = self.network  # building it already checks every lane's locations
        for order in self.orders.values():
            for a, b in pairwise(order.planned_route):
                try:
                    network.lane(a, b)
                except LookupError as exc:
                    raise ValueError(f"Order {order.order_id}: {exc}") from exc
        for d in self.disruptions.values():
            known = self.locations if d.location_id else self.lanes
            if d.target not in known:
                raise ValueError(f"Disruption {d.disruption_id} targets unknown {d.target}.")


def load_store(data_dir: Path) -> DisruptionStore:
    """Load ``config.json`` and every CSV file in ``data_dir`` into a checked store."""
    config_path = data_dir / "config.json"
    config = Config.model_validate(json.loads(config_path.read_text(encoding="utf-8")))
    store = DisruptionStore(
        config=config,
        locations={x.location_id: x for x in read_csv(data_dir / "locations.csv", Location)},
        lanes={x.lane_id: x for x in read_csv(data_dir / "lanes.csv", Lane)},
        orders={x.order_id: x for x in read_csv(data_dir / "orders.csv", Order)},
        disruptions={
            x.disruption_id: x for x in read_csv(data_dir / "disruptions.csv", Disruption)
        },
    )
    store.check_references()
    return store

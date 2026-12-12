"""
The transport network and shortest-path routing (Dijkstra's algorithm).

The network is a directed graph: locations are nodes and lanes are edges. Each lane has two
weights - transit days and cost per kg - so the same search answers "fastest route" and "cheapest
route". Active disruptions remove nodes (a closed port) or edges (a storm on one sailing lane)
from the search.

This module knows nothing about orders or the agent; ``planning.py`` builds on it, and the tools
call both. Only the standard library is used (``heapq`` for the priority queue).
"""

from __future__ import annotations

import heapq
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from .models import Disruption, Lane, Route, money

Weight = Literal["time", "cost"]
ZERO = Decimal("0")


def blocked(
    disruptions: Iterable[Disruption], today: date
) -> tuple[frozenset[str], frozenset[str]]:
    """Return ``(blocked location ids, blocked lane ids)`` for disruptions active on ``today``.

    A disruption is active when ``start_date <= today <= end_date`` (both ends inclusive).
    """
    active = [d for d in disruptions if d.is_active(today)]
    locations = frozenset(d.location_id for d in active if d.location_id)
    lanes = frozenset(d.lane_id for d in active if d.lane_id)
    return locations, lanes


def build_route(lanes: Sequence[Lane], weight_kg: Decimal) -> Route:
    """Turn a connected list of lanes into a ``Route`` with totals.

    Transport cost = (sum of the lane rates in USD/kg) x weight, rounded once at the end so that
    rounding errors cannot add up lane by lane.
    """
    if not lanes:
        raise ValueError("A route needs at least one lane.")
    rate = sum((lane.cost_per_kg_usd for lane in lanes), ZERO)
    return Route(
        stops=(lanes[0].from_id, *(lane.to_id for lane in lanes)),
        lane_ids=tuple(lane.lane_id for lane in lanes),
        modes=tuple(lane.mode for lane in lanes),
        transit_days=sum(lane.transit_days for lane in lanes),
        cost_per_kg_usd=rate,
        weight_kg=weight_kg,
        transport_cost_usd=money(rate * weight_kg),
    )


def _edge_weight(lane: Lane, weight: Weight) -> Decimal:
    """The lane's length for the chosen objective.

    Both objectives use ``Decimal`` so equal path lengths compare as exactly equal; with floats,
    0.1 + 0.2 != 0.3 could silently decide a tie.
    """
    return Decimal(str(lane.transit_days)) if weight == "time" else lane.cost_per_kg_usd


class Network:
    """Directed graph of locations and lanes, stored as adjacency lists.

    ``_adjacency[from_id]`` lists the lanes leaving a location: O(V + E) memory, and Dijkstra
    only ever looks at the lanes leaving the node it is expanding.
    """

    def __init__(self, location_ids: Iterable[str], lanes: Iterable[Lane]) -> None:
        """Build the graph.

        Raises:
            ValueError: a lane uses an unknown location, or two lanes join the same pair
                (lane lookup by ``(from_id, to_id)`` must be unambiguous).
        """
        self.location_ids = frozenset(location_ids)
        self._adjacency: dict[str, list[Lane]] = {loc: [] for loc in self.location_ids}
        self._by_pair: dict[tuple[str, str], Lane] = {}
        for lane in lanes:
            for end in (lane.from_id, lane.to_id):
                if end not in self.location_ids:
                    raise ValueError(f"Lane {lane.lane_id} uses unknown location {end}.")
            pair = (lane.from_id, lane.to_id)
            if pair in self._by_pair:
                other = self._by_pair[pair].lane_id
                raise ValueError(f"Lanes {other} and {lane.lane_id} both connect {pair}.")
            self._by_pair[pair] = lane
            self._adjacency[lane.from_id].append(lane)

    def lane(self, from_id: str, to_id: str) -> Lane:
        """Return the lane from ``from_id`` to ``to_id``.

        Raises:
            LookupError: there is no direct lane between the two locations.
        """
        found = self._by_pair.get((from_id, to_id))
        if found is None:
            raise LookupError(f"There is no lane from {from_id} to {to_id}.")
        return found

    def route_through(self, stops: Sequence[str], weight_kg: Decimal) -> Route:
        """Build the route that visits ``stops`` in order (used for an order's planned route)."""
        return build_route([self.lane(a, b) for a, b in pairwise(stops)], weight_kg)

    def shortest_path(
        self,
        origin: str,
        destination: str,
        weight: Weight = "time",
        weight_kg: Decimal = Decimal("1"),
        blocked_locations: frozenset[str] = frozenset(),
        blocked_lanes: frozenset[str] = frozenset(),
    ) -> Route:
        """Find the fastest (``weight="time"``) or cheapest (``weight="cost"``) route.

        Dijkstra's algorithm: repeatedly settle the unsettled node with the smallest known
        distance (popped from a min-heap), then relax the lanes leaving it. All lane weights are
        >= 0, so a settled node's distance is final.

        * Lazy deletion: ``heapq`` cannot lower a key, so an improved distance is pushed as a new
          entry. Older, worse entries stay in the heap and are skipped when popped ("stale").
        * Deterministic ties: each node keeps the label ``(distance, hops, previous stop)`` and
          the smallest label wins. Equal distance -> fewer stops -> alphabetically smaller
          previous stop. The result therefore never depends on the order of lanes in the file.
        * Blocked locations and lanes are skipped. A blocked origin or destination means there
          is no route at all.

        Cost: O((V + E) log V) time - every lane is relaxed at most once and each heap
        operation costs O(log E) = O(log V) - and O(V + E) memory.

        Raises:
            LookupError: unknown or blocked origin/destination, or no route exists.
            ValueError: origin equals destination.
        """
        for location in (origin, destination):
            if location not in self.location_ids:
                raise LookupError(f"Unknown location {location}.")
            if location in blocked_locations:
                raise LookupError(f"No route: {location} is blocked by an active disruption.")
        if origin == destination:
            raise ValueError("Origin and destination are the same location.")

        best: dict[str, tuple[Decimal, int, str]] = {origin: (ZERO, 0, "")}
        arrived_by: dict[str, Lane] = {}  # the lane used to reach each node on its best path
        heap: list[tuple[Decimal, int, str]] = [(ZERO, 0, origin)]
        settled: set[str] = set()
        while heap:
            distance, hops, node = heapq.heappop(heap)
            if node in settled:
                continue  # stale entry: this node was already settled with a better label
            settled.add(node)
            if node == destination:
                break  # the destination's distance is final; nothing left to improve
            for lane in self._adjacency[node]:
                nxt = lane.to_id
                if nxt in settled or nxt in blocked_locations or lane.lane_id in blocked_lanes:
                    continue
                label = (distance + _edge_weight(lane, weight), hops + 1, node)
                if nxt not in best or label < best[nxt]:
                    best[nxt] = label
                    arrived_by[nxt] = lane
                    heapq.heappush(heap, (label[0], label[1], nxt))

        if destination not in settled:
            raise LookupError(
                f"No route from {origin} to {destination} avoids the active disruptions."
            )
        path: list[Lane] = []
        node = destination
        while node != origin:  # walk the predecessor lanes back to the origin
            lane = arrived_by[node]
            path.append(lane)
            node = lane.from_id
        return build_route(path[::-1], weight_kg)

"""Unit tests for the network: Dijkstra on small hand-made graphs, blocking and route totals."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from conftest import TODAY, make_lane

from disruption_agent.data import DisruptionStore
from disruption_agent.models import Disruption, DisruptionKind, Lane
from disruption_agent.network import Network, blocked, build_route


def network(*lanes: Lane) -> Network:
    """A network over every location the lanes mention, plus an isolated node E."""
    ids = {lane.from_id for lane in lanes} | {lane.to_id for lane in lanes} | {"E"}
    return Network(ids, lanes)


# A -> B -> D is fast but expensive; A -> C -> D is slow but cheap.
SQUARE = (
    make_lane("L01", "A", "B", 1, "5.00"),
    make_lane("L02", "B", "D", 1, "5.00"),
    make_lane("L03", "A", "C", 5, "1.00"),
    make_lane("L04", "C", "D", 5, "1.00"),
)


def test_time_and_cost_choose_different_paths() -> None:
    net = network(*SQUARE)
    fastest = net.shortest_path("A", "D", "time")
    cheapest = net.shortest_path("A", "D", "cost")
    assert (fastest.stops, fastest.transit_days) == (("A", "B", "D"), 2)
    assert (cheapest.stops, cheapest.cost_per_kg_usd) == (("A", "C", "D"), Decimal("2.00"))


def test_blocked_location_is_avoided() -> None:
    route = network(*SQUARE).shortest_path("A", "D", "time", blocked_locations=frozenset({"B"}))
    assert route.stops == ("A", "C", "D")


def test_blocked_lane_is_avoided() -> None:
    route = network(*SQUARE).shortest_path("A", "D", "time", blocked_lanes=frozenset({"L02"}))
    assert route.lane_ids == ("L03", "L04")


@pytest.mark.parametrize(
    ("destination", "blocked_locations"),
    [("D", frozenset({"B", "C"})), ("E", frozenset()), ("D", frozenset({"D"}))],
)
def test_unreachable_or_blocked_destination_raises(
    destination: str, blocked_locations: frozenset[str]
) -> None:
    with pytest.raises(LookupError, match="No route"):
        network(*SQUARE).shortest_path("A", destination, blocked_locations=blocked_locations)


def test_blocked_origin_raises() -> None:
    with pytest.raises(LookupError, match="A is blocked"):
        network(*SQUARE).shortest_path("A", "D", blocked_locations=frozenset({"A"}))


def test_unknown_location_and_same_endpoints() -> None:
    net = network(*SQUARE)
    with pytest.raises(LookupError, match="Unknown location Z"):
        net.shortest_path("A", "Z")
    with pytest.raises(ValueError, match="same location"):
        net.shortest_path("A", "A")


def test_stale_heap_entries_are_skipped() -> None:
    # C is first pushed with distance 10 (direct lane), then improved to 2 via B. The stale
    # entry (10, C) is popped before D (distance 22) and must be skipped.
    net = network(
        make_lane("L01", "A", "C", 10, "0"),
        make_lane("L02", "A", "B", 1, "0"),
        make_lane("L03", "B", "C", 1, "0"),
        make_lane("L04", "C", "D", 20, "0"),
    )
    route = net.shortest_path("A", "D", "time")
    assert (route.stops, route.transit_days) == (("A", "B", "C", "D"), 22)


def test_ties_prefer_fewer_stops() -> None:
    net = network(
        make_lane("L01", "A", "B", 1, "0"),
        make_lane("L02", "B", "D", 1, "0"),
        make_lane("L03", "A", "D", 2, "0"),
    )
    assert net.shortest_path("A", "D").stops == ("A", "D")


@pytest.mark.parametrize("reverse", [False, True])
def test_equal_paths_break_ties_by_previous_stop_not_file_order(reverse: bool) -> None:
    lanes = [
        make_lane("L01", "A", "B", 1, "0"),
        make_lane("L02", "B", "D", 1, "0"),
        make_lane("L03", "A", "C", 1, "0"),
        make_lane("L04", "C", "D", 1, "0"),
    ]
    net = network(*(reversed(lanes) if reverse else lanes))
    assert net.shortest_path("A", "D").stops == ("A", "B", "D")


def test_route_cost_is_rate_times_weight_rounded_half_up() -> None:
    lanes = [make_lane("L01", "A", "B", 0.5, "0.05"), make_lane("L02", "B", "C", 2, "0.10")]
    route = build_route(lanes, Decimal("0.3"))  # 0.15 x 0.3 = 0.045 -> 0.05
    assert route.cost_per_kg_usd == Decimal("0.15")
    assert route.transport_cost_usd == Decimal("0.05")
    assert route.transit_days == 2.5


def test_network_rejects_bad_lanes_and_unknown_pairs() -> None:
    with pytest.raises(ValueError, match="unknown location X"):
        Network({"A"}, [make_lane("L01", "A", "X", 1, "0")])
    duplicate = [make_lane("L01", "A", "B", 1, "0"), make_lane("L02", "A", "B", 2, "0")]
    with pytest.raises(ValueError, match="L01 and L02"):
        Network({"A", "B"}, duplicate)
    with pytest.raises(LookupError, match="no lane from B to A"):
        network(*SQUARE).lane("B", "A")


def storm(
    start: date, end: date, location: str | None = "B", lane: str | None = None
) -> Disruption:
    return Disruption(
        disruption_id="DSR-99",
        kind=DisruptionKind.STORM,
        location_id=location,
        lane_id=lane,
        start_date=start,
        end_date=end,
        description="test storm",
    )


@pytest.mark.parametrize(
    ("day_offset", "is_blocked"), [(-1, False), (0, True), (2, True), (4, True), (5, False)]
)
def test_blocked_dates_are_inclusive(day_offset: int, is_blocked: bool) -> None:
    start = TODAY
    disruption = storm(start, start + timedelta(days=4))
    locations, lanes = blocked([disruption], start + timedelta(days=day_offset))
    assert (locations == {"B"}) is is_blocked
    assert lanes == frozenset()


def test_blocked_separates_locations_and_lanes() -> None:
    disruptions = [storm(TODAY, TODAY), storm(TODAY, TODAY, location=None, lane="L09")]
    assert blocked(disruptions, TODAY) == (frozenset({"B"}), frozenset({"L09"}))


def test_disruption_must_target_exactly_one_thing_and_end_after_start() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        storm(TODAY, TODAY, location="B", lane="L01")
    with pytest.raises(ValueError, match="end_date"):
        storm(TODAY, TODAY - timedelta(days=1))


def test_sample_network_fastest_avoiding_disruptions(sample_store: DisruptionStore) -> None:
    locations, lanes = blocked(sample_store.disruptions.values(), TODAY)
    assert locations == {"YTN-PORT", "LAX-PORT"}
    assert lanes == {"L09"}
    route = sample_store.network.shortest_path(
        "SZX-FAC", "CHI-DC", "time", Decimal("800"), locations, lanes
    )
    assert route.stops == ("SZX-FAC", "HKG-AIR", "ORD-AIR", "CHI-DC")
    assert route.transport_cost_usd == Decimal("3712.00")

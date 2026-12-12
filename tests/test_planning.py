"""Unit tests for planning: affected orders, the wait-versus-reroute cost model, planted cases."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from conftest import TODAY, make_lane

from disruption_agent.data import DisruptionStore
from disruption_agent.models import Disruption, DisruptionKind, Mode, OptionName, Order
from disruption_agent.network import Network
from disruption_agent.planning import affected_orders, compare_options

# Tiny fixture: planned A -> B -> D by sea; the only alternative is A -> C -> D by air.
TINY = Network(
    {"A", "B", "C", "D"},
    [
        make_lane("L01", "A", "B", 1, "0.10"),
        make_lane("L02", "B", "D", 10, "0.50", Mode.OCEAN),
        make_lane("L03", "A", "C", 1, "0.20"),
        make_lane("L04", "C", "D", 2.5, "3.00", Mode.AIR),
    ],
)
STRIKE_AT_B = Disruption(
    disruption_id="DSR-01",
    kind=DisruptionKind.LABOR_STRIKE,
    location_id="B",
    start_date=date(2026, 12, 10),
    end_date=date(2026, 12, 16),
    description="strike",
)


def make_order(**overrides: Any) -> Order:
    values: dict[str, Any] = {
        "order_id": "SO-0001",
        "customer": "Test Customer",
        "origin_id": "A",
        "destination_id": "D",
        "weight_kg": Decimal("100"),
        "ship_date": TODAY,
        "due_date": date(2026, 12, 20),
        "planned_route": "A;B;D",
        "late_penalty_per_day_usd": Decimal("50"),
        "status": "open",
    }
    values.update(overrides)
    return Order(**values)


def test_compare_options_arithmetic_on_tiny_network() -> None:
    result = compare_options(make_order(), TINY, [STRIKE_AT_B], TODAY)
    wait, reroute = result.options  # fastest == cheapest, so the reroute is listed once
    # wait: depart the day after the strike ends (12-17); 11 transit days -> 12-28, 8 days late.
    assert (wait.name, wait.departure_date, wait.arrival_date) == (
        OptionName.WAIT,
        date(2026, 12, 17),
        date(2026, 12, 28),
    )
    assert wait.days_late == 8
    assert wait.transport_cost_usd == Decimal("60.00")  # 0.60 USD/kg x 100 kg
    assert wait.late_penalty_usd == Decimal("400.00")  # 8 days x 50 USD
    assert wait.total_cost_usd == Decimal("460.00")
    # reroute: depart today; 3.5 transit days round up to 4 -> 12-18, on time.
    assert (reroute.name, reroute.route.stops) == (OptionName.REROUTE_FASTEST, ("A", "C", "D"))
    assert (reroute.arrival_date, reroute.days_late) == (date(2026, 12, 18), 0)
    assert reroute.total_cost_usd == Decimal("320.00")  # 3.20 USD/kg x 100 kg
    assert result.recommended is OptionName.REROUTE_FASTEST
    assert "3.20 USD/kg x 100 kg = 320.00 USD" in reroute.arithmetic


def test_equal_totals_prefer_the_earlier_arrival() -> None:
    net = Network(
        {"A", "B", "C", "D"},
        [
            make_lane("L01", "A", "B", 1, "0.10"),
            make_lane("L02", "B", "D", 1, "0.50"),
            make_lane("L03", "A", "C", 1, "0.20"),
            make_lane("L04", "C", "D", 1, "0.40"),
        ],
    )
    order = make_order(late_penalty_per_day_usd=Decimal("0"))
    result = compare_options(order, net, [STRIKE_AT_B], TODAY)
    assert {o.total_cost_usd for o in result.options} == {Decimal("60.00")}
    assert result.recommended is OptionName.REROUTE_FASTEST  # arrives 12-16 instead of 12-19


def test_wait_departs_on_ship_date_when_that_is_later() -> None:
    order = make_order(ship_date=date(2026, 12, 19), due_date=date(2027, 1, 31))
    wait = compare_options(order, TINY, [STRIKE_AT_B], TODAY).options[0]
    assert wait.departure_date == date(2026, 12, 19)


def test_unaffected_and_delivered_orders_are_refused() -> None:
    with pytest.raises(ValueError, match="not affected"):
        compare_options(make_order(), TINY, [], TODAY)
    with pytest.raises(ValueError, match="delivered"):
        compare_options(make_order(status="delivered"), TINY, [STRIKE_AT_B], TODAY)


def test_order_route_must_connect_origin_and_destination() -> None:
    with pytest.raises(ValueError, match="planned_route"):
        make_order(planned_route="B;D")


# --- The planted scenarios in data/ ----------------------------------------------------------


def test_affected_orders_on_sample_data(sample_store: DisruptionStore) -> None:
    affected = affected_orders(
        sample_store.orders.values(),
        sample_store.network,
        sample_store.disruptions.values(),
        TODAY,
    )
    assert {a.order_id: a.disruption_ids for a in affected} == {
        "SO-2001": ["DSR-01", "DSR-02"],
        "SO-2002": ["DSR-01"],
        "SO-2003": ["DSR-01", "DSR-02"],
        "SO-2004": ["DSR-02"],
        "SO-2006": ["DSR-02"],
        "SO-2007": ["DSR-03"],  # a lane disruption (L09), not a location
    }
    assert next(a for a in affected if a.order_id == "SO-2007").blocked_points == ["L09"]


def test_disruptions_outside_their_dates_affect_nothing(sample_store: DisruptionStore) -> None:
    # 2026-12-25: DSR-01..03 have ended and DSR-04 has not started yet.
    later = affected_orders(
        sample_store.orders.values(),
        sample_store.network,
        sample_store.disruptions.values(),
        date(2026, 12, 25),
    )
    assert later == []


PLANTED = {
    "SO-2001": ("wait", "11100.00"),  # heavy, low penalty: air would cost 58080.00
    "SO-2002": ("reroute_cheapest", "3540.00"),  # truck to Shanghai, then ocean
    "SO-2003": ("reroute_fastest", "3712.00"),  # urgent: air beats an 18-day delay
    "SO-2004": ("reroute_cheapest", "4900.00"),  # Seattle plus rail around the LA strike
    "SO-2007": ("wait", "1660.00"),  # storm lane reopens soon; still on time
}


@pytest.mark.parametrize(("order_id", "expected"), PLANTED.items())
def test_planted_recommendations(
    sample_store: DisruptionStore, order_id: str, expected: tuple[str, str]
) -> None:
    result = compare_options(
        sample_store.order(order_id),
        sample_store.network,
        sample_store.disruptions.values(),
        TODAY,
    )
    best = next(o for o in result.options if o.name == result.recommended)
    assert (result.recommended.value, str(best.total_cost_usd)) == expected


def test_so_2003_options_in_detail(sample_store: DisruptionStore) -> None:
    result = compare_options(
        sample_store.order("SO-2003"),
        sample_store.network,
        sample_store.disruptions.values(),
        TODAY,
    )
    summary = [
        (o.name.value, o.arrival_date.isoformat(), o.days_late, str(o.total_cost_usd))
        for o in result.options
    ]
    assert summary == [
        ("wait", "2027-01-15", 18, "45720.00"),
        ("reroute_fastest", "2026-12-17", 0, "3712.00"),
        ("reroute_cheapest", "2027-01-03", 6, "15944.00"),
    ]


def test_order_with_no_alternative_route(sample_store: DisruptionStore) -> None:
    with pytest.raises(LookupError, match="No alternative route for order SO-2006"):
        compare_options(
            sample_store.order("SO-2006"),
            sample_store.network,
            sample_store.disruptions.values(),
            TODAY,
        )

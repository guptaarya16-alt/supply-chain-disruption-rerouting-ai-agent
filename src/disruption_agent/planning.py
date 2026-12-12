"""
Deterministic planning logic: which orders are hit, and should each one wait or reroute?

Business rules
--------------
* An open order is *affected* when its planned route passes a location or uses a lane that an
  active disruption blocks today. Delivered orders are ignored.
* Three options are compared for an affected order:
  - ``wait``: depart the day after the last blocking disruption ends, on the planned route;
  - ``reroute_fastest`` / ``reroute_cheapest``: depart as soon as the order is ready, on the
    fastest or cheapest route that avoids every active disruption (Dijkstra, ``network.py``).
    When both searches find the same path it is listed once.
* Each option costs ``transport + late penalty``; the lowest total wins, ties go to the earlier
  arrival. The LLM explains these numbers but never computes them.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from datetime import date, timedelta
from itertools import pairwise

from .models import (
    AffectedOrder,
    Disruption,
    Option,
    OptionComparison,
    OptionName,
    Order,
    Route,
    money,
)
from .network import Network, blocked


def blocking_disruptions(
    order: Order, network: Network, disruptions: Iterable[Disruption], today: date
) -> list[Disruption]:
    """Active disruptions that block a stop or a lane of the order's planned route.

    Consecutive stops ``(a, b)`` of the planned route form the lanes the order will use.
    O(R + D) for a route of R stops and D disruptions (set lookups are O(1)).
    """
    lane_ids = {network.lane(a, b).lane_id for a, b in pairwise(order.planned_route)}
    route_points = set(order.planned_route) | lane_ids
    return [d for d in disruptions if d.is_active(today) and d.target in route_points]


def affected_orders(
    orders: Iterable[Order], network: Network, disruptions: Iterable[Disruption], today: date
) -> list[AffectedOrder]:
    """Open orders whose planned route crosses an active disruption, in file order."""
    disruptions = list(disruptions)  # iterated once per order
    result: list[AffectedOrder] = []
    for order in orders:
        if order.status != "open":
            continue
        hits = blocking_disruptions(order, network, disruptions, today)
        if hits:
            result.append(
                AffectedOrder(
                    order_id=order.order_id,
                    customer=order.customer,
                    planned_route=order.planned_route,
                    disruption_ids=[d.disruption_id for d in hits],
                    blocked_points=list(dict.fromkeys(d.target for d in hits)),
                )
            )
    return result


def evaluate_option(name: OptionName, route: Route, departure: date, order: Order) -> Option:
    """Work out dates and costs of shipping ``order`` on ``route`` from ``departure``.

    * arrival = departure + ceil(transit days): goods that land part-way through a day are
      only available to the customer the next day.
    * days late = max(0, arrival - due date)
    * late penalty = days late x penalty per day; total = transport cost + late penalty.
    """
    arrival = departure + timedelta(days=math.ceil(route.transit_days))
    days_late = max(0, (arrival - order.due_date).days)
    per_day = money(order.late_penalty_per_day_usd)
    penalty = money(days_late * per_day)
    total = route.transport_cost_usd + penalty
    arithmetic = (
        f"transport {route.cost_per_kg_usd} USD/kg x {order.weight_kg} kg = "
        f"{route.transport_cost_usd} USD; late penalty {days_late} day(s) x {per_day} USD = "
        f"{penalty} USD; total {total} USD"
    )
    return Option(
        name=name,
        route=route,
        departure_date=departure,
        arrival_date=arrival,
        days_late=days_late,
        transport_cost_usd=route.transport_cost_usd,
        late_penalty_usd=penalty,
        total_cost_usd=total,
        arithmetic=arithmetic,
    )


def compare_options(
    order: Order, network: Network, disruptions: Iterable[Disruption], today: date
) -> OptionComparison:
    """Compare waiting with the fastest and cheapest reroutes and recommend one.

    Cost: two Dijkstra searches, O((V + E) log V), plus O(R + D) to find the blocking
    disruptions.

    Raises:
        ValueError: the order is delivered or not affected (nothing to decide).
        LookupError: no route avoids the active disruptions, so only waiting is possible;
            the message says so, and a person must decide.
    """
    disruptions = list(disruptions)
    if order.status != "open":
        raise ValueError(f"Order {order.order_id} is already delivered; nothing to reroute.")
    hits = blocking_disruptions(order, network, disruptions, today)
    if not hits:
        raise ValueError(
            f"Order {order.order_id} is not affected by any active disruption; "
            "it can ship on its planned route."
        )
    ready = max(today, order.ship_date)
    wait_departure = max(ready, max(d.end_date for d in hits) + timedelta(days=1))
    planned = network.route_through(order.planned_route, order.weight_kg)
    options = [evaluate_option(OptionName.WAIT, planned, wait_departure, order)]

    blocked_locations, blocked_lanes = blocked(disruptions, today)
    search = (order.origin_id, order.destination_id)
    try:
        fastest = network.shortest_path(
            *search, "time", order.weight_kg, blocked_locations, blocked_lanes
        )
        cheapest = network.shortest_path(
            *search, "cost", order.weight_kg, blocked_locations, blocked_lanes
        )
    except LookupError as exc:
        ids = ", ".join(d.disruption_id for d in hits)
        raise LookupError(
            f"No alternative route for order {order.order_id}: every path from "
            f"{order.origin_id} to {order.destination_id} is blocked ({ids}). Waiting until "
            f"{wait_departure} is the only option; a planner must decide."
        ) from exc
    options.append(evaluate_option(OptionName.REROUTE_FASTEST, fastest, ready, order))
    if cheapest.stops != fastest.stops:
        options.append(evaluate_option(OptionName.REROUTE_CHEAPEST, cheapest, ready, order))

    # min() keeps the first of equal keys, so a full tie keeps the list order (wait first).
    best = min(options, key=lambda o: (o.total_cost_usd, o.arrival_date))
    totals = ", ".join(f"{o.name.value} {o.total_cost_usd} USD" for o in options)
    return OptionComparison(
        order_id=order.order_id,
        customer=order.customer,
        weight_kg=order.weight_kg,
        due_date=order.due_date,
        disruptions=[
            f"{d.disruption_id} {d.kind.value} at {d.target} until {d.end_date}: {d.description}"
            for d in hits
        ],
        options=options,
        recommended=best.name,
        reason=f"Lowest total cost wins (ties: earlier arrival). Totals: {totals}.",
    )

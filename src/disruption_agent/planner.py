"""
Offline planner: deterministic keyword rules that imitate an LLM choosing tools.

It lets the project run end to end without an API key. On every turn it reads the question and
what the tools have returned so far, then either requests the next tool call or writes the final
answer from tool outputs. Answers are filled-in templates, so every number comes from a tool.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from .llm import Observation, RuleBasedLLM

ORDER_ID = re.compile(r"\bSO-\d{4}\b", re.IGNORECASE)
LOCATION_ID = re.compile(r"\b[A-Z]{3}-(?:FAC|PORT|AIR|DC)\b", re.IGNORECASE)
SEND_WORDS = re.compile(r"\b(send|notify|update|email)\b", re.IGNORECASE)
COMPARE_WORDS = re.compile(r"\b(wait|reroute|options?|compare|should)\b", re.IGNORECASE)
ROUTE_WORDS = re.compile(r"\b(route|path)\b", re.IGNORECASE)  # \b: "reroute" does not match
CHEAP_WORDS = re.compile(r"cheap|cost", re.IGNORECASE)
AFFECTED_WORDS = re.compile(r"\b(affected|impacted|which orders)\b", re.IGNORECASE)
DISRUPTION_WORDS = re.compile(r"\b(disruptions?|closures?|active)\b", re.IGNORECASE)

HELP = (
    "I can list active disruptions ('Which disruptions are active?'), find affected orders "
    "('Which orders are affected by current disruptions?'), compare waiting with rerouting "
    "('Should we wait or reroute order SO-2003?'), find a route ('Cheapest route from SZX-FAC "
    "to CHI-DC') and send a customer update after human approval ('Send a customer update for "
    "order SO-2003')."
)

Decision = tuple[str, dict[str, Any]] | str


class OfflinePlanner(RuleBasedLLM):
    """Keyword-based planner for the disruption domain."""

    def next_step(self, question: str, history: list[Observation]) -> Decision:
        order_ids = _unique(match.upper() for match in ORDER_ID.findall(question))
        if order_ids:
            return _orders_flow(question, order_ids, history)
        locations = _unique(match.upper() for match in LOCATION_ID.findall(question))
        if ROUTE_WORDS.search(question) and len(locations) >= 2:
            if _find(history, "find_route") is None:
                optimize = "cost" if CHEAP_WORDS.search(question) else "time"
                arguments = {"origin_id": locations[0], "destination_id": locations[1]}
                return "find_route", {**arguments, "optimize": optimize}
            return _route_answer(history)
        if AFFECTED_WORDS.search(question):
            if _find(history, "affected_orders") is None:
                return "affected_orders", {}
            return _affected_answer(history)
        if DISRUPTION_WORDS.search(question):
            if _find(history, "list_disruptions") is None:
                return "list_disruptions", {"active_only": True}
            return _disruptions_answer(history)
        return HELP


def _orders_flow(question: str, order_ids: list[str], history: list[Observation]) -> Decision:
    """Look up or compare each order; then, if asked, send each customer an update."""
    send = SEND_WORDS.search(question) is not None
    if not send and not COMPARE_WORDS.search(question):
        for order_id in order_ids:
            if _find(history, "get_order", order_id=order_id) is None:
                return "get_order", {"order_id": order_id}
        return _orders_answer(order_ids, history)
    for order_id in order_ids:
        if _find(history, "compare_options", order_id=order_id) is None:
            return "compare_options", {"order_id": order_id}
    if send:
        for order_id in order_ids:
            comparison = _find(history, "compare_options", order_id=order_id)
            already_sent = _find(history, "send_customer_update", order_id=order_id) is not None
            if comparison is not None and comparison.status == "ok" and not already_sent:
                message = customer_message(comparison.output)
                return "send_customer_update", {"order_id": order_id, "message": message}
    return _comparison_answer(order_ids, history, detailed=not send)


def customer_message(comparison: dict[str, Any]) -> str:
    """Write the customer email from the recommended option of a ``compare_options`` result."""
    option = _recommended(comparison)
    if option["name"] == "wait":
        plan = (
            "we will hold the shipment until the disruption clears and ship it on its original "
            f"route on {option['departure_date']}"
        )
    else:
        plan = f"we are rerouting it via {_path(option['route'])}"
    causes = "; ".join(line.split(": ", 1)[-1] for line in comparison["disruptions"])
    return (
        f"Hello {comparison['customer']}, your order {comparison['order_id']} is affected by a "
        f"supply chain disruption ({causes}). To limit the delay, {plan}. New estimated delivery "
        f"date: {option['arrival_date']} (due date {comparison['due_date']})."
    )


def _comparison_answer(order_ids: list[str], history: list[Observation], detailed: bool) -> str:
    """Summarise each comparison; ``detailed`` adds every option with its cost arithmetic."""
    lines: list[str] = []
    for order_id in order_ids:
        result = _find(history, "compare_options", order_id=order_id)
        if result is None or result.status != "ok":
            lines.append(str(result.output) if result else f"{order_id}: not compared")
            continue
        c = result.output
        lines.append(f"{order_id} ({c['customer']}, {c['weight_kg']} kg, due {c['due_date']}):")
        lines.extend(f"  Blocked by {line}" for line in c["disruptions"])
        for o in c["options"] if detailed else []:
            late = f", {o['days_late']} day(s) late" if o["days_late"] else ", on time"
            lines.append(
                f"  - {o['name']}: {_path(o['route'])}; depart {o['departure_date']}, "
                f"arrive {o['arrival_date']}{late}"
            )
            lines.append(f"      {o['arithmetic']}")
        best = _recommended(c)
        lines.append(
            f"  Recommendation: {best['name']} (total {best['total_cost_usd']} USD, arrives "
            f"{best['arrival_date']}). {c['reason']}"
        )
        sent = _find(history, "send_customer_update", order_id=order_id)
        if sent is not None and sent.status == "ok":
            lines.append(
                f"  Customer update sent to {sent.output['to']} "
                f"(saved to {sent.output['saved_to']})."
            )
        elif sent is not None and sent.status == "rejected":
            lines.append("  Customer update was NOT sent: it needs human approval.")
        elif sent is not None:
            lines.append(f"  Customer update failed: {sent.output}")
    lines.append(
        "Routes come from Dijkstra's algorithm and costs from a fixed cost model; "
        "a planner makes the final call."
    )
    return "\n".join(lines)


def _orders_answer(order_ids: list[str], history: list[Observation]) -> str:
    lines = []
    for order_id in order_ids:
        result = _find(history, "get_order", order_id=order_id)
        if result is None or result.status != "ok":
            lines.append(str(result.output) if result else f"{order_id}: not found")
            continue
        o = result.output
        lines.append(
            f"{o['order_id']} for {o['customer']} ({o['status']}): {o['weight_kg']} kg, ships "
            f"{o['ship_date']}, due {o['due_date']}, planned route "
            f"{' -> '.join(o['planned_route'])}, late penalty "
            f"{o['late_penalty_per_day_usd']} USD/day."
        )
    return "\n".join(lines)


def _affected_answer(history: list[Observation]) -> str:
    result = _find(history, "affected_orders")
    if result is None or result.status != "ok":
        return f"Could not check orders: {result.output if result else 'no result'}"
    out = result.output
    lines = [f"{len(out['affected'])} open order(s) are affected as of {out['as_of']}:"]
    for a in out["affected"]:
        lines.append(
            f"  - {a['order_id']} ({a['customer']}): planned {' -> '.join(a['planned_route'])}; "
            f"blocked at {', '.join(a['blocked_points'])} by {', '.join(a['disruption_ids'])}"
        )
    if out["unaffected_open_orders"]:
        lines.append(f"Not affected: {', '.join(out['unaffected_open_orders'])}.")
    if out["affected"]:
        example = out["affected"][0]["order_id"]
        lines.append(f"Ask 'Should we wait or reroute order {example}?' to compare options.")
    return "\n".join(lines)


def _disruptions_answer(history: list[Observation]) -> str:
    result = _find(history, "list_disruptions")
    if result is None or result.status != "ok":
        return f"Could not list disruptions: {result.output if result else 'no result'}"
    out = result.output
    lines = [f"{len(out['disruptions'])} active disruption(s) as of {out['as_of']}:"]
    for d in out["disruptions"]:
        lines.append(
            f"  - {d['disruption_id']} {d['kind']} at {d['blocks']}, {d['start_date']} to "
            f"{d['end_date']}: {d['description']}"
        )
    return "\n".join(lines)


def _route_answer(history: list[Observation]) -> str:
    result = _find(history, "find_route")
    if result is None or result.status != "ok":
        return f"No route found: {result.output if result else 'no result'}"
    r = result.output
    goal = "Cheapest" if result.arguments.get("optimize") == "cost" else "Fastest"
    return (
        f"{goal} route avoiding active disruptions: {_path(r)}, lanes "
        f"{', '.join(r['lane_ids'])}, {r['transit_days']} transit days; transport "
        f"{r['cost_per_kg_usd']} USD/kg x {r['weight_kg']} kg = {r['transport_cost_usd']} USD."
    )


def _recommended(comparison: dict[str, Any]) -> dict[str, Any]:
    return next(o for o in comparison["options"] if o["name"] == comparison["recommended"])


def _path(route: dict[str, Any]) -> str:
    """``"A -> B -> C (truck/ocean)"`` from a route's stops and modes."""
    return f"{' -> '.join(route['stops'])} ({'/'.join(route['modes'])})"


def _find(history: list[Observation], tool: str, **arguments: Any) -> Observation | None:
    """Return the latest observation of ``tool`` whose arguments include ``arguments``."""
    for obs in reversed(history):
        if obs.tool == tool and all(obs.arguments.get(k) == v for k, v in arguments.items()):
            return obs
    return None


def _unique(items: Iterable[str]) -> list[str]:
    """De-duplicate while keeping the original order."""
    return list(dict.fromkeys(items))

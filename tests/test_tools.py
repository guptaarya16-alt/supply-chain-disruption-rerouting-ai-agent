"""Tests for data loading and the agent tools."""

from __future__ import annotations

import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import DATA_DIR

from disruption_agent.agent import Tool
from disruption_agent.data import DisruptionStore, load_store, read_csv
from disruption_agent.models import Order
from disruption_agent.tools import (
    DisruptionsInput,
    NoInput,
    OrderInput,
    RouteInput,
    UpdateInput,
    build_tools,
)


@pytest.fixture
def tools(sample_store: DisruptionStore, tmp_path: Path) -> dict[str, Tool]:
    return {tool.name: tool for tool in build_tools(sample_store, tmp_path / "outbox")}


def test_sample_data_loads_with_correct_types(sample_store: DisruptionStore) -> None:
    order = sample_store.order("so-2003")  # lookups are case-insensitive
    assert order.weight_kg == Decimal("800")
    assert order.planned_route == ("SZX-FAC", "YTN-PORT", "LAX-PORT", "CHI-DC")
    assert sample_store.disruptions["DSR-03"].location_id is None  # blank CSV cell -> None
    assert sample_store.config.company == "Summit Electronics Distribution"
    assert (len(sample_store.orders), len(sample_store.lanes)) == (8, 24)


def test_invalid_csv_row_names_file_and_row(tmp_path: Path) -> None:
    path = tmp_path / "orders.csv"
    path.write_text("order_id,customer\nBAD,X\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"orders\.csv row 2"):
        read_csv(path, Order)


def test_planned_route_without_a_lane_is_rejected(tmp_path: Path) -> None:
    data = tmp_path / "data"
    shutil.copytree(DATA_DIR, data)
    orders = data / "orders.csv"
    text = orders.read_text(encoding="utf-8").replace("SHA-PORT;LAX-PORT;ATL-DC", "SHA-PORT;ATL-DC")
    orders.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="SO-2004: There is no lane from SHA-PORT to ATL-DC"):
        load_store(data)


def test_every_tool_exposes_an_openai_function_schema(tools: dict[str, Tool]) -> None:
    for tool in tools.values():
        schema = tool.schema()
        assert schema["type"] == "function"
        assert schema["function"]["parameters"]["type"] == "object"
    approval = [name for name, tool in tools.items() if tool.requires_approval]
    assert approval == ["send_customer_update"]


def test_list_disruptions_active_and_all(tools: dict[str, Tool]) -> None:
    active = tools["list_disruptions"].handler(DisruptionsInput())["disruptions"]
    everything = tools["list_disruptions"].handler(DisruptionsInput(active_only=False))
    assert [d["disruption_id"] for d in active] == ["DSR-01", "DSR-02", "DSR-03"]
    assert len(everything["disruptions"]) == 5
    assert active[2]["blocks"] == "L09"


def test_affected_orders_tool(tools: dict[str, Tool]) -> None:
    result = tools["affected_orders"].handler(NoInput())
    assert len(result["affected"]) == 6
    assert result["unaffected_open_orders"] == ["SO-2005"]  # SO-2008 is delivered


def test_find_route_time_versus_cost(tools: dict[str, Tool]) -> None:
    fast = tools["find_route"].handler(RouteInput(origin_id="SZX-FAC", destination_id="DFW-DC"))
    cheap = tools["find_route"].handler(
        RouteInput(origin_id="SZX-FAC", destination_id="DFW-DC", optimize="cost", weight_kg=500)
    )
    assert fast.stops == ("SZX-FAC", "HKG-AIR", "ORD-AIR", "CHI-DC", "DFW-DC")
    assert cheap.stops == ("SZX-FAC", "SHA-PORT", "SEA-PORT", "DFW-DC")
    assert cheap.transport_cost_usd == Decimal("610.00")  # 1.22 USD/kg x 500 kg


def test_find_route_reports_blocked_and_unknown_locations(tools: dict[str, Tool]) -> None:
    with pytest.raises(LookupError, match="No route from SZX-FAC to HNL-DC"):
        tools["find_route"].handler(RouteInput(origin_id="SZX-FAC", destination_id="HNL-DC"))
    with pytest.raises(LookupError, match="YTN-PORT is blocked"):
        tools["find_route"].handler(RouteInput(origin_id="YTN-PORT", destination_id="CHI-DC"))
    with pytest.raises(LookupError, match="Order SO-9999 was not found"):
        tools["get_order"].handler(OrderInput(order_id="SO-9999"))


def test_send_customer_update_writes_an_audit_file(tools: dict[str, Tool], tmp_path: Path) -> None:
    result = tools["send_customer_update"].handler(
        UpdateInput(order_id="SO-2003", message="Your order is being rerouted by air.")
    )
    path = tmp_path / "outbox" / "customer-update-SO-2003.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["to"] == "Ridgeway Robotics"
    assert saved["recommended_option"] == "reroute_fastest"
    assert saved["new_eta"] == "2026-12-17"
    assert saved["subject"] == "Order SO-2003: new estimated delivery 2026-12-17"
    assert saved["body"] == "Your order is being rerouted by air."
    assert result["saved_to"].endswith("customer-update-SO-2003.json")


def test_send_customer_update_rechecks_the_order(tools: dict[str, Tool], tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="SO-2008 is delivered"):
        tools["send_customer_update"].handler(UpdateInput(order_id="SO-2008", message="Hi"))
    assert not (tmp_path / "outbox").exists()

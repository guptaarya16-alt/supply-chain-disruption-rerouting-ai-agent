"""End-to-end tests: offline planner + real tools + agent loop + CLI, over the sample data."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from disruption_agent.agent import AgentResult
from disruption_agent.cli import DEMO_QUESTIONS, build_agent, main
from disruption_agent.planner import OfflinePlanner


def run(question: str, outbox: Path, approve: bool = False) -> AgentResult:
    agent = build_agent(OfflinePlanner(), approver=lambda name, args: approve, outbox=outbox)
    return agent.run(question)


def test_affected_orders_question(tmp_path: Path) -> None:
    result = run(DEMO_QUESTIONS[0], tmp_path)
    assert [step.tool for step in result.steps] == ["affected_orders"]
    assert "6 open order(s) are affected as of 2026-12-14" in result.answer
    assert "SO-2007 (Bluebird Smart Home)" in result.answer
    assert "Not affected: SO-2005." in result.answer


def test_wait_or_reroute_explains_the_arithmetic(tmp_path: Path) -> None:
    result = run(DEMO_QUESTIONS[1], tmp_path)
    assert [step.tool for step in result.steps] == ["compare_options"]
    assert "Recommendation: reroute_fastest (total 3712.00 USD" in result.answer
    assert "late penalty 18 day(s) x 2500.00 USD = 45000.00 USD" in result.answer


def test_send_update_with_approval(tmp_path: Path) -> None:
    result = run(DEMO_QUESTIONS[2], tmp_path, approve=True)
    assert [(s.tool, s.status) for s in result.steps] == [
        ("compare_options", "ok"),
        ("send_customer_update", "ok"),
    ]
    saved = json.loads((tmp_path / "customer-update-SO-2003.json").read_text(encoding="utf-8"))
    assert "SZX-FAC -> HKG-AIR -> ORD-AIR -> CHI-DC" in saved["body"]
    assert "New estimated delivery date: 2026-12-17" in saved["body"]
    assert "Customer update sent to Ridgeway Robotics" in result.answer


def test_send_update_is_blocked_without_approval(tmp_path: Path) -> None:
    result = run(DEMO_QUESTIONS[2], tmp_path, approve=False)
    assert result.steps[-1].status == "rejected"
    assert "needs human approval" in result.answer
    assert not (tmp_path / "customer-update-SO-2003.json").exists()


def test_order_without_alternative_route_is_explained(tmp_path: Path) -> None:
    result = run("Should we wait or reroute order SO-2006?", tmp_path)
    assert result.steps[0].status == "error"
    assert "No alternative route for order SO-2006" in result.answer
    assert "Waiting until 2026-12-25 is the only option" in result.answer


def test_no_update_is_sent_when_comparison_fails(tmp_path: Path) -> None:
    result = run("Notify the customer of SO-2006", tmp_path, approve=True)
    assert [step.tool for step in result.steps] == ["compare_options"]
    assert not tmp_path.joinpath("customer-update-SO-2006.json").exists()


def test_cheapest_route_question(tmp_path: Path) -> None:
    result = run("What is the cheapest route from SZX-FAC to CHI-DC?", tmp_path)
    assert result.steps[0].arguments["optimize"] == "cost"
    assert "Cheapest route avoiding active disruptions: SZX-FAC -> SHA-PORT" in result.answer


def test_active_disruptions_question(tmp_path: Path) -> None:
    result = run("Which disruptions are active?", tmp_path)
    assert "3 active disruption(s)" in result.answer
    assert "DSR-03 storm at L09" in result.answer


def test_unknown_order_is_reported_not_invented(tmp_path: Path) -> None:
    result = run("Show order SO-9999", tmp_path)
    assert result.steps[0].status == "error"
    assert "Order SO-9999 was not found." in result.answer


def test_unrecognised_question_gets_help_without_tool_calls(tmp_path: Path) -> None:
    result = run("Tell me a joke", tmp_path)
    assert result.steps == []
    assert result.answer.startswith("I can list active disruptions")


@pytest.fixture
def no_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate a non-interactive run so approvals are denied instead of prompting."""
    monkeypatch.setattr("sys.stdin", io.StringIO())


@pytest.mark.usefixtures("no_terminal")
def test_cli_ask_prints_trace_and_answer(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert main(["--outbox", str(tmp_path), "ask", "Show order SO-2001"]) == 0
    out = capsys.readouterr().out
    assert "step 1: get_order" in out
    assert "Prairie Office Furniture" in out


@pytest.mark.usefixtures("no_terminal")
def test_cli_demo_runs_every_question(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["--outbox", str(tmp_path), "demo"]) == 0
    out = capsys.readouterr().out
    assert out.count("Question:") == 3
    assert "-> rejected" in out
    assert list(tmp_path.iterdir()) == []  # nothing was sent


def test_cli_openai_mode_requires_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="OPENAI_API_KEY"):
        main(["--llm", "openai", "ask", "hi"])

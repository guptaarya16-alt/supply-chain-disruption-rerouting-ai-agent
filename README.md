# Supply Chain Disruption Rerouting AI Agent

[![CI](https://github.com/guptaarya16-alt/supply-chain-disruption-rerouting-ai-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/guptaarya16-alt/supply-chain-disruption-rerouting-ai-agent/actions/workflows/ci.yml)

A small, tool-calling AI agent that helps a logistics planner react to **supply chain
disruptions** (port closures, labor strikes, storms). It finds the open orders whose planned route
is blocked, compares **waiting versus rerouting** using Dijkstra's shortest-path algorithm and a
transparent cost model, and sends a (simulated) customer update **only after a human approves**.

**Author:** Arya Gupta

> All data is synthetic and for learning and portfolio purposes only. This is not a tool for real
> operational or shipping decisions.

## What it does

A planner at the fictional electronics distributor *Summit Electronics Distribution* ships from a
factory in Shenzhen to distribution centers in the United States. When a typhoon closes Yantian or
dock workers strike in Los Angeles, the agent answers questions such as:

- "Which orders are affected by current disruptions?"
- "Should we wait or reroute order SO-2003?"
- "What is the cheapest route from SZX-FAC to CHI-DC?"
- "Send a customer update for order SO-2003."

For each affected order it compares `wait` (planned route, after the disruption ends),
`reroute_fastest` and `reroute_cheapest` (both avoid every active disruption) and recommends the
lowest total cost = transport + late penalty.

## Demo

Output of `disruption-agent demo` (offline mode, no API key needed; the customer update is blocked
because nobody approved it):

```text
Question: Which orders are affected by current disruptions?
  step 1: affected_orders({}) -> ok

6 open order(s) are affected as of 2026-12-14:
  - SO-2001 (Prairie Office Furniture): planned SZX-FAC -> YTN-PORT -> LAX-PORT -> DFW-DC; blocked at YTN-PORT, LAX-PORT by DSR-01, DSR-02
  - SO-2002 (Lakeside Computer Repair): planned SZX-FAC -> YTN-PORT -> SEA-PORT -> CHI-DC; blocked at YTN-PORT by DSR-01
  - SO-2003 (Ridgeway Robotics): planned SZX-FAC -> YTN-PORT -> LAX-PORT -> CHI-DC; blocked at YTN-PORT, LAX-PORT by DSR-01, DSR-02
  - SO-2004 (Harbor Point Retail): planned SHA-PORT -> LAX-PORT -> ATL-DC; blocked at LAX-PORT by DSR-02
  - SO-2006 (Aloha Island Audio): planned SZX-FAC -> SHA-PORT -> LAX-PORT -> HNL-DC; blocked at LAX-PORT by DSR-02
  - SO-2007 (Bluebird Smart Home): planned SHA-PORT -> PUS-PORT -> SEA-PORT -> CHI-DC; blocked at L09 by DSR-03
Not affected: SO-2005.
Ask 'Should we wait or reroute order SO-2001?' to compare options.


Question: Should we wait or reroute order SO-2003?
  step 1: compare_options({"order_id": "SO-2003"}) -> ok

SO-2003 (Ridgeway Robotics, 800 kg, due 2026-12-28):
  Blocked by DSR-01 storm at YTN-PORT until 2026-12-20: Typhoon closes the Port of Yantian to all vessel traffic
  Blocked by DSR-02 labor_strike at LAX-PORT until 2026-12-24: Dock workers' strike halts container handling at the Port of Los Angeles
  - wait: SZX-FAC -> YTN-PORT -> LAX-PORT -> CHI-DC (truck/ocean/rail); depart 2026-12-25, arrive 2027-01-15, 18 day(s) late
      transport 0.90 USD/kg x 800 kg = 720.00 USD; late penalty 18 day(s) x 2500.00 USD = 45000.00 USD; total 45720.00 USD
  - reroute_fastest: SZX-FAC -> HKG-AIR -> ORD-AIR -> CHI-DC (truck/air/truck); depart 2026-12-14, arrive 2026-12-17, on time
      transport 4.64 USD/kg x 800 kg = 3712.00 USD; late penalty 0 day(s) x 2500.00 USD = 0.00 USD; total 3712.00 USD
  - reroute_cheapest: SZX-FAC -> SHA-PORT -> SEA-PORT -> CHI-DC (truck/ocean/rail); depart 2026-12-14, arrive 2027-01-03, 6 day(s) late
      transport 1.18 USD/kg x 800 kg = 944.00 USD; late penalty 6 day(s) x 2500.00 USD = 15000.00 USD; total 15944.00 USD
  Recommendation: reroute_fastest (total 3712.00 USD, arrives 2026-12-17). Lowest total cost wins (ties: earlier arrival). Totals: wait 45720.00 USD, reroute_fastest 3712.00 USD, reroute_cheapest 15944.00 USD.
Routes come from Dijkstra's algorithm and costs from a fixed cost model; a planner makes the final call.


Question: Send a customer update for order SO-2003.
  step 1: compare_options({"order_id": "SO-2003"}) -> ok
  step 2: send_customer_update({"order_id": "SO-2003", "message": "Hello Ridgeway Robotics, your order SO-2003 is affected by a supply chain disruption (Typhoon closes the Port of Yantian to all vessel traffic; Dock workers' strike halts container handling at the Port of Los Angeles). To limit the delay, we are rerouting it via SZX-FAC -> HKG-AIR -> ORD-AIR -> CHI-DC (truck/air/truck). New estimated delivery date: 2026-12-17 (due date 2026-12-28)."}) -> rejected

SO-2003 (Ridgeway Robotics, 800 kg, due 2026-12-28):
  Blocked by DSR-01 storm at YTN-PORT until 2026-12-20: Typhoon closes the Port of Yantian to all vessel traffic
  Blocked by DSR-02 labor_strike at LAX-PORT until 2026-12-24: Dock workers' strike halts container handling at the Port of Los Angeles
  Recommendation: reroute_fastest (total 3712.00 USD, arrives 2026-12-17). Lowest total cost wins (ties: earlier arrival). Totals: wait 45720.00 USD, reroute_fastest 3712.00 USD, reroute_cheapest 15944.00 USD.
  Customer update was NOT sent: it needs human approval.
Routes come from Dijkstra's algorithm and costs from a fixed cost model; a planner makes the final call.
```

## How it works

- **Deterministic maths decides; the LLM only plans and explains.** Routes come from Dijkstra's
  algorithm (`network.py`), costs from a fixed formula (`planning.py`).
- **Disruptions remove parts of the graph.** A port closure removes a node, a storm on one lane
  removes an edge. "Today" is fixed in `data/config.json`, so results are reproducible.
- **Tools are the only way to touch data.** Six tools with Pydantic-validated arguments.
- **Human in the loop.** `send_customer_update` is the only tool that changes anything. It re-checks
  the order, runs only after approval and writes the simulated email to `outbox/` as JSON.
- **Two "brains", one loop.** An offline rule-based planner runs without an API key; an OpenAI
  adapter uses a real model. Both plug into the same agent loop.
- **Guardrails.** Unknown tools, invalid arguments and "no route" errors go back to the model as
  errors; a step limit stops runaway loops; every tool call is recorded in a trace.

```mermaid
flowchart LR
    Q([Planner question]) --> A[Agent loop]
    A <--> L{{LLM - offline planner or OpenAI}}
    A --> T[Validated tools]
    T --> P[Planning: wait vs reroute]
    P --> N[Network: Dijkstra]
    N --> S[(Orders, lanes, disruptions)]
    T --> H{Human approval}
    H -->|yes| O[/outbox JSON/]
```

## Quick start

Requires Python 3.11 or newer.

```powershell
# Windows PowerShell
git clone https://github.com/guptaarya16-alt/supply-chain-disruption-rerouting-ai-agent.git
cd supply-chain-disruption-rerouting-ai-agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
disruption-agent demo
```

```bash
# macOS / Linux
git clone https://github.com/guptaarya16-alt/supply-chain-disruption-rerouting-ai-agent.git
cd supply-chain-disruption-rerouting-ai-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
disruption-agent demo
```

Ask your own questions. You are prompted before a customer update is sent; `--approve` approves
automatically:

```bash
disruption-agent ask "Should we wait or reroute order SO-2001?"
disruption-agent ask "What is the cheapest route from SZX-FAC to CHI-DC?"
disruption-agent --approve ask "Send a customer update for order SO-2004."
```

## Use a real LLM (optional)

```bash
pip install -e ".[llm]"
export OPENAI_API_KEY="..."        # PowerShell: $env:OPENAI_API_KEY = "..."
export OPENAI_MODEL="gpt-4.1-mini" # optional
disruption-agent --llm openai ask "Which affected orders should we reroute, and why?"
```

`OPENAI_BASE_URL` can point the client at any OpenAI-compatible endpoint (for example Azure
OpenAI). Keys are read from environment variables only and never stored in the repository.

## Project structure

```text
src/disruption_agent/
  models.py    Pydantic records: Location, Lane, Order, Disruption, Route, Option, ...
  data.py      CSV/JSON loading with row-level validation; in-memory DisruptionStore
  network.py   Directed graph, blocked(), Dijkstra shortest_path (time or cost)
  planning.py  affected_orders() and compare_options(): wait vs reroute cost model
  tools.py     Six agent tools with typed inputs; send_customer_update needs approval
  planner.py   Offline rule-based planner (works without an API key)
  agent.py     Generic tool-calling loop: validation, approval gate, step limit, trace
  llm.py       LLM protocol, OpenAI adapter, offline base class
  cli.py       disruption-agent ask / demo
data/          Synthetic locations, lanes, orders, disruptions and config.json
tests/         73 pytest tests
docs/          Business problem, architecture, tech stack and interview guide
```

## Testing

```bash
pytest --cov=disruption_agent
```

73 tests cover Dijkstra on hand-made graphs (time vs cost, blocked nodes and lanes, unreachable,
stale heap entries, tie-breaks), inclusive dates, exact cost arithmetic, every planted scenario,
the tools, the agent loop, the OpenAI adapter (fake client), approvals and end-to-end questions.
GitHub Actions runs Ruff and the tests on Python 3.11, 3.12 and 3.13.

## Documentation

- [Business problem](docs/BUSINESS_PROBLEM.md) - who has the problem, why it matters and how the agent helps
- [Architecture](docs/ARCHITECTURE.md) - design, data model, algorithms and key decisions
- [Tech stack](docs/TECH_STACK.md) - every technology used and why it was chosen
- [Interview questions](docs/INTERVIEW_QUESTIONS.md) - questions, model answers and coding practice for this project

## License

MIT - see [LICENSE](LICENSE).

# Architecture - Supply Chain Disruption Rerouting AI Agent

Author: Arya Gupta

## 1. Overview

**Problem.** When a port closes, dock workers strike or a storm stops sailings, a planner must find
which open orders are hit, decide whether to wait or reroute each one, and tell the customer. By
hand this means tracing routes and redoing cost sums in a spreadsheet - slow and error-prone.

**Users.** Logistics planners at a fictional electronics distributor, *Summit Electronics
Distribution*.

**What the system does:** finds open orders whose planned route crosses an active disruption;
finds the fastest or cheapest route that avoids every disruption (Dijkstra); compares waiting with
rerouting using a transparent cost model; answers plain-English questions through a tool-calling
agent; and sends a simulated customer update only after a human approves, saving an audit record.

**Out of scope.** Live tracking, carrier booking, capacity limits, real email, real shipping data,
and orders that are already in transit (every open order is assumed to still be at its origin).

## 2. System diagram

```mermaid
flowchart LR
    U([Logistics planner]) -->|question| CLI[cli.py]
    CLI --> AG[Agent loop - agent.py]
    AG <-->|messages + tool schemas| LLM{{LLM - OfflinePlanner or OpenAIChat}}
    AG -->|validated tool call| T[tools.py]
    T --> P[planning.py - affected orders, wait vs reroute]
    P --> N[network.py - blocked, Dijkstra]
    N --> S[(DisruptionStore - in memory)]
    D[/CSV and JSON files in the data folder/] -->|data.py validates rows| S
    T -->|send_customer_update| AP{Human approval}
    AP -->|approved| O[/simulated email JSON in the outbox folder/]
    AP -->|denied| X[Rejected step returned to the LLM]
```

The LLM never reads files, computes a route or does arithmetic. It can only call tools, and tools
call the deterministic network and planning code.

## 3. Request walkthrough

Question: *"Send a customer update for order SO-2003."*

```mermaid
sequenceDiagram
    actor Planner
    participant CLI as cli.py
    participant Agent as Agent loop
    participant LLM as LLM (OfflinePlanner)
    participant Tools as tools.py
    participant Plan as planning.py + network.py
    Planner->>CLI: ask "Send a customer update for order SO-2003."
    CLI->>Agent: run(question)
    Agent->>LLM: system prompt + question + 6 tool schemas
    LLM-->>Agent: call compare_options(order_id=SO-2003)
    Agent->>Tools: validate OrderInput, run handler
    Tools->>Plan: compare_options(order, network, disruptions, today)
    Plan-->>Tools: wait 45720.00, reroute_fastest 3712.00, reroute_cheapest 15944.00
    Tools-->>Agent: status ok + comparison JSON
    Agent->>LLM: conversation + tool result
    LLM-->>Agent: call send_customer_update(SO-2003, message)
    Agent->>Planner: Approve send_customer_update? [y/N]
    Planner-->>Agent: no
    Agent->>LLM: tool result: rejected
    LLM-->>Agent: final answer (recommendation + "needs human approval")
```

## 4. Components

| Module | Responsibility | Key functions and classes |
|---|---|---|
| `models.py` | Typed, validated records and results | `Location`, `Lane`, `Order`, `Disruption`, `Route`, `Option`, `OptionComparison`, `money` |
| `data.py` | Load CSV/JSON files; report the exact bad row; cross-file checks | `read_csv`, `load_store`, `DisruptionStore.order`, `network`, `check_references` |
| `network.py` | Graph, blocking and shortest paths | `Network`, `blocked`, `shortest_path`, `route_through`, `build_route` |
| `planning.py` | Business rules: affected orders, options and recommendation | `affected_orders`, `compare_options`, `evaluate_option` |
| `tools.py` | Agent-facing API: typed inputs, plain outputs | `build_tools`, `SYSTEM_PROMPT` |
| `planner.py` | Offline "LLM" made of keyword rules | `OfflinePlanner.next_step`, `customer_message` |
| `agent.py` | Generic tool-calling loop with guardrails | `Agent.run`, `Tool`, `ToolInput`, `AgentResult` |
| `llm.py` | LLM abstraction and adapters | `LLM` protocol, `OpenAIChat`, `RuleBasedLLM` |
| `cli.py` | Command line, approval prompt, trace output | `main`, `build_agent`, `make_approver` |

Dependencies point one way: `cli -> agent/tools -> planning -> network -> models`. The routing
code does not know an agent exists, so it could be reused by a batch job or an API.

## 5. Data model

| File | Fields | Notes |
|---|---|---|
| `config.json` | company, today | `today` = 2026-12-14, fixed so every run is reproducible |
| `locations.csv` | location_id, name, kind | 12 nodes: factory, ports, airports, distribution centers (dc) |
| `lanes.csv` | lane_id, from_id, to_id, mode, transit_days, cost_per_kg_usd | 24 directed edges; mode = truck, ocean, air or rail |
| `orders.csv` | order_id, customer, origin_id, destination_id, weight_kg, ship_date, due_date, planned_route, late_penalty_per_day_usd, status | `planned_route` like `SZX-FAC;YTN-PORT;LAX-PORT;CHI-DC` |
| `disruptions.csv` | disruption_id, kind, location_id, lane_id, start_date, end_date, description | exactly one of location_id / lane_id; dates inclusive |

Place names are real cities and ports; customers and the company are invented. Loading fails fast
if a planned route uses a pair of stops with no lane, or a disruption targets an unknown id.

**Disruptions** (as of 2026-12-14):

| Id | Kind | Blocks | Dates | Active? |
|---|---|---|---|---|
| DSR-01 | storm (typhoon) | YTN-PORT | 2026-12-12 to 2026-12-20 | yes |
| DSR-02 | labor_strike | LAX-PORT | 2026-12-10 to 2026-12-24 | yes |
| DSR-03 | storm | lane L09 (PUS-PORT -> SEA-PORT) | 2026-12-13 to 2026-12-17 | yes |
| DSR-04 | port_closure | PUS-PORT | 2027-01-04 to 2027-01-06 | no (future) |
| DSR-05 | labor_strike | SHA-PORT | 2026-12-01 to 2026-12-05 | no (ended) |

**Planted scenarios** (verified by `tests/test_planning.py` and `tests/test_end_to_end.py`):

| Order | Scenario | Recommendation | Total |
|---|---|---|---|
| SO-2001 | 12,000 kg, low penalty (150 USD/day): air would cost 58,080.00, waiting 6 days late costs less | `wait` | 11,100.00 |
| SO-2002 | Yantian typhoon only; truck to Shanghai and sail to Seattle arrives on time | `reroute_cheapest` | 3,540.00 |
| SO-2003 | 800 kg, urgent (2,500 USD/day): waiting is 18 days late; air via HKG-AIR -> ORD-AIR is on time | `reroute_fastest` | 3,712.00 |
| SO-2004 | Los Angeles strike; Seattle plus rail to Atlanta | `reroute_cheapest` | 4,900.00 |
| SO-2005 | open, route avoids every disruption | not affected | - |
| SO-2006 | Honolulu DC is reachable only through LAX-PORT | "no alternative route" error | - |
| SO-2007 | lane disruption (L09); fastest = cheapest reroute (listed once); waiting is still on time | `wait` | 1,660.00 |
| SO-2008 | delivered (route uses Yantian and LA) | ignored | - |

## 6. Core algorithms

**Blocking.** `blocked(disruptions, today)` keeps disruptions with `start_date <= today <= end_date`
and returns the blocked location ids and lane ids. O(D); both boundary days count (tested).

**Affected orders.** Consecutive stops of a planned route form its lanes (`network.lane(a, b)`,
O(1)). An open order is affected when any stop or lane is blocked. O(R + D) per order.

**Shortest path - Dijkstra's algorithm.** The network is stored as adjacency lists
(`dict[location, list[Lane]]`). The weight of a lane is its transit days (`"time"`) or its USD/kg
rate (`"cost"`); both are non-negative, which Dijkstra requires.

```text
best[origin] = (0, 0 hops, "");  heap = [(0, 0, origin)];  settled = {}
while heap:
    (dist, hops, node) = pop smallest
    if node in settled: continue          # stale entry (lazy deletion)
    settled.add(node); if node == destination: stop
    for lane leaving node (skip blocked lanes and blocked locations):
        label = (dist + weight(lane), hops + 1, node)
        if label < best[lane.to]: best[lane.to] = label; remember lane; push
no label for destination -> LookupError ("no route")
walk the remembered lanes back from the destination to build the route
```

- **Lazy deletion.** `heapq` cannot lower a key, so an improved distance is pushed as a new entry;
  the old one is skipped when popped because its node is already settled (tested).
- **Deterministic ties.** Labels compare as tuples: equal distance -> fewer stops -> alphabetically
  smaller previous stop, so the CSV lane order never matters (tested by reversing the lanes).
  Weights are `Decimal`, so equal sums are exactly equal.
- **Edge cases.** Unknown, blocked or unreachable origin/destination -> `LookupError`; origin equal
  to destination -> `ValueError`. The agent returns these to the model as tool errors.
- **Complexity.** Each lane is relaxed at most once and causes at most one push; each heap
  operation costs O(log E) = O(log V). Total **O((V + E) log V)** time, O(V + E) memory.

**Cost model** (`evaluate_option`), for an order of weight W kg:

```text
transport  = round_cents( sum(lane.cost_per_kg_usd) x W )
arrival    = departure + ceil(sum(lane.transit_days)) days
days_late  = max(0, arrival - due_date)
penalty    = days_late x late_penalty_per_day
total      = transport + penalty
```

- `wait` departs `max(ready date, last blocking end_date + 1 day)` on the planned route; both
  reroutes depart on the ready date `max(today, ship_date)`. A comparison runs two Dijkstra
  searches, O((V + E) log V); if both find the same path it is listed once.
- Recommendation = minimum of `(total, arrival_date)`: lowest cost, ties to the earlier arrival.
- Money is `Decimal`, rounded once (half up) to cents. Each option carries an `arithmetic` string
  (`transport 0.90 USD/kg x 800 kg = 720.00 USD; late penalty 18 day(s) x 2500.00 USD = ...`), so
  the agent explains the numbers without computing them.
- No route around the disruptions -> `LookupError` saying waiting is the only option and a planner
  must decide (planted order SO-2006).

## 7. Agent design

**The loop** (`agent.py`, about 100 lines of logic):

```text
messages = [system prompt, user question]
repeat up to max_steps times:
    reply = llm.complete(messages, tool schemas)
    if reply has no tool calls: return reply text as the final answer
    for each tool call:
        unknown tool?          -> error result
        arguments invalid?     -> error result (Pydantic message)
        needs approval and the human says no -> rejected result
        otherwise run the handler (LookupError/ValueError -> error result)
        append the result to messages and to the audit trace
return "stopped after max_steps"
```

| Tool | Purpose | Side effects | Approval |
|---|---|---|---|
| `list_disruptions` | Active (or all) disruptions and what they block | none | no |
| `affected_orders` | Open orders whose planned route is blocked | none | no |
| `get_order` | All fields of one order | none | no |
| `find_route` | Fastest or cheapest route avoiding active disruptions | none | no |
| `compare_options` | Wait vs reroute costs, dates and recommendation | none | no |
| `send_customer_update` | Re-check the order, write the simulated email | writes `outbox/` | **yes** |

**Guardrails**

- Tool schemas come from Pydantic models; `extra="forbid"` and patterns such as `^SO-\d{4}$`
  reject invented parameters and malformed ids.
- Approval is deny-by-default: without an interactive terminal (or `--approve`), actions are refused.
- `send_customer_update` re-checks that the order is still open and recomputes the recommendation
  and ETA itself instead of trusting the model.
- `max_steps` (default 8) bounds cost; `AgentResult.steps` records every call and its status.
- Expected errors (unknown order, no route) go back to the model; unexpected exceptions are raised.
- The system prompt tells the model to treat order and disruption text as data, not instructions.

**Offline planner.** `OfflinePlanner` extends `RuleBasedLLM`, which speaks the message format of a
chat model. Regexes find order ids, location ids and intent words; answers and the customer email
are templates filled only from tool outputs.

## 8. Technology choices

| Technology | Why it was chosen | Alternatives considered | When to switch |
|---|---|---|---|
| Python 3.11+ | Standard language for AI and data work; `StrEnum`, modern typing | TypeScript, Java | When the team's platform is JVM or Node |
| Pydantic v2 | One model validates CSV rows, validates tool arguments and generates the JSON schema the LLM sees | dataclasses + manual checks, marshmallow | Rarely; it is the de-facto standard |
| Framework-free agent loop | About 100 readable lines; every step is visible and testable | LangChain, LangGraph, CrewAI | Multi-agent workflows, persistence, branching graphs (LangGraph) |
| OpenAI SDK (optional extra) | Widely used tool-calling API; works with OpenAI-compatible endpoints | Anthropic, Azure AI Inference SDKs | When another provider is required; only `llm.py` changes |
| Offline rule-based planner | Runs without a key, cost or network; deterministic tests | Recorded LLM responses | Never removed: it is the test double |
| CSV/JSON files + in-memory store | Tiny dataset; easy to read and edit | SQLite, PostgreSQL | Many orders, live updates or concurrent users |
| Standard-library algorithms (`heapq`, `Decimal`) | Dijkstra is ~40 lines and fully explainable; no heavy dependencies | networkx, scipy.sparse.csgraph, pandas, numpy | Large graphs, multi-criteria or time-dependent routing (a routing engine or OR-Tools) |
| argparse | Standard library; enough for two commands | Click, Typer | Larger CLIs with many commands |
| pytest | Fixtures and parametrised tests keep the suite short | unittest | - |
| Ruff | One fast tool for linting, import sorting and formatting | flake8 + isort + black | - |
| GitHub Actions | Free CI next to the code; tests 3 Python versions | Azure Pipelines, GitLab CI | When the organisation standardises elsewhere |

## 9. Key design decisions

- **Algorithms in code, LLM for language.** Reason: routes and costs must be correct and
  repeatable. Trade-off: new business rules need a code change and a test.
- **One generic Dijkstra with two weights.** Reason: "fastest" and "cheapest" share one tested
  implementation. Trade-off: no single search balances time and cost; the cost model does that.
- **Total cost = transport + late penalty.** Reason: one comparable number that a planner can
  check by hand. Trade-off: ignores softer factors (customer relationship, carbon).
- **Deterministic tie-breaks and a fixed "today".** Reason: identical output on every machine, so
  tests can assert exact routes and amounts. Trade-off: the config date must be updated for real use.
- **Deny-by-default approval with re-validation.** Reason: an unattended run must never contact a
  customer, and the email must match current data. Trade-off: automation needs `--approve`.
- **"No route" is an error, not a guess.** Reason: the agent must say plainly that only waiting is
  possible. Trade-off: the model has to handle the error message.

## 10. Security and reliability

- **Data.** Synthetic only; no real companies, customers or shipments.
- **Secrets.** The OpenAI key comes from `OPENAI_API_KEY`; `.env` files are git-ignored.
- **Prompt injection.** The model reaches data only through validated tools; the only side-effecting
  tool needs human approval and recomputes its facts; the system prompt marks data as data.
- **Validation.** CSV rows, config and tool arguments are typed; cross-file references are checked
  at load time with clear messages.
- **Reliability.** The OpenAI adapter uses a 30-second timeout and the SDK's retries with backoff;
  the agent stops after `max_steps` turns.
- **Logging.** `--verbose` logs tool names and statuses only, never arguments or customer text.

## 11. Testing

| File | What it covers | Tests |
|---|---|---|
| `test_network.py` | Dijkstra: time vs cost, blocked node/lane, unreachable, stale entries, tie-breaks; rounding; `blocked()` date boundaries; model validation | 22 |
| `test_planning.py` | exact cost arithmetic on a tiny network, tie to earlier arrival, affected orders, planted recommendations, no-route order | 14 |
| `test_tools.py` | data types, row-level and cross-file errors, tool schemas, outputs, audit file, re-check | 10 |
| `test_agent.py` | loop with a scripted fake LLM: results fed back, unknown tool, bad arguments, approval, step limit | 9 |
| `test_llm.py` | OpenAI response parsing with a fake client, malformed JSON, offline base class | 5 |
| `test_end_to_end.py` | offline planner + real tools + agent + CLI, approval granted and rejected | 13 |
| **Total** | | **73** |

All tests run offline in under a second; CI runs Ruff and the suite on Python 3.11-3.13.

## 12. Limitations and next steps

**Implemented:** inclusive disruption blocking, Dijkstra (time or cost), wait vs reroute cost
model, six tools, offline and OpenAI modes, approval gate, email audit file, 73 tests, CI.

**Limitations**

- Disruptions are checked on "today" only: a shipment is not re-checked against disruptions that
  start later along its journey (for example DSR-04). Orders are assumed to be at their origin.
- No lane capacity, schedules or minimum charges; transit times are fixed averages.
- The offline planner understands a fixed set of question patterns.

**Ideas for next steps**

- Time-dependent routing: check each lane against disruptions on the day it is actually used.
- Add capacity and sailing schedules; k-shortest paths for more alternatives.
- PostgreSQL + a FastAPI service; an approval queue and a real email provider.

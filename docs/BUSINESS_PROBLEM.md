# Business Problem - Supply Chain Disruption Rerouting AI Agent

Author: Arya Gupta

> Note: synthetic-data portfolio project; it describes a general industry problem, not a specific company.

## 1. The problem in one paragraph

A distributor ships goods along planned routes: a factory, a port or airport, a destination port,
then rail or truck to a distribution center (DC). When a **disruption** happens - a port closes, dock
workers strike, or a storm stops sailings on one lane - some open orders can no longer travel as
planned. Someone must quickly work out which orders are hit, decide for each one whether to **wait**
until the disruption ends or **reroute** it, and tell the customer. Done by hand, this means tracing
routes, searching for alternatives and redoing cost sums in a spreadsheet while the clock is running.
This project is a small tool-calling AI agent that does the tracing, routing and arithmetic with
deterministic code and lets a person approve the customer message.

## 2. Who is affected

The project is set at a fictional electronics distributor, *Summit Electronics Distribution*, that
ships from a factory in Shenzhen to DCs in the United States (all data is synthetic).

| Role | What they need | Pain today |
|---|---|---|
| Logistics planner | A list of hit orders and a clear wait-or-reroute choice for each | Tracing every route by hand against every disruption; comparing options in a spreadsheet |
| Customer-service team | A correct new delivery date and a short explanation to send | Waiting for the planner, then rewriting technical details into a customer message |
| Logistics manager | Consistent decisions and a record of who approved what | Each planner may weigh cost and lateness differently; decisions are hard to audit later |
| Customer (end recipient) | An honest, early update about a delay | Hears about the delay late, or gets a date that changes again |

## 3. How the work is done today

A typical manual process looks like this:

1. Read disruption alerts (port closure, strike, storm) and note the dates and places.
2. Export the open orders and their planned routes.
3. Check every order, stop by stop and lane by lane, against every active disruption.
4. For each hit order, look up alternative routes on a network map or rate sheet.
5. Add up transit days and per-kg rates for each alternative and estimate the arrival date.
6. Estimate how late each option would be and what the late penalty would cost.
7. Pick an option, write a customer email and send it.

Why this is slow, inconsistent or risky:

- **Slow.** Steps 3 to 6 repeat for every order and every alternative, exactly when time matters.
- **Inconsistent.** Two planners can round transit days differently or weigh lateness differently.
- **Error-prone.** A missed lane-level disruption (a storm on one sailing lane, not a whole port)
  is easy to overlook.
- **Risky communication.** An email can go out with a wrong date, or before anyone has checked it.
- **No trail.** It is hard to show later why an order was rerouted and who agreed.

## 4. Why it matters

- **Money.** Rerouting by air is fast but expensive; waiting is cheap but can trigger late
  penalties. Picking the wrong option wastes money either way.
- **Risk.** Missing an affected order means a surprise delay for the customer.
- **Customer experience.** An early, accurate update keeps trust even when the news is bad.
- **Consistency and audit.** Managers want the same rule applied every time and a record of
  each approved action.
- **Staff time.** Planners should spend time on judgement calls, not on adding up lane rates.

## 5. What this project does

| Pain point | How the agent helps | Where in the code |
|---|---|---|
| Finding hit orders by hand | Checks every open order's stops and lanes against disruptions active on "today" | `src/disruption_agent/planning.py` - `affected_orders`, `blocking_disruptions`; tool `affected_orders` |
| Finding alternatives | Fastest or cheapest route that avoids every active disruption (Dijkstra's algorithm) | `src/disruption_agent/network.py` - `Network.shortest_path`; tool `find_route` |
| Inconsistent decisions | One cost model for every order: transport + late penalty, lowest total wins | `src/disruption_agent/planning.py` - `compare_options`, `evaluate_option`; tool `compare_options` |
| Numbers hard to explain | Every option carries its arithmetic as text, so the answer shows the sum | `Option.arithmetic` in `src/disruption_agent/models.py` |
| No route around the disruption | Clear error: waiting is the only option and a planner must decide | `compare_options` raises `LookupError` (planted order SO-2006) |
| Emails sent too early or wrong | Customer update runs only after human approval and re-checks the order first | tool `send_customer_update` in `src/disruption_agent/tools.py`; `Agent._execute` in `agent.py` |
| No audit trail | Every tool call is recorded; the simulated email is saved as JSON | `AgentResult.steps` in `agent.py`; `outbox/customer-update-<order>.json` |
| Bad input data | Rows are validated on load and errors name the file and row | `read_csv`, `DisruptionStore.check_references` in `src/disruption_agent/data.py` |

## 6. A day in the life

It is the fixed "today" of the sample data, 2026-12-14. A typhoon has closed the Port of Yantian
(DSR-01) and a dock strike has stopped the Port of Los Angeles (DSR-02). A planner opens a terminal
and runs `disruption-agent demo`.

First question: *"Which orders are affected by current disruptions?"* The agent calls one tool,
`affected_orders`, and answers (shortened):

```text
6 open order(s) are affected as of 2026-12-14:
  - SO-2003 (Ridgeway Robotics): planned SZX-FAC -> YTN-PORT -> LAX-PORT -> CHI-DC; blocked at YTN-PORT, LAX-PORT by DSR-01, DSR-02
  - SO-2007 (Bluebird Smart Home): planned SHA-PORT -> PUS-PORT -> SEA-PORT -> CHI-DC; blocked at L09 by DSR-03
Not affected: SO-2005.
```

SO-2003 is urgent (late penalty 2,500 USD per day), so the planner asks: *"Should we wait or
reroute order SO-2003?"* The agent calls `compare_options` and shows each option with its sum:

```text
  - wait: ... depart 2026-12-25, arrive 2027-01-15, 18 day(s) late ... total 45720.00 USD
  - reroute_fastest: SZX-FAC -> HKG-AIR -> ORD-AIR -> CHI-DC (truck/air/truck); ... on time
      transport 4.64 USD/kg x 800 kg = 3712.00 USD; late penalty 0 day(s) x 2500.00 USD = 0.00 USD; total 3712.00 USD
  - reroute_cheapest: ... 6 day(s) late ... total 15944.00 USD
  Recommendation: reroute_fastest (total 3712.00 USD, arrives 2026-12-17).
```

Finally: *"Send a customer update for order SO-2003."* The agent drafts the email from the tool
results and asks for approval. In the demo nobody approves, so the trace shows
`send_customer_update(...) -> rejected` and the answer ends with
`Customer update was NOT sent: it needs human approval.` With `--approve` (or by typing `y` at the
prompt) the simulated email is written to `outbox/customer-update-SO-2003.json`.

The same tool also teaches a lesson the other way: for SO-2001 (12,000 kg, 150 USD per day) the
air route would cost 58,080.00 USD, so the cheapest total is to **wait** (11,100.00 USD).

## 7. Why an AI agent

| Deterministic code is responsible for | The LLM (or offline planner) is responsible for |
|---|---|
| Which disruptions are active (`blocked`) | Understanding the planner's question |
| Which orders are affected | Choosing which tool to call, with which arguments |
| Shortest routes (Dijkstra) | Writing the answer in plain English |
| Dates, days late, penalties, totals, recommendation | Drafting the customer message from tool outputs |

- **Why not only a script?** A script answers one fixed question. Planners ask many different
  ones ("cheapest route from X to Y", "should we wait for SO-2001", "notify the customer"). The
  agent maps a free-text question to the right tool calls.
- **Why not only a dashboard?** A dashboard shows data but does not compare options for one order
  or draft a message on request. The tools here could also feed a dashboard later.
- **Why the LLM does no maths.** Routes and costs must be correct and repeatable, so they come
  from tested code. The system prompt tells the model never to invent routes, dates or amounts.
- **Human approval.** The only tool that does something (`send_customer_update`) needs a person to
  say yes. Without a terminal or the `--approve` flag, the default is to refuse.

## 8. How success would be measured

These are KPIs (key performance indicators) a real deployment **would** track. None of them are
measured in this project, which runs only on synthetic data.

- Time from a disruption alert to a complete list of affected orders.
- Share of affected orders with a recorded wait-or-reroute decision within the same shift.
- Late penalties paid on disrupted orders compared with earlier periods.
- On-time delivery rate for orders that were hit by a disruption.
- How often planners override the recommendation, and why (a signal the cost model needs tuning).
- Time between a decision and the customer update being sent.
- Data errors caught at load time instead of during planning.

## 9. Scope, assumptions and limitations

- **Synthetic data only:** 12 locations, 24 lanes, 8 orders and 5 disruptions in `data/`.
  Place names are real cities and ports; the company and customers are invented.
- **Fixed "today".** `data/config.json` sets today to 2026-12-14 so every run gives the same output.
- **Disruptions are checked only against "today".** A route is not re-checked against disruptions
  that start later during the journey (for example DSR-04, a planned Busan closure in January).
- **Every open order is assumed to be at its origin**; shipments already in transit are not modelled.
- **Simple cost model:** fixed average transit days and per-kg rates; no capacity, schedules,
  minimum charges, carbon or customer-relationship factors.
- **Simulated email:** nothing is really sent; the outbox file is the audit record.
- **The offline planner** understands a fixed set of question patterns.
- Not a tool for real operational or shipping decisions.

## 10. Next steps for the business

Ideas only - **none of these are implemented**:

- Time-dependent routing that checks each lane against disruptions on the day it is actually used.
- Lane capacity and sailing schedules, and more alternatives (k-shortest paths).
- Shipments already in transit, using their current position instead of the origin.
- An approval queue for customer-service leads and a real email provider.
- A database and a small web API so several planners can work at once.
- Collect the KPIs above and review planner overrides to tune the penalty rules.

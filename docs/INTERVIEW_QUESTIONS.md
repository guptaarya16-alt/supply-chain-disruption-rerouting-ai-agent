# Interview Questions - Supply Chain Disruption Rerouting AI Agent

Author: Arya Gupta

How to use this guide: practise the answers aloud until you can say them in your own words. Run the demo and the tests before an interview, and open the files mentioned in each answer so you can point at the exact function if someone asks "show me". Only claim what is true for you: before the interview, do the hand checks quoted in the answers yourself (see Q38).

## 1. Elevator pitch (30 seconds)

"I built a small tool-calling AI agent for logistics planners. When a port closes, dock workers strike or a storm stops a sailing lane, it finds the open orders whose planned route is blocked, compares waiting with rerouting using Dijkstra's shortest-path algorithm and a simple cost model - transport cost plus late penalty - and recommends the cheapest total. The LLM only chooses tools and explains; all routes and numbers come from tested Python code. The only action, a customer update, runs only after a human approves it. It works offline with a rule-based planner, has 73 tests and runs in CI on Python 3.11 to 3.13."

## 2. Two-minute walkthrough

"The setting is a fictional electronics distributor shipping from a factory in Shenzhen to US distribution centers. The data is synthetic: 12 locations, 24 directed lanes, 8 orders and 5 disruptions, with 'today' fixed to 2026-12-14 in `data/config.json` so every run is reproducible.

`data.py` loads the CSV and JSON files. Every row is validated by a Pydantic model in `models.py`, and `check_references` makes sure every planned route uses real lanes. The store is in memory.

`network.py` is the graph. Locations are nodes, lanes are edges stored as adjacency lists. `blocked()` returns the locations and lanes blocked by disruptions active today, with inclusive dates. `shortest_path()` is Dijkstra with a heap and deterministic tie-breaks; it can minimise days or cost per kg.

`planning.py` holds the business rules. `affected_orders` checks each open order's stops and lanes. `compare_options` builds three options: wait on the planned route until the disruption ends, the fastest reroute and the cheapest reroute. Each option gets an arrival date, days late, late penalty and total, and the lowest total wins.

`tools.py` wraps this into six tools with typed inputs. `agent.py` is my own small loop: it sends the conversation and tool schemas to the LLM, validates each tool call, asks a human before `send_customer_update`, feeds results back and stops after eight turns at most. The LLM is either the offline `OfflinePlanner` or the OpenAI adapter in `llm.py`. `cli.py` ties it together and prints the trace of every tool call."

## 3. Live demo script

Run from the repository root after `pip install -e ".[dev]"`:

```bash
pytest
disruption-agent demo
```

1. **`pytest`** - point out "73 passed" and that it needs no network or API key.
2. **Demo question 1, "Which orders are affected?"** - one tool call, `affected_orders`. Point out that SO-2007 is blocked by a *lane* (L09), not a port, and that delivered SO-2008 is ignored.
3. **Demo question 2, "Should we wait or reroute order SO-2003?"** - show the three options and the arithmetic line `transport 4.64 USD/kg x 800 kg = 3712.00 USD`. The LLM did not compute it.
4. **Demo question 3, "Send a customer update for order SO-2003."** - the trace shows `send_customer_update(...) -> rejected`, because the demo has no approver. Nothing is written.

Then show variety and the approval path:

```bash
disruption-agent ask "Should we wait or reroute order SO-2001?"
disruption-agent ask "What is the cheapest route from SZX-FAC to CHI-DC?"
disruption-agent --approve ask "Send a customer update for order SO-2004."
```

5. **SO-2001** - waiting wins (11,100.00 USD) because the air route would cost 58,080.00 USD.
6. **Cheapest route** - `find_route` with `optimize="cost"`: SZX-FAC -> SHA-PORT -> SEA-PORT -> CHI-DC.
7. **`--approve`** - the update runs and `outbox/customer-update-SO-2004.json` appears. Open it and show `"simulated": true`, `recommended_option` and `new_eta`.
8. Optional: `disruption-agent ask "Should we wait or reroute order SO-2006?"` - the honest "no alternative route" error.

## 4. Questions and answers

### 4.1 Business and product

**Q1. What problem does this project solve, and for whom?**

**Answer:** It helps logistics planners react to supply chain disruptions such as port closures, strikes and storms. Today a planner would trace each order's route by hand, look for alternatives and redo cost sums in a spreadsheet. My agent finds the affected orders, compares waiting with the fastest and cheapest reroute, and drafts a customer update. Customer-service teams get a correct new date, and managers get consistent rules and an audit trace. All data is synthetic.

**Q2. Why compare three options instead of always rerouting?**

**Answer:** Rerouting is not always better. For SO-2001 (12,000 kg, 150 USD per day late) the air route costs 58,080.00 USD while waiting costs 11,100.00 USD including six days of penalty, so `wait` wins. For SO-2003 (800 kg, 2,500 USD per day) waiting would be 18 days late, so the air route at 3,712.00 USD wins. Comparing `wait`, `reroute_fastest` and `reroute_cheapest` with one formula makes the trade-off visible. These cases are checked by `test_planted_recommendations`.

**Q3. What happens when there is no way around a disruption?**

**Answer:** Order SO-2006 goes to Honolulu, and every path to HNL-DC passes through LAX-PORT, which is on strike. `compare_options` catches the `LookupError` from Dijkstra and raises a new one that says waiting until 2026-12-25 is the only option and a planner must decide. The agent returns it to the model as a tool error, so the answer is honest instead of a guessed route. `test_order_without_alternative_route_is_explained` checks this end to end.

**Q4. Why is the customer email simulated and approval-gated?**

**Answer:** Contacting a customer is the one action with real consequences, so a person must agree. `send_customer_update` is marked `requires_approval=True`; without `--approve` or a "y" at the prompt it is rejected. Even when approved it only writes a JSON file to `outbox/` with `"simulated": true`, which is also the audit record. A real email provider is a future idea.

**Q5. How would a business know the agent helps?**

**Answer:** I did not measure anything, because the data is synthetic. In a real rollout I would track time from a disruption alert to a full list of affected orders, late penalties paid on disrupted orders, how quickly customers get an update, and how often planners override the recommendation. A high override rate would tell me the cost model is missing something.

### 4.2 Architecture and design

**Q6. Walk me through the modules.**

**Answer:** `models.py` has the Pydantic records and results. `data.py` loads and validates files into `DisruptionStore`. `network.py` has the graph, `blocked()` and Dijkstra. `planning.py` has `affected_orders` and `compare_options`. `tools.py` exposes six tools, `agent.py` runs the loop, `llm.py` has the LLM protocol and adapters, `planner.py` is the offline planner, and `cli.py` wires everything together. Dependencies point one way: cli -> agent/tools -> planning -> network -> models.

**Q7. Why does the routing code not know about the agent?**

**Answer:** `network.py` and `planning.py` take plain inputs (orders, a network, disruptions, a date) and return Pydantic models. They never import the agent or the LLM. That means I can test them on tiny hand-made graphs in `test_network.py` and `test_planning.py`, and the same functions could be called from a batch job or a web API without changes.

**Q8. Why an in-memory store instead of a database?**

**Answer:** The data is tiny and read-only, so dictionaries keyed by id are enough. `DisruptionStore` is a small repository: the rest of the code asks it for `order(id)` or `network` instead of reading files, so swapping in a database later would only change `data.py`. The network is a `cached_property`, built once; because the store is read-only the cache never goes stale.

**Q9. How do you validate the input data?**

**Answer:** In two layers. `read_csv` validates each row with a Pydantic model and, on failure, raises `ValueError` naming the file and row, for example `orders.csv row 2`. Then `check_references` checks across files: every planned route must use real lanes, and every disruption must target a known location or lane. Building the `Network` also rejects lanes with unknown locations or two lanes between the same pair. The app fails fast at load time.

**Q10. Why is "today" fixed in a config file?**

**Answer:** Dates decide which disruptions are active, so a real clock would make the output change every day. Fixing `today = 2026-12-14` in `data/config.json` gives the same answer on every machine, which lets tests assert exact routes and amounts like 3712.00. The trade-off is that a real deployment would need to set the date from the clock.

**Q11. How would you add a new tool?**

**Answer:** I would write a `ToolInput` subclass for the arguments, a handler inside `build_tools` in `tools.py`, and add a `Tool(...)` entry with a clear description. The schema is generated automatically from the input model. If it changes anything, I set `requires_approval=True`. Then I add a handler test in `test_tools.py` and, if the offline planner should use it, a rule in `planner.py`.

### 4.3 AI agent and LLM

**Q12. How does tool calling work in your agent?**

**Answer:** Each `Tool` has a name, description, Pydantic input model and handler. `Tool.schema()` turns the input model into an OpenAI "function" schema with `model_json_schema()`, so the JSON schema the LLM sees always matches the validation. On each turn `Agent.run` sends the messages and schemas; if the reply has tool calls, `_execute` validates and runs them and appends a tool message `{"status": ..., "output": ...}`. A reply without tool calls is the final answer.

**Q13. How does the offline planner work?**

**Answer:** `OfflinePlanner` subclasses `RuleBasedLLM`, which speaks the same message format as a real model. `RuleBasedLLM.complete` rebuilds the tool results so far with `observations()` and asks `next_step` what to do. `next_step` uses regexes: an order id plus "wait/reroute" calls `compare_options`; "send/notify" then calls `send_customer_update`; two location ids plus "route" call `find_route`. When it has what it needs, it fills an answer template from tool outputs. Anything else gets a help message.

**Q14. How do you stop the model from inventing numbers?**

**Answer:** The model never computes anything. Routes, dates and costs come from `planning.py`, and each option carries an `arithmetic` string that already shows the sum. The system prompt says "Never invent routes, dates or amounts". The offline planner only fills templates from tool outputs, and `send_customer_update` recomputes the recommendation and ETA itself for the saved record's `subject` and `new_eta` fields instead of trusting the model.

**Q15. Explain the approval gate.**

**Answer:** In `Agent._execute`, after the arguments are validated, a tool with `requires_approval=True` calls the approver with the tool name and arguments. The default approver is `deny_all`. `cli.make_approver` returns auto-approve with `--approve`, an "Approve? [y/N]" prompt in a terminal, or `deny_all` when there is no terminal, so unattended runs never send anything. A refusal becomes a `rejected` step that the model sees. Both paths are tested in `test_agent.py` and `test_end_to_end.py`.

**Q16. Why is there a step limit?**

**Answer:** A confused model could keep calling tools forever and cost money. `Agent` takes `max_steps` (default 8) and counts model turns. If no final answer arrives, `run` returns "Stopped after 8 model turns..." with `stop_reason="max_steps"` and the steps so far. `test_step_limit_stops_a_looping_model` checks it with a scripted LLM, and `max_steps < 1` is rejected as a configuration error.

**Q17. How do you handle prompt injection?**

**Answer:** Disruption descriptions and customer names are free text that reaches the model, so someone could hide instructions there. I limit the damage: the model can only act through tools, every argument is validated (`extra="forbid"` and id patterns like `^SO-\d{4}$`), the only side-effecting tool needs a human, and it re-checks the order itself. The system prompt also says data text is never instructions. It reduces the risk; it does not make injection impossible.

**Q18. How would you switch to another LLM provider?**

**Answer:** The agent depends only on the `LLM` protocol in `llm.py`: `complete(messages, tools)` returns an `LLMReply`. Any OpenAI-compatible endpoint works already by setting `OPENAI_BASE_URL`. For a different API I would write one adapter class that converts its response into `LLMReply` and `ToolCall` objects, and test it with a fake client like `FakeOpenAI` in `test_llm.py`. Nothing else changes.

### 4.4 Algorithms and data structures

**Q19. How is the network stored, and why?**

**Answer:** As a directed graph with adjacency lists: `_adjacency[from_id]` is the list of `Lane` objects leaving a location. Memory is O(V + E), and Dijkstra only looks at the lanes leaving the node it expands. A second dictionary, `_by_pair[(from_id, to_id)]`, gives O(1) lane lookup, which `route_through` and affected-order detection use. Lanes are one-way, so `L03` from SZX-FAC to HKG-AIR does not imply a lane back.

**Q20. Walk me through your Dijkstra implementation.**

**Answer:** `shortest_path` keeps a min-heap of `(distance, hops, node)` from `heapq`, a `best` label per node, an `arrived_by` lane per node and a `settled` set. It pops the smallest entry; if the node is already settled the entry is stale and skipped - that is lazy deletion, because `heapq` cannot decrease a key. Otherwise it settles the node, stops at the destination, and relaxes each outgoing lane unless the lane or its end is blocked. Then it walks `arrived_by` back from the destination to rebuild the path. Time is O((V + E) log V), memory O(V + E).

**Q21. How do you make ties deterministic, and why Decimal weights?**

**Answer:** Each node keeps a label `(distance, hops, previous stop)` and the smaller tuple wins, so equal distance prefers fewer stops, then the alphabetically smaller previous stop. The result never depends on the CSV lane order; a test reverses the lanes to prove it. Weights are `Decimal` because with floats `0.1 + 0.2 != 0.3`, so two equal paths could compare unequal and silently decide a tie.

**Q22. How do `blocked()` and affected-order detection work?**

**Answer:** `blocked(disruptions, today)` keeps disruptions with `start_date <= today <= end_date`, so both ends are inclusive, and returns two frozensets: blocked location ids and blocked lane ids. That is O(D). For an order, `blocking_disruptions` turns consecutive stops into lanes with `pairwise`, puts stops and lane ids into a set, and keeps active disruptions whose target is in it: O(R + D). Delivered orders are skipped. `test_blocked_dates_are_inclusive` checks the day before, the first day, the last day and the day after.

**Q23. Explain the cost model.**

**Answer:** In `evaluate_option`: arrival = departure + ceil(transit days), because goods landing part-way through a day reach the customer the next day. Days late = max(0, arrival - due date); penalty = days late x penalty per day; transport = sum of lane rates x weight, rounded once to cents; total = transport + penalty. `wait` departs the day after the last blocking disruption ends (or later, if the ship date is later); reroutes depart when the order is ready. The lowest total wins, and ties go to the earlier arrival via `min(options, key=(total, arrival_date))`.

**Q24. What are the edge cases and the main known limitation?**

**Answer:** Unknown, blocked or unreachable origin or destination raise `LookupError`; the same origin and destination raise `ValueError`. If fastest and cheapest find the same path, the reroute is listed once. The main limitation is time: disruptions are checked only against the fixed "today". A reroute or a delayed `wait` departure is not re-checked against disruptions that start later in the journey, such as DSR-04, a planned Busan closure in January. Orders are also assumed to be at their origin.

### 4.5 Python and code quality

**Q25. How do you use Pydantic validation?**

**Answer:** Fields have constraints, such as `Field(pattern=r"^SO-\d{4}$")`, `gt=0` for weight and `ge=0` for rates. `Order._split_route` is a `field_validator(mode="before")` that turns `"A;B;C"` into a tuple, and `_route_matches_endpoints` is a `model_validator(mode="after")` that checks the route starts at the origin and ends at the destination. `Disruption._check` requires exactly one of `location_id` or `lane_id` and an end date not before the start. `extra="forbid"` rejects unknown CSV columns and invented tool arguments.

**Q26. Why are your models frozen?**

**Answer:** Loaded records inherit from `Record`, which sets `frozen=True`, so an order or lane cannot be changed by accident after loading. Together with a read-only store, that is why caching the network is safe. The agent's `Tool`, `Step`, `ToolCall`, `LLMReply` and `Observation` are frozen dataclasses for the same reason: an audit record should not change after it is created.

**Q27. Where do you use enums and `Literal`?**

**Answer:** `StrEnum` classes in `models.py` - `LocationKind`, `Mode`, `DisruptionKind` and `OptionName` - give a fixed set of valid values that still serialise as plain strings in JSON. `Literal` is used for small closed sets: `status: Literal["open", "delivered"]`, `Weight = Literal["time", "cost"]`, `StepStatus = Literal["ok", "error", "rejected"]` and `optimize` in `RouteInput`, which also shows up as an enum in the tool schema.

**Q28. Where do you use closures and decorators?**

**Answer:** `build_tools(store, outbox)` defines each handler inside the function, so the handlers remember `store`, `outbox` and `today` without globals; tests build tools over a temporary folder. `cli.make_approver` returns a lambda or the inner `ask_human` function, also closures. Decorators I use are `@dataclass`, `@cached_property`, `@property`, `@classmethod`, `@abstractmethod` and Pydantic's `@field_validator` and `@model_validator`. I use generator expressions, for example in `sum(...)` in `build_route`, but no `yield` functions.

**Q29. What is your error-handling strategy?**

**Answer:** Expected, user-facing problems are `LookupError` (unknown order, no route) or `ValueError` (delivered order, bad input), with clear messages. `Agent._execute` turns these, plus unknown tools and Pydantic validation errors, into `error` steps the model can react to. Anything else propagates, because hiding a bug would be worse than crashing. Malformed JSON from the model is wrapped as `{"_invalid_json": raw}` by `parse_arguments`, which then fails validation cleanly. Data errors fail fast at load time.

**Q30. How do you use type hints beyond simple types?**

**Answer:** `LLM` is a `typing.Protocol`, so any object with a matching `complete` method works without inheritance - the fake LLMs in the tests rely on that. `read_csv` uses a `TypeVar` bound to `BaseModel`, so `read_csv(path, Order)` returns `list[Order]`. `Self` types the model validators, and aliases like `Approver = Callable[[str, dict[str, Any]], bool]` document intent. Ruff targets Python 3.11 and enforces modern syntax.

### 4.6 Testing and reliability

**Q31. What do your tests cover?**

**Answer:** 73 tests in six files: `test_network.py` (22) for Dijkstra, blocking dates and rounding; `test_planning.py` (14) for exact cost arithmetic and every planted scenario; `test_tools.py` (10) for loading, schemas and the outbox file; `test_agent.py` (9) for the loop; `test_llm.py` (5) for the OpenAI adapter; `test_end_to_end.py` (13) for planner + tools + agent + CLI. They run in about half a second.

**Q32. How do you test the agent without calling a real LLM?**

**Answer:** In `test_agent.py`, `ScriptedLLM` plays back pre-written replies and records each conversation, so I can test unknown tools, invalid arguments, approval and the step limit exactly. In `test_llm.py`, `FakeOpenAI` mimics the small part of the client the adapter uses, built from `SimpleNamespace`. The end-to-end tests use the real `OfflinePlanner`, which is deterministic.

**Q33. How do you keep the tests deterministic?**

**Answer:** "Today" is fixed, ties in Dijkstra are broken by a fixed rule, money is `Decimal`, and the offline planner is pure keyword rules. Side effects go to pytest's `tmp_path`, and the CLI tests replace `sys.stdin` so approvals are denied instead of waiting for input. The only time-dependent value is `sent_at` in the outbox file, which no test asserts on.

**Q34. What does CI do?**

**Answer:** `.github/workflows/ci.yml` runs on pushes to `main` and on pull requests, on Ubuntu with Python 3.11, 3.12 and 3.13. Each job installs `.[dev]`, runs `ruff check .` and `ruff format --check .`, runs `pytest --cov=disruption_agent --cov-report=term-missing`, and finally runs `disruption-agent demo` as a smoke test. Permissions are read-only.

### 4.7 Scaling and next steps

**Q35. How would this scale to a much larger network and many orders?**

**Answer:** Dijkstra is O((V + E) log V) per search, which is fine for thousands of nodes. Each comparison runs two searches, so many orders sharing an origin could reuse one search tree. The bigger limits are the in-memory store and single process: I would move data to PostgreSQL and run comparisons in a batch job. For very large or time-dependent problems I would look at a routing engine instead of hand-written code.

**Q36. What would you change to run this in production?**

**Answer:** Load data from real systems into a database, set "today" from the clock, and expose the tools through a small web API. Approvals would move to a queue with user identity, so the audit shows who approved. The simulated outbox would become a real email provider, with the same re-check before sending. I would add structured logging that, like `--verbose` today, records tool names and statuses but no customer text, and rate limits on LLM calls.

**Q37. How would you fix the "fixed today" limitation?**

**Answer:** I would make routing time-dependent: while Dijkstra expands a node, it knows the arrival day there, so each lane could be checked against disruptions active on the day it is actually used. The label would carry the current date, and `blocked()` would be called per lane per day instead of once. The `wait` option would also re-check its departure window. I would add tests around DSR-04, which starts in January.

### 4.8 Tough and behavioural questions

**Q38. Did you use AI tools to build this project?**

**Answer:** Yes, and I am open about it. I built this project with an AI coding assistant, which generated much of the code and documentation from my requirements, and the commits carry a "Co-authored-by: Copilot" trailer. What I own is the understanding and the checking: I read every module, ran the tests and the demo, and verified key results myself. For example, I checked the SO-2003 numbers by hand: 0.05 + 0.60 + 0.25 = 0.90 USD/kg x 800 kg = 720.00, plus 18 days x 2,500 = 45,000, total 45,720.00 - exactly what `test_so_2003_options_in_detail` asserts. I also ran the demo with no approver and confirmed the update is `rejected` and the outbox stays empty, which `test_cli_demo_runs_every_question` also checks. I am happy to change something live, for example add a disruption to `data/disruptions.csv` and show how the list of affected orders changes.

**Q39. What was the hardest part?**

**Answer:** Making the output deterministic and explainable at the same time. Without care, two equal-length paths could be chosen differently depending on lane order or float rounding. The `(distance, hops, previous stop)` label and `Decimal` weights prevent that, and tests reverse the lane list and force a stale heap entry to prove it. Designing the planted scenarios also needed careful arithmetic, so that each option - wait, cheapest and fastest - wins for at least one order.

**Q40. What are the main limitations?**

**Answer:** Disruptions are checked only on the fixed "today", not on the day each lane is used. Orders are assumed to be at their origin. Transit times and rates are fixed averages with no capacity or schedules. The offline planner understands only a fixed set of question patterns. The email body comes from the model; the saved record recomputes the ETA, but the body text itself is not cross-checked. And the data is synthetic.

**Q41. What would you improve first?**

**Answer:** Time-dependent routing, because it is the limitation most likely to give a wrong answer: a reroute through Busan could look fine today but run into DSR-04 in January. After that I would check the customer message body against the recomputed ETA before saving, so the email and the audit fields cannot disagree.

**Q42. Why should a planner trust the output?**

**Answer:** Every number is produced by tested, deterministic code and shown with its arithmetic, so a planner can check it by hand. The trace lists every tool call and its status. Exact routes and totals for every planted order are pinned by tests. When there is no safe answer, such as SO-2006, the agent says so instead of guessing. And nothing reaches a customer without a human saying yes.

## 5. Live coding practice

### Exercise 1 - Build an adjacency list

**Problem:** Given location ids and lanes `(lane_id, from_id, to_id)`, build a directed adjacency list `{location: [(lane_id, to_id), ...]}`. Every location must appear, even with no outgoing lanes. Raise `ValueError` if a lane uses an unknown location.

**Example:** lanes `L01 SZX-FAC->YTN-PORT`, `L03 SZX-FAC->HKG-AIR` -> `{"SZX-FAC": [("L01", "YTN-PORT"), ("L03", "HKG-AIR")], "YTN-PORT": [], "HKG-AIR": []}`.

**Hints:** start with `{loc: [] for loc in locations}`; append only to the `from_id` list.

**Solution:**

```python
def build_adjacency(locations, lanes):
    adjacency = {location: [] for location in locations}
    for lane_id, from_id, to_id in lanes:
        for end in (from_id, to_id):
            if end not in adjacency:
                raise ValueError(f"Lane {lane_id} uses unknown location {end}.")
        adjacency[from_id].append((lane_id, to_id))
    return adjacency


locations = ["SZX-FAC", "YTN-PORT", "HKG-AIR", "LAX-PORT", "CHI-DC"]
lanes = [
    ("L01", "SZX-FAC", "YTN-PORT"),
    ("L03", "SZX-FAC", "HKG-AIR"),
    ("L05", "YTN-PORT", "LAX-PORT"),
    ("L13", "LAX-PORT", "CHI-DC"),
]
graph = build_adjacency(locations, lanes)
assert graph["SZX-FAC"] == [("L01", "YTN-PORT"), ("L03", "HKG-AIR")]
assert graph["CHI-DC"] == []  # a node with no outgoing lanes is still in the graph
assert graph["HKG-AIR"] == []  # directed: L03 goes out of SZX-FAC, not back
try:
    build_adjacency(["A"], [("L01", "A", "X")])
    raise AssertionError("expected ValueError")
except ValueError as exc:
    assert "unknown location X" in str(exc)
```

**Complexity:** O(V + E) time and memory.

**Common mistakes:** adding the reverse edge (lanes are one-way); forgetting nodes with no outgoing lanes, which later causes a `KeyError`; silently accepting unknown ids.

### Exercise 2 - Reachability with BFS, avoiding blocked locations

**Problem:** Return the set of locations reachable from `origin` without passing through any blocked location. A blocked origin reaches nothing.

**Example:** with YTN-PORT and LAX-PORT blocked, HNL-DC is not reachable from SZX-FAC (like order SO-2006), but CHI-DC is, via HKG-AIR or SHA-PORT.

**Hints:** breadth-first search (BFS) with `collections.deque`; mark nodes as seen when you push them, not when you pop them.

**Solution:**

```python
from collections import deque


def reachable(adjacency, origin, blocked):
    if origin in blocked:
        return set()
    seen = {origin}
    queue = deque([origin])
    while queue:
        node = queue.popleft()
        for nxt in adjacency.get(node, []):
            if nxt not in seen and nxt not in blocked:
                seen.add(nxt)
                queue.append(nxt)
    return seen


adjacency = {
    "SZX-FAC": ["YTN-PORT", "SHA-PORT", "HKG-AIR"],
    "YTN-PORT": ["LAX-PORT", "SEA-PORT"],
    "SHA-PORT": ["LAX-PORT", "SEA-PORT"],
    "HKG-AIR": ["ORD-AIR"],
    "ORD-AIR": ["CHI-DC"],
    "LAX-PORT": ["CHI-DC", "HNL-DC"],
    "SEA-PORT": ["CHI-DC"],
}
blocked = {"YTN-PORT", "LAX-PORT"}
result = reachable(adjacency, "SZX-FAC", blocked)
assert result == {"SZX-FAC", "SHA-PORT", "HKG-AIR", "SEA-PORT", "ORD-AIR", "CHI-DC"}
assert "HNL-DC" not in result  # Honolulu is only reachable through LAX-PORT
assert "HNL-DC" in reachable(adjacency, "SZX-FAC", set())
assert reachable(adjacency, "LAX-PORT", blocked) == set()  # blocked origin
```

**Complexity:** O(V + E) time, O(V) memory.

**Common mistakes:** using a list with `pop(0)` (O(n) per pop); marking seen on pop, which pushes duplicates; forgetting to check whether the origin itself is blocked.

### Exercise 3 - Dijkstra shortest distances

**Problem:** Given `{node: [(neighbour, weight), ...]}` with non-negative weights, return the shortest distance from `origin` to every reachable node. Use `heapq` with lazy deletion.

**Example:** A->C 10, A->B 1, B->C 1, C->D 20 -> `{"A": 0, "B": 1, "C": 2, "D": 22}`.

**Hints:** push `(distance, node)`; when a better distance is found, push again; when you pop a node that is already settled, skip it.

**Solution:**

```python
import heapq


def dijkstra(adjacency, origin):
    dist = {origin: 0}
    heap = [(0, origin)]
    settled = set()
    while heap:
        d, node = heapq.heappop(heap)
        if node in settled:
            continue  # stale entry (lazy deletion)
        settled.add(node)
        for nxt, weight in adjacency.get(node, []):
            new = d + weight
            if nxt not in dist or new < dist[nxt]:
                dist[nxt] = new
                heapq.heappush(heap, (new, nxt))
    return dist


# C is first pushed with 10, then improved to 2 via B; the (10, "C") entry becomes stale.
graph = {
    "A": [("C", 10), ("B", 1)],
    "B": [("C", 1)],
    "C": [("D", 20)],
    "E": [],
}
distances = dijkstra(graph, "A")
assert distances == {"A": 0, "B": 1, "C": 2, "D": 22}
assert "E" not in distances  # unreachable nodes have no distance
assert dijkstra(graph, "D") == {"D": 0}
```

**Complexity:** O((V + E) log V) time, O(V + E) memory (the heap can hold one entry per edge).

**Common mistakes:** not skipping stale entries (wrong results or extra work); using Dijkstra with negative weights; using a plain list and `min()` instead of a heap (O(V^2)).

### Exercise 4 - Dijkstra with path reconstruction and blocked lanes

**Problem:** Lanes are `(lane_id, from_id, to_id, weight)` with weights as strings. Return the stops of the shortest path and its total as a `Decimal`, skipping blocked locations and blocked lane ids. Break ties like the project: `(distance, hops, previous stop)`. Raise `LookupError` when there is no route and `ValueError` when origin equals destination.

**Example:** with YTN-PORT and LAX-PORT blocked, the fastest SZX-FAC -> CHI-DC route is `SZX-FAC, HKG-AIR, ORD-AIR, CHI-DC` (3.0 days); also blocking lane L11 gives the 20.0-day route through SHA-PORT and SEA-PORT.

**Hints:** store `arrived_by[node] = lane` whenever a label improves; walk it back from the destination and reverse the list.

**Solution:**

```python
import heapq
from decimal import Decimal


def shortest_path(lanes, origin, destination, blocked_nodes=frozenset(), blocked_lanes=frozenset()):
    """lanes: (lane_id, from_id, to_id, weight as str). Returns (stops, total weight)."""
    adjacency = {}
    for lane_id, a, b, w in lanes:
        adjacency.setdefault(a, []).append((lane_id, a, b, Decimal(w)))
    if origin in blocked_nodes or destination in blocked_nodes:
        raise LookupError("No route: origin or destination is blocked.")
    if origin == destination:
        raise ValueError("Origin and destination are the same location.")
    best = {origin: (Decimal(0), 0, "")}  # label = (distance, hops, previous stop)
    arrived_by = {}
    heap = [(Decimal(0), 0, origin)]
    settled = set()
    while heap:
        dist, hops, node = heapq.heappop(heap)
        if node in settled:
            continue
        settled.add(node)
        if node == destination:
            break
        for lane in adjacency.get(node, []):
            lane_id, _, nxt, weight = lane
            if nxt in settled or nxt in blocked_nodes or lane_id in blocked_lanes:
                continue
            label = (dist + weight, hops + 1, node)
            if nxt not in best or label < best[nxt]:
                best[nxt] = label
                arrived_by[nxt] = lane
                heapq.heappush(heap, (label[0], label[1], nxt))
    if destination not in settled:
        raise LookupError(f"No route from {origin} to {destination}.")
    stops = [destination]
    while stops[-1] != origin:
        stops.append(arrived_by[stops[-1]][1])  # follow the predecessor lane backwards
    return stops[::-1], best[destination][0]


# Transit days of real lanes from data/lanes.csv.
LANES = [
    ("L01", "SZX-FAC", "YTN-PORT", "0.5"),
    ("L02", "SZX-FAC", "SHA-PORT", "3.0"),
    ("L03", "SZX-FAC", "HKG-AIR", "0.5"),
    ("L05", "YTN-PORT", "LAX-PORT", "16.0"),
    ("L08", "SHA-PORT", "SEA-PORT", "13.0"),
    ("L11", "HKG-AIR", "ORD-AIR", "2.0"),
    ("L13", "LAX-PORT", "CHI-DC", "4.0"),
    ("L16", "SEA-PORT", "CHI-DC", "4.0"),
    ("L19", "ORD-AIR", "CHI-DC", "0.5"),
]
blocked = frozenset({"YTN-PORT", "LAX-PORT"})
stops, days = shortest_path(LANES, "SZX-FAC", "CHI-DC", blocked)
assert stops == ["SZX-FAC", "HKG-AIR", "ORD-AIR", "CHI-DC"]
assert days == Decimal("3.0")
stops, days = shortest_path(LANES, "SZX-FAC", "CHI-DC", blocked, frozenset({"L11"}))
assert (stops, days) == (["SZX-FAC", "SHA-PORT", "SEA-PORT", "CHI-DC"], Decimal("20.0"))

# Equal-length paths: the smaller previous stop wins, whatever the lane order.
square = [
    ("L01", "A", "B", "1"),
    ("L02", "B", "D", "1"),
    ("L03", "A", "C", "1"),
    ("L04", "C", "D", "1"),
]
assert shortest_path(square, "A", "D")[0] == ["A", "B", "D"]
assert shortest_path(square[::-1], "A", "D")[0] == ["A", "B", "D"]
try:
    shortest_path(LANES, "SZX-FAC", "CHI-DC", blocked, frozenset({"L11", "L08"}))
    raise AssertionError("expected LookupError")
except LookupError as exc:
    assert "No route" in str(exc)
```

**Complexity:** O((V + E) log V) time, O(V + E) memory; path rebuild is O(path length).

**Common mistakes:** storing only the previous node (with parallel lanes you lose which lane was used); forgetting to reverse the path; using floats so equal sums compare unequal; checking blocked lanes but not a blocked destination.

### Exercise 5 - Wait versus reroute with late penalties

**Problem:** For an order (weight, due date, penalty per day), evaluate options given departure date, transit days and rate per kg. Arrival = departure + ceil(transit days); days late = max(0, arrival - due); total = rate x weight (rounded to cents) + days late x penalty. Recommend the lowest total; ties go to the earlier arrival.

**Example:** order SO-2003 (800 kg, due 2026-12-28, 2,500 USD per day): wait 45720.00, reroute_fastest 3712.00, reroute_cheapest 15944.00 -> `reroute_fastest`.

**Hints:** use `math.ceil`, `timedelta` and `Decimal`; `min` with a tuple key handles the tie rule.

**Solution:**

```python
import math
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def evaluate(name, departure, transit_days, rate_per_kg, order):
    arrival = departure + timedelta(days=math.ceil(transit_days))
    days_late = max(0, (arrival - order["due"]).days)
    transport = money(Decimal(rate_per_kg) * order["weight_kg"])
    penalty = money(days_late * order["penalty_per_day"])
    return {"name": name, "arrival": arrival, "days_late": days_late, "total": transport + penalty}


def recommend(options):
    return min(options, key=lambda o: (o["total"], o["arrival"]))


# Order SO-2003 from data/orders.csv: 800 kg, due 2026-12-28, 2500 USD per day late.
order = {"weight_kg": Decimal("800"), "due": date(2026, 12, 28), "penalty_per_day": Decimal("2500")}
today = date(2026, 12, 14)
options = [
    evaluate("wait", date(2026, 12, 25), 20.5, "0.90", order),  # strike ends 12-24
    evaluate("reroute_fastest", today, 3.0, "4.64", order),
    evaluate("reroute_cheapest", today, 20.0, "1.18", order),
]
assert [(o["name"], o["days_late"], str(o["total"])) for o in options] == [
    ("wait", 18, "45720.00"),
    ("reroute_fastest", 0, "3712.00"),
    ("reroute_cheapest", 6, "15944.00"),
]
assert options[0]["arrival"] == date(2027, 1, 15)  # 20.5 days rounds up to 21
assert recommend(options)["name"] == "reroute_fastest"

# Equal totals: the earlier arrival wins.
free = {"weight_kg": Decimal("100"), "due": date(2027, 1, 31), "penalty_per_day": Decimal("0")}
tie = [
    evaluate("wait", date(2026, 12, 17), 2, "0.60", free),
    evaluate("reroute", today, 2, "0.60", free),
]
assert recommend(tie)["name"] == "reroute"
```

**Complexity:** O(k) for k options.

**Common mistakes:** rounding transit days down (`int(20.5)` gives 20, one day too early); allowing negative days late for early arrivals; using floats for money; rounding each lane rate separately instead of once at the end; forgetting the tie rule.

## 6. Key facts to remember

| Fact | Value |
|---|---|
| Tests | 73 (network 22, planning 14, tools 10, agent 9, llm 5, end-to-end 13) |
| Tools | 6; only `send_customer_update` needs approval |
| Data | 12 locations, 24 directed lanes, 8 orders (7 open, 1 delivered), 5 disruptions |
| Fixed "today" | 2026-12-14 (`data/config.json`); 3 disruptions active, 6 orders affected |
| Lane modes | truck, ocean, air, rail |
| Planted results | SO-2001 wait 11,100.00; SO-2002 reroute_cheapest 3,540.00; SO-2003 reroute_fastest 3,712.00; SO-2004 reroute_cheapest 4,900.00; SO-2007 wait 1,660.00; SO-2006 no route |
| Algorithms | `blocked()` O(D); affected check O(R + D) per order; Dijkstra O((V + E) log V) |
| Cost rule | total = transport + late penalty; lowest total wins, ties to earlier arrival |
| Agent step limit | `max_steps = 8` model turns |
| OpenAI adapter | default model `gpt-4.1-mini`, 30 s timeout, `max_retries=2` |
| Tool limits | `weight_kg` 1-100,000 (default 1,000); message 1-1,000 characters |
| Python | 3.11+; CI matrix 3.11, 3.12, 3.13 |
| Runtime dependencies | 1 (`pydantic>=2.7`); optional `openai>=1.40` |
| Demo questions | 3 (affected orders, wait or reroute SO-2003, send update SO-2003) |

## 7. Glossary

| Term | Meaning |
|---|---|
| Disruption | An event (port closure, labor strike, storm) that blocks one location or one lane for a date range |
| Lane | A one-way transport link between two locations, with a mode, transit days and a USD/kg rate |
| Distribution center (DC) | A warehouse that receives goods and ships them to customers |
| Planned route | The stops an order was meant to travel through, for example `SZX-FAC;YTN-PORT;LAX-PORT;CHI-DC` |
| Inclusive dates | Both the start date and the end date count as blocked days |
| Late penalty | The cost per day an order arrives after its due date |
| Rerouting | Sending an order on a different route that avoids the disruption |
| Directed graph | Nodes connected by one-way edges; here locations and lanes |
| Adjacency list | For each node, the list of edges leaving it |
| Dijkstra's algorithm | Finds shortest paths in a graph with non-negative edge weights using a priority queue |
| Lazy deletion | Leaving outdated heap entries in place and skipping them when popped |
| Tool calling | An LLM asks the program to run a named function with JSON arguments |
| Human in the loop | A person must approve an action before the agent can perform it |
| Prompt injection | Text in the data that tries to give the model instructions |

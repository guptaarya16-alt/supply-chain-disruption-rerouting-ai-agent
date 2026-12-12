# Tech Stack - Supply Chain Disruption Rerouting AI Agent

Author: Arya Gupta

The stack is deliberately small: Python, its standard library and **one runtime dependency,
Pydantic**. Routing (Dijkstra), the cost model and the agent loop are written by hand so that every
step can be read, tested and explained. The OpenAI SDK is an optional extra used only for
`--llm openai`.

## 1. At a glance

| Layer | Technology | Used for | Where in the code |
|---|---|---|---|
| Language | Python 3.11+ | Everything | `src/disruption_agent/` |
| Algorithms | Standard library (`heapq`, `decimal`, `math`, `datetime`, `itertools`) | Dijkstra, money, dates | `network.py`, `planning.py`, `models.py` |
| Validation | Pydantic v2 | Data rows, tool arguments, tool JSON schemas | `models.py`, `agent.py`, `tools.py` |
| Agent | Framework-free loop | Tool calling, approval gate, step limit, trace | `agent.py` |
| LLM (optional) | OpenAI Python SDK | Real model via Chat Completions tool calling | `llm.py` - `OpenAIChat` |
| LLM (default) | Offline rule-based planner | Runs without a key; test double | `planner.py`, `llm.py` - `RuleBasedLLM` |
| Data | CSV + JSON files, in-memory store | Locations, lanes, orders, disruptions, config | `data/`, `data.py` - `DisruptionStore` |
| CLI | `argparse` | `disruption-agent ask` / `demo` | `cli.py` |
| Packaging | `pyproject.toml`, setuptools, src layout | Install and console script | `pyproject.toml` |
| Testing | pytest, pytest-cov | 73 tests, coverage | `tests/` |
| Lint/format | Ruff | Lint rules and formatting check | `pyproject.toml` `[tool.ruff]` |
| CI | GitHub Actions | Ruff + tests + CLI smoke test on 3.11-3.13 | `.github/workflows/ci.yml` |
| License | MIT | Open reuse | `LICENSE` |

## 2. Each technology and why it is used

### Python 3.11+

- **What it is:** the programming language; `requires-python = ">=3.11"` in `pyproject.toml`.
- **Why this project uses it:** common language for AI and data work, and 3.11 adds features the
  code relies on: `enum.StrEnum` (`Mode`, `OptionName`), `typing.Self` (Pydantic validators) and
  `datetime.UTC` (timestamp of the simulated email).
- **Where it is used:** every file in `src/disruption_agent/` and `tests/`.
- **Alternatives considered:** TypeScript or Java - both fine, but Python is the usual choice for
  LLM tooling and short algorithm code.
- **Trade-offs and limits:** slower than compiled languages; irrelevant for 12 locations and 24 lanes.
- **When I would switch:** if the team's platform is JVM or Node, or routing becomes CPU-bound at scale.

### Python standard library

- **What it is:** modules that ship with Python. Every one listed here is imported in `src/`.
- **Why this project uses it:** the algorithms are small, so no extra packages are needed.
- **Where it is used:**

| Group | Modules | What they do in this project |
|---|---|---|
| Algorithms | `heapq` | Min-heap priority queue for Dijkstra (`Network.shortest_path`) |
| | `math` | `math.ceil` rounds transit days up to whole days (`evaluate_option`) |
| | `itertools.pairwise` | Turns stops `A, B, C` into lanes `(A, B), (B, C)` (`network.py`, `planning.py`, `data.py`) |
| Numbers and dates | `decimal` | Exact money and edge weights; `ROUND_HALF_UP` to cents (`money`) |
| | `datetime` | `date`, `timedelta` for arrival dates; `datetime.now(UTC)` for `sent_at` |
| Data and files | `csv`, `json`, `pathlib` | Read CSV/JSON in `data.py`; write the outbox JSON; tool messages |
| Structure | `dataclasses`, `functools.cached_property`, `abc`, `enum` | `Tool`, `Step`, `AgentResult`, `DisruptionStore`; network built once; `RuleBasedLLM` base; enums |
| Typing | `typing`, `collections.abc`, `__future__.annotations` | `Literal`, `Protocol`, `TypeVar`, `Self`, `Any`; `Iterable`, `Sequence`, `Callable` |
| Program | `argparse`, `logging`, `os`, `sys`, `re` | CLI parsing; `--verbose` logs; env vars; `isatty` check; keyword rules in `planner.py` |

- **Alternatives considered:** networkx for graphs, pandas for tables (see section 3).
- **Trade-offs and limits:** I maintain and test the Dijkstra code myself (22 tests in `test_network.py`).
- **When I would switch:** for large or time-dependent routing problems.

### Pydantic v2

- **What it is:** a data-validation library that checks types and rules when an object is created.
- **Why this project uses it:** one model does three jobs - validates CSV rows, validates the
  arguments an LLM sends to a tool, and generates the JSON schema the LLM sees.
- **Where it is used:** `models.py` (`Record` with `frozen=True, extra="forbid"`, field patterns
  such as `^SO-\d{4}$`, `field_validator` and `model_validator`); `agent.py` (`ToolInput`,
  `model_json_schema()`, `pydantic_core.to_jsonable_python` for tool outputs); `tools.py` inputs.
- **Alternatives considered:** dataclasses plus hand-written checks; marshmallow.
- **Trade-offs and limits:** an extra dependency and some learning curve (`mode="before"` vs `"after"`).
- **When I would switch:** rarely; it is the common choice for typed data in Python.

### Framework-free agent loop

- **What it is:** one file, `agent.py` (about 100 lines of logic): send messages and tool schemas to the LLM, run the
  requested tools, feed results back, stop on a text answer or after `max_steps`.
- **Why this project uses it:** every step (validation, approval, errors, trace) is visible and
  covered by 9 tests in `test_agent.py`.
- **Where it is used:** `Agent.run`, `Agent._execute`, `Tool.schema`, `deny_all`.
- **Alternatives considered:** LangChain, LangGraph, CrewAI, OpenAI Agents SDK. They add
  abstractions, dependencies and version churn that a six-tool, single-agent project does not need.
- **Trade-offs and limits:** no built-in memory, streaming, persistence or multi-agent support.
- **When I would switch:** LangGraph for branching workflows with saved state; an agents SDK for
  multi-agent hand-offs or hosted tracing.

### OpenAI Python SDK (optional) and OpenAI-compatible endpoints

- **What it is:** the official client for the OpenAI API; installed only with `pip install -e ".[llm]"`.
- **Why this project uses it:** Chat Completions tool calling is a widely used format, and the tool
  schemas from `Tool.schema()` already use it.
- **Where it is used:** `llm.py` - `OpenAIChat` imports `openai` lazily inside `__init__`, so
  offline mode never needs it. It uses a 30-second timeout and `max_retries=2`. The model comes from
  the argument, then `OPENAI_MODEL`, then `gpt-4.1-mini`. The SDK reads `OPENAI_API_KEY` and
  `OPENAI_BASE_URL` from the environment, so any OpenAI-compatible endpoint works.
- **Alternatives considered:** other provider SDKs.
- **Trade-offs and limits:** costs money, needs a network and gives non-deterministic answers.
- **When I would switch:** if another provider is required - only `llm.py` changes, because the
  agent depends on the `LLM` protocol (`complete(messages, tools) -> LLMReply`).

### Offline rule-based planner

- **What it is:** `OfflinePlanner` (`planner.py`) extends `RuleBasedLLM` (`llm.py`). Regexes find
  order ids, location ids and intent words, then pick the next tool or fill an answer template.
- **Why this project uses it:** the demo, CI and tests run with no key, no cost and the same output.
- **Where it is used:** default `--llm offline` in `cli.py`; `test_end_to_end.py`.
- **Alternatives considered:** recorded real LLM responses (brittle when prompts change).
- **Trade-offs and limits:** understands a fixed set of question patterns only.
- **When I would switch:** never removed; it stays as the deterministic test double.

### CSV/JSON files and an in-memory store

- **What it is:** five files in `data/` loaded into `DisruptionStore` (dictionaries keyed by id).
- **Why this project uses it:** tiny dataset that is easy to read and edit in any editor.
- **Where it is used:** `data.py` - `read_csv` (row-level errors like `orders.csv row 2: ...`),
  `load_store`, `check_references`, `DisruptionStore.order`, cached `network` property.
- **Alternatives considered:** SQLite or PostgreSQL.
- **Trade-offs and limits:** read-only, single process, everything in memory.
- **When I would switch:** many orders, live updates or several users at once.

### Packaging: pyproject.toml, setuptools, src layout, console script

- **What it is:** standard Python packaging metadata, built with setuptools (`>=77`).
- **Why this project uses it:** `pip install -e .` gives a `disruption-agent` command
  (`[project.scripts] disruption-agent = "disruption_agent.cli:main"`). The src layout
  (`src/disruption_agent/`) makes tests import the installed package, not a stray local folder.
- **Where it is used:** `pyproject.toml`; `pythonpath = ["src"]` lets pytest run before installing.
- **Alternatives considered:** Poetry, uv, Hatch.
- **Trade-offs and limits:** no lock file, so dependency versions are minimums only.
- **When I would switch:** a lock file tool if this became a deployed service.

### pytest and pytest-cov

- **What it is:** test runner and coverage plugin.
- **Why this project uses it:** fixtures (`sample_store`, `tmp_path`, `monkeypatch`) and
  `@pytest.mark.parametrize` keep 73 tests short.
- **Where it is used:** `tests/` (6 test files + `conftest.py`); CI runs `pytest --cov=disruption_agent`.
- **Alternatives considered:** `unittest` (more boilerplate).
- **Trade-offs and limits:** coverage shows lines run, not whether the asserts are meaningful.
- **When I would switch:** no reason to.

### Ruff

- **What it is:** a fast linter and formatter.
- **Why this project uses it:** one tool replaces several (pyflakes, isort, pyupgrade, bugbear, black).
- **Where it is used:** `[tool.ruff]` with `line-length = 100`, `target-version = "py311"` and rule
  sets `E, F, W, I, B, UP, SIM, RUF`; CI runs `ruff check .` and `ruff format --check .`.
- **Alternatives considered:** flake8 + isort + black.
- **Trade-offs and limits:** no type checking (mypy or pyright would add that).
- **When I would switch:** I would add a type checker rather than replace Ruff.

### GitHub Actions

- **What it is:** CI (continuous integration) that runs on every push to `main` and every pull request.
- **Why this project uses it:** proves the code works on a clean machine and on Python 3.11, 3.12
  and 3.13 (a matrix of three jobs).
- **Where it is used:** `.github/workflows/ci.yml`: install `.[dev]`, Ruff, pytest with coverage,
  then a smoke test with `disruption-agent demo`. Permissions are read-only (`contents: read`).
- **Alternatives considered:** other hosted CI services.
- **Trade-offs and limits:** runs on Ubuntu only; Windows and macOS are not in the matrix.
- **When I would switch:** if an organisation standardises on another CI system.

### MIT license

- **What it is:** a short permissive open-source license (`LICENSE`, `license = "MIT"`).
- **Why this project uses it:** anyone may read, run and reuse the sample.
- **Trade-offs and limits:** no warranty and no patent clause.
- **When I would switch:** Apache-2.0 if an explicit patent grant were needed.

## 3. What is deliberately not used, and why

| Not used | Why not here |
|---|---|
| pandas / numpy | Data is a few dozen rows; plain dictionaries and `Decimal` are clearer and exact |
| networkx / scipy.sparse.csgraph | Dijkstra is about 40 lines; writing it shows the algorithm and allows custom tie-breaks |
| OR-Tools or a routing engine | No capacities, schedules or multi-stop optimisation yet |
| A database (SQLite, PostgreSQL) | Read-only synthetic data fits in memory; `DisruptionStore` hides storage |
| Web framework (FastAPI, Flask) | The interface is a CLI; the tools could be wrapped by an API later |
| Docker | One `pip install` is enough; no services to run |
| LangChain, LangGraph, CrewAI | Small single-agent loop; see section 2 |
| Vector database and embeddings | Answers come from structured data and tools, not from searching documents |
| python-dotenv | Settings come from environment variables only; `.env.example` is just a reference |
| A real email service | Customer updates are simulated JSON files in `outbox/` |

## 4. Dependencies

```toml
[project]
requires-python = ">=3.11"
dependencies = ["pydantic>=2.7"]

[project.optional-dependencies]
llm = ["openai>=1.40"]                            # only for --llm openai
dev = ["pytest>=8", "pytest-cov>=5", "ruff>=0.6"]
```

| Kind | Packages | Installed with |
|---|---|---|
| Runtime (always) | `pydantic>=2.7` | `pip install -e .` |
| Optional | `openai>=1.40` | `pip install -e ".[llm]"` |
| Development | `pytest>=8`, `pytest-cov>=5`, `ruff>=0.6` | `pip install -e ".[dev]"` |

## 5. How the pieces fit together

For `disruption-agent ask "Should we wait or reroute order SO-2003?"`:

1. **Console script** `disruption-agent` calls `cli.main`, which parses arguments with `argparse`.
2. **`cli.make_llm`** returns `OfflinePlanner` (default) or `OpenAIChat` (needs `OPENAI_API_KEY`).
   **`cli.make_approver`** returns auto-approve (`--approve`), an interactive `y/N` prompt, or
   `deny_all` when there is no terminal.
3. **`cli.build_agent`** calls `data.load_store`: `config.json` and the CSV files are validated
   by the Pydantic models in `models.py`, then `check_references` checks ids across files.
4. **`tools.build_tools`** creates the six `Tool` objects bound to the store and outbox folder;
   `agent.Agent` builds their JSON schemas once.
5. **`Agent.run`** starts the conversation `[system prompt, question]` and calls
   `llm.complete(messages, schemas)`.
6. The **offline planner** (`RuleBasedLLM.complete` -> `OfflinePlanner.next_step`) sees `SO-2003`
   and "wait/reroute" and requests `compare_options({"order_id": "SO-2003"})`.
7. **`Agent._execute`** finds the tool, validates the arguments with `OrderInput`, checks approval
   (not needed here) and runs the handler.
8. The handler calls **`planning.compare_options`**, which uses `network.blocked`,
   `Network.route_through` (wait) and two `Network.shortest_path` searches (time and cost), then
   `evaluate_option` for dates and costs.
9. The result is converted with `to_jsonable_python` and appended as a tool message
   `{"status": "ok", "output": ...}`; the step is recorded in `AgentResult.steps`.
10. On the next turn the planner returns text built from the tool output, so `Agent.run` returns.
11. **`cli.print_result`** prints the question, each step with its status, and the final answer.

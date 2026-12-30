## # Dev log

Short daily notes on what I built, what broke, and what I decided. Newest entries at the bottom.

---

## Day 1: Project scaffold and CI

**Built**
- Repo with `src/` layout, `pyproject.toml` (ruff, mypy strict, pytest with coverage), a smoke test, and a GitHub Actions workflow running lint, type checks and tests on Python 3.10, 3.11 and 3.12.

**What broke and how I fixed it**
- **Git and PATH problems on Windows.** Git wasn't installed, and `pytest`, `ruff` and `mypy` weren't found because pip had installed them into my global Python. Fixed by installing Git and working inside a virtual environment.
- **Missing `.gitignore` rules.** `git status` listed `.venv/`, caches and `egg-info` as untracked. I wrote the ignore rules and re-ran `git status` before committing, so no environment files reached GitHub.
- **First CI run failed.** CI #1 ran on the template commit before packaging and tests existed. The next run, on the scaffold commit, was green.
- **Duplicate `roadmap.md`.** One copy in the repo root and one in `docs/`. Deleting a file locally doesn't remove it from GitHub until the deletion is staged and committed, so I used `git rm`.
- **Commit editor error.** `git commit` without `-m` opened vim, which wasn't configured. Using `-m "message"` avoids it.
- **`CLAUDE.md` casing.** I created it in lowercase. Windows ignores case, so I renamed it in two steps with `git mv` so Git recorded the change.

**Lesson**
- Check `git status` before every commit, and confirm the result on GitHub afterwards.

---

## Day 2: Event types

**Built**
- `events.py` with frozen dataclasses `MarketEvent`, `SignalEvent`, `OrderEvent`, `FillEvent`, three enums (`Side`, `OrderType`, `SignalDirection`) and an `Event` union type.
- Validation on construction, so an invalid event can't enter the engine. 67 tests.
- The code was generated with Claude in the chat. I reviewed it, ran ruff, mypy and pytest locally, and made the decisions below.

**Design decisions**
- Quantity is always positive, and `side` carries direction. This avoids sign confusion between orders and fills.
- Events are frozen so nothing can change after it is created.
- Timestamps may be timezone-naive. I may enforce UTC later.
- Prices and quantities are floats. Fractional units work, but exact decimal accounting would need a different type.
- OHLC consistency is strict (high must be at least open, close and low). Real feeds with bad bars will raise errors, so the loaders must decide whether to drop or repair them.

**What broke**
- **Incomplete paste.** The test run failed with `ImportError: cannot import name 'FillEvent'`. The `events.py` I had pasted was truncated. Re-copying the full file fixed it. The test caught it before anything was committed.

---

## Day 3: Bar schema validation

**Built**
- `data/schema.py` with `validate_bars()`: required columns, `DatetimeIndex`, sorted and unique timestamps, no NaN or infinite values, positive prices, non-negative volume, and consistent OHLC.
- Error messages say how many rows are bad and where the first one is.
- The function returns a copy and never modifies its input. 48 tests, run against both pandas 2.x and 3.x.
- Code generated with Claude in the chat, then reviewed and tested by me.

**Design decisions**
- The validator rejects bad data and never repairs it. Repair policy belongs in the loaders.
- An empty frame is an error, since a backtest with no bars is almost always a bug.
- Column names are case-sensitive. Yahoo Finance returns `Close`, so loaders must lowercase before validating.

**What broke and how I fixed it**
- **CI failed on ruff (import order) in `test_schema.py`.** The import error was a symptom. The root cause was that my `.gitignore` rule `data/` matched `src/quantforge/data/` too, so `git add .` silently skipped the whole package and GitHub received tests without the code. Fixed by anchoring the rule to the repo root (`/data/`) and committing the package. I confirmed with `git ls-files`.
- **Deleted the package `__init__.py` by mistake.** Dragging the new `data/__init__.py` in moved my existing `src/quantforge/__init__.py` instead of copying it. The smoke test failed, and I restored both files from the previous commit.
- **A commit went through while `pytest` was failing.** I had pasted all the commands as one block, so the commit and push ran regardless. I now run `ruff`, `mypy` and `pytest` one at a time and only commit when all three pass.
- **mypy: missing `pandas-stubs`.** My local environment predated the dependency, and the dev extras needed updating and reinstalling. _(Update this line once CI is green.)_
- **ruff `TRY004`.** The rule suggests `TypeError` after an `isinstance` check. I kept `ValueError` for a bad index because it's a data problem, and silenced the rule on that one line with a comment explaining why. _(Update if you chose to change the rule set instead.)_

**Lessons**
- A failing check often points at the symptom. Find the root cause (here, a file that was never committed) before editing the code.
- `git add .` doesn't warn when files are ignored. Verify with `git status` that every new file is staged.
- Keep local and CI environments in step by treating `pyproject.toml` as the single source of truth for dev dependencies.

---

## Next

- Day 4: CSV loader with fixture-based tests (issue #3).
- Day 5: Yahoo Finance loader with Parquet cache.
- Day 6: `DataHandler` that never exposes future bars.
- Day 7: first draft of `DESIGN.md`.

## Day 4: CSV loader

**Built**
- `data/csv_loader.py` with `load_csv(path, symbol=None)`. It reads an OHLCV CSV, normalises headers to lowercase, takes the time column from `date`, `datetime` or `timestamp`, sorts by time, and passes the result through `validate_bars`.
- 8 small fixture files under `tests/fixtures/` and 30 new tests (146 in total). Covered: clean files, Yahoo-style headers, unsorted rows, missing columns, bad dates, duplicate timestamps, an Excel byte-order mark, and unreadable files.
- Code generated with Claude in the chat, then reviewed and tested by me.

**Design decisions**
- Extra columns (such as `adj_close`) are kept, and headers are matched case-insensitively.
- Exactly one date column is allowed. Two candidates (for example `date` and `timestamp`) is an error rather than a guess.
- Mixed timezones in one file are rejected. pandas 2 and 3 handle them differently, so the loader checks the parsed dtype explicitly instead of relying on library behaviour.
- Error messages start with the file path, so a bad file in a batch is easy to find.
- The symbol is stored in `df.attrs["symbol"]` (default: file name), for `DataHandler` to use later.
- The loader never repairs data. It reports the first problem and lets the caller decide. Repair policy goes in `DESIGN.md`.
- Known limit: dates use pandas inference, so a day-first format like 03/04/2024 would be read month-first.

**What broke**
- A fresh terminal didn't activate the virtual environment, so `ruff`, `mypy` and `pytest` were "not recognised". Fixed by running `.venv\Scripts\activate` and checking for `(.venv)` in the prompt before running any checks.

**Testing note**
- Ran the suite against pandas 2.x and 3.x, because CI on Python 3.10 installs an older pandas. A FutureWarning about mixed timezones appeared on pandas 2, so that test now filters it explicitly.

**Lessons**
- `data/__init__.py` imports `csv_loader`, so both files must go in the same commit. Committing the `__init__.py` alone would break CI.
- Check for `(.venv)` in the prompt before running any command.

## Day 5: Yahoo Finance loader with Parquet cache

**Built**
- `data/yahoo.py` with `load_yahoo(symbol, start, end, cache_dir="data/cache", refresh=False)`. It downloads daily bars, flattens yfinance's multi-level columns, lowercases the headers, drops timezone information, and passes the result through `validate_bars`.
- A Parquet cache named from the symbol and date range. Repeat calls read from disk and skip the network.
- 38 new tests (184 in total). A fake `yfinance` module replaces the real one, so no test touches the network. Covered: cache hit, miss and refresh, MultiIndex columns in either level order, timezone-aware indexes, empty results, invalid data, a corrupt cache file, and missing dependencies.
- Code generated with Claude in the chat, then reviewed and tested by me.

**Design decisions**
- `end` is exclusive, matching yfinance, and this is documented in the docstring.
- Prices are adjusted for splits and dividends (`auto_adjust=True`), set explicitly because yfinance changed its default between versions. This avoids fake crashes at stock splits, but the prices differ from the quoted historical ones.
- Validation happens before caching, so invalid data is never written to disk. A cached file that is corrupt or no longer passes validation triggers a fresh download.
- The cache is never refreshed automatically. That keeps backtests repeatable; `refresh=True` is the explicit way to pick up Yahoo's corrections.
- `yfinance` is imported lazily inside the function, so the rest of the package works without the optional `data` extra. A missing `yfinance` or `pyarrow` gives an error that says how to install it.
- Rows with no prices at all (Yahoo returns these on some holidays) are dropped. Rows with only some prices missing are rejected, not repaired. This is a small repair policy to record in `DESIGN.md`.
- Cache file names are sanitised, so symbols like `^NSEI` or `RELIANCE.NS` can't produce bad paths.

**What broke and how I fixed it**
- **The `data` extra didn't exist.** My `pip install -e ".[dev,data]"` command installed nothing extra, because `pyproject.toml` had no `data` section. pip only prints a warning. Fixed by adding `yfinance` and `pyarrow` as a `data` extra.
- **mypy: `Cannot find implementation or library stub for module named "yfinance"`.** The library was missing from my environment, and it also ships no type information. Fixed by installing the extras and adding a mypy override for `yfinance`.
- **Only 116 of the expected 184 tests ran.** The Day 4 and Day 5 test files and fixtures weren't in my `tests/` folder yet. I confirmed the files were all in place before relying on the green result.
- **CI needs the extras too.** The workflow installed only `.[dev]`, so `pyarrow` was missing and the Yahoo tests would have failed. Changed it to `.[dev,data]`. _(Update once CI is green.)_
- **Correction to my Day 4 log.** I wrote that CI runs Python 3.10, but it only runs 3.11. Fixed the wording.

**Testing note**
- Ran the suite against pandas 2.x and 3.x, and checked that the tests don't need `yfinance` installed at all.
- _(Add a line after you try it: for example, "Ran a real download of AAPL for January 2024 and it validated cleanly," or note anything that didn't.)_

**Lessons**
- A command can "succeed" while doing nothing (pip with a missing extra). Check with `pip show` that a package really is installed.
- Test counts are a useful signal. A passing run with fewer tests than expected meant files were missing.
- Keep optional dependencies behind lazy imports, and test the "not installed" path.

## Day 6: DataHandler with no-lookahead history

**Built**
- `data/handler.py` with `DataHandler(bars, symbol=None)`. It replays one symbol's bars as `MarketEvent`s, one per `next()`, and answers `history(n=None)` from a cursor, so only bars up to and including the current one are reachable. It also provides `has_next()`, `reset()`, `bars_seen` and `current_timestamp`.
- 38 new tests (222 in total). Covered: exact history size at every step, a sentinel value planted in the future, copy safety in both directions (mutating a returned history, mutating the original input), `history(n)` limits, `reset()`, exhausted iteration, symbol resolution, and a Hypothesis property test over random valid bar frames.
- Code generated with Claude in the chat, then reviewed and tested by me.

**Design decisions**
- The handler validates and takes a private copy of the bars, so nothing the caller does later can change it.
- `history()` builds its slice with an exclusive end at the cursor and returns a fresh copy on every call. There is no public way to read the full frame.
- Python can't enforce privacy. The engine must give strategies only `history()` output and never the handler itself.
- Event timestamps are plain `datetime` objects, so they match `MarketEvent` cleanly.
- The total number of bars is not exposed. `has_next()` is the only signal that data remains.

**Checking that the tests can fail**
- I planted bugs in the handler and re-ran the tests: a history slice one bar too long, history ignoring the cursor, and the handler keeping the caller's frame without copying. Each was caught (9, 9 and 1 failing tests).
- Removing the `.copy()` from `history()` is only caught on pandas 2. Pandas 3's copy-on-write makes a plain slice behave like a copy. I kept the `.copy()` as defence for older versions.
- _(If you try the planted-bug check yourself, replace this with your own result.)_

**Where lookahead could still sneak in**
- Same-bar fills: a strategy sees bar t's close, so the fill must happen at bar t+1's open. This is the broker's job in Week 2.
- Adjusted prices: Yahoo restates old prices using later splits and dividends, so history contains a little information from its own future.
- A daily bar's timestamp is its date, but its high, low and close are only known at the end of the day.
- Survivorship: choosing symbols that exist today bakes the future into the universe.
- Anyone reading `handler._bars` bypasses the guarantee.

**What broke and how I fixed it**
- **CI failed on mypy.** I committed the updated `data/__init__.py`, which imports `handler`, without `handler.py` in the same commit. mypy said it couldn't analyse `quantforge.data.handler`, and CI checked 6 source files instead of 7. Same mistake as Day 4. Fixed by committing the missing files. _(Update once CI is green.)_
- **192 tests passed instead of 222.** The missing 30 were exactly the CSV loader tests, because `test_csv_loader.py` and its fixtures weren't in my `tests/` folder. I only noticed by comparing the test count with what I expected.
- **Pandas deprecation warnings.** Two of my tests used `DataFrame.drop(..., inplace=True)`, which pandas 3.1 deprecates. Rewrote them to change the frame in other ways (replacing the index, deleting a column), and the tests still catch the leak they were written for.

**Lessons**
- A file and everything that imports it belong in the same commit. Read the whole `git status` list before committing.
- Compare the number of passing tests with what you expect, since a green run can still mean fewer tests ran.
- A test that has never failed hasn't proved anything. Break the code on purpose and confirm the test goes red.

## Day 7: Design docs, licence, v0.0.1 and project submission

**Built**
- `docs/DESIGN.md` (first draft): goals, architecture diagram, module map, key decisions with trade-offs, the no-lookahead guarantee and how it is tested, testing strategy, known limitations, open questions. Anything not built yet is marked **Planned**.
- `docs/decisions/0001-event-driven-engine.md`: the first Architecture Decision Record, comparing an event-driven engine with a vectorized one and a hybrid.
- Added the MIT licence. _(Tagged `v0.0.1`: confirm and keep, or remove this line.)_
- Connected GitHub to the employer platform and filled in the project survey.
- The docs were drafted with Claude in the chat from the real code. I checked each statement against the repository and edited the decisions to match my own reasoning.

**Design decisions recorded**
- Event-driven over vectorized: lookahead becomes structurally hard, and the same loop can later serve costs, fills and an RL environment. The price is speed.
- Validate and never repair, with one narrow exception (the Yahoo loader drops rows with no prices at all).
- Fill timing rule: a signal on bar t fills at bar t+1's open. This is **Planned** for the Week 2 broker.
- The list of ways lookahead could still enter (reaching into `handler._bars`, same-bar fills, adjusted prices, bar timestamps, survivorship) is now written down in one place.

**What went wrong and what I learned**
- **The README said MIT, but the repository had no `LICENSE` file.** I had not chosen a licence when I created the repo. Without the file the code is legally "all rights reserved", whatever the README says. Added it through GitHub's licence template, then ran `git pull` to bring it into my local copy.
- **Re-running an old CI run can't fix it.** A re-run always uses the same commit, so it kept failing with the same missing-`handler.py` error until I committed the missing file. CI failures appear in the Actions tab, not under Issues.
- **Expected test count was off by one.** The suite has 223 tests, not 222, because `test_smoke.py` adds one. A test count that doesn't match the expected number means a test file is missing from the run.

**Lessons**
- A claim in the README is not a fact about the repo until the file or the code backs it up.
- Write down what you decided and what could still go wrong. It makes the next design choices easier.

## Next

- Week 2: event queue and main loop (Day 8), order types and lifecycle (Day 9), broker with fees and slippage (Day 10), portfolio accounting (Day 11).

## Day 8: Event queue and engine main loop

**Built**
- `engine/queue.py` with `EventQueue`, a first-in, first-out queue that only accepts the four event classes.
- `engine/engine.py` with `Engine(data, max_events_per_bar=1000, strict=False)` and `RunStats`. `register(event_type, handler)` attaches handlers, `history(n)` is the only way a handler can read market data, and `run()` replays every bar and returns a summary.
- 64 new tests (287 in total). Covered: FIFO ordering, draining before the next bar, handler registration order, strict mode, the per-bar event limit including its boundary, handler errors propagating, no lookahead through `Engine.history()`, and Hypothesis property tests.
- `docs/DESIGN.md` updated: module map, architecture diagram, two new key decisions, lookahead notes and open questions. The strategy, portfolio and broker are still marked **Planned**.
- Code generated with Claude in the chat, then reviewed and tested by me.

**Design decisions**
- For each bar the engine queues one `MarketEvent` and then drains the queue completely before reading the next bar, so everything caused by bar t (signals, orders, fills) is processed before bar t+1 exists.
- Handlers return follow-up events instead of touching the queue. They stay simple to test, and ordering is decided in one place.
- Follow-ups are processed first in, first out, not depth first. An event queued earlier is handled before events queued by later handlers.
- Handlers are matched on the exact event class. A handler for one type never fires for another.
- A limit on events per bar (default 1000) turns a feedback loop between handlers into a `RuntimeError` instead of a hang.
- `strict=True` raises `LookupError` for an event nobody handles. By default such events are counted as unhandled.
- The engine keeps its `DataHandler` private and exposes only `history()`, which delegates to the handler's cursor-based history.
- Handler exceptions propagate unchanged, and a handler that returns a single event instead of a list gets a clear `TypeError`.

**Checking that the tests can fail**
- I planted 12 bugs in the engine and queue one at a time (a last-in first-out queue, a limit that is off by one, history returning the whole frame, the engine exposing its data source, swallowed exceptions, and others). All 12 were caught.
- Removing the per-bar limit made the test run hang forever, because a feedback-loop test then never finishes. That showed why the limit exists. Running each check with a timeout avoided a stuck test run.
- _(If you try one of these yourself, replace this with your own result.)_

**Where a handler could still reach future data**
- `engine._data` and `handler._bars` are only private by convention, so code that reaches into them bypasses the guarantee.
- A strategy that is handed the original DataFrame can read all of it. Strategies should get only `engine.history()`.
- Nothing yet checks that a follow-up event is not timestamped before the current bar. Added to the open questions.
- Same-bar fills are still not enforced. That is the broker's job (Day 10).

**What broke and how I fixed it**
- _(Add anything that failed for you today, for example a CI error or a missing file in a commit, and how you fixed it. If nothing did, delete this section.)_

**Lessons**
- Test the failure path of any loop. A loop without a guard doesn't produce a failing test, it produces a test run that never ends.
- Put the file and everything that imports it in the same commit, then check that CI sees the same number of tests as I do.

## Next

- Day 9: order types (market, limit) and the order lifecycle.
- Day 10: broker with fee and slippage models, including the rule that a signal on bar t fills at bar t+1's open.
- Day 11: portfolio accounting.

## Day 9: Order lifecycle and order manager

**Built**
- `execution/orders.py` with `Order`, `OrderStatus`, `OrderStateError` and `limit_fill_price`. An `Order` records one request and everything that happened to it: its status, filled and remaining quantity, quantity-weighted average fill price, commission paid and every fill.
- `execution/order_manager.py` with `OrderManager`: creates orders from `OrderEvent`s with ids that start at 1 and are never reused, looks them up, lists active orders (optionally per symbol), applies fills, cancels, rejects and cancels in bulk.
- 88 new tests (375 in total), including Hypothesis tests that random sequences of operations never leave an order inconsistent.
- `docs/DESIGN.md` updated: module map, diagram, three new decisions, limitations and open questions. The broker is still marked **Planned**.
- Code generated with Claude in the chat, then reviewed and tested by me.

**Design decisions**
- An `OrderEvent` is only a request. An `Order` is the record of what happened to it: `PENDING`, then `PARTIALLY_FILLED` or `FILLED`, or `CANCELLED` or `REJECTED`.
- Filled, cancelled and rejected are final states. A partly filled order can be cancelled but not rejected, because a rejected order never received a fill.
- The `Order` enforces its own rules, so an inconsistent order cannot exist. It refuses fills for the wrong symbol or side, fills larger than what remains, and fills that break a limit price (a buy above it, or a sell below it). A rejected fill changes nothing.
- Order state is read-only from outside. It changes only through `apply_fill`, `cancel` and `reject`.
- Many small float fills must still complete an order exactly, so quantities within 1e-9 count as equal and any float dust is removed when the order fills.
- Events carry no order id, so whoever applies a fill (the broker, or the manager) names the order it belongs to. Added to the open questions.
- Limit orders fill by a simple bar rule: a buy fills if the bar traded at or below the limit, at the open if the bar opened at or below it, otherwise at the limit. A sell is the mirror image. The rule ignores volume, intra-bar price path and queue position, so it can be optimistic for large orders.

**Checking that the tests can fail**
- I planted 21 bugs one at a time (for example a fill allowed after the order was filled, an overfill, an unenforced limit price, a plain mean instead of a weighted average, reused order ids, and bulk cancel touching finished orders). All 21 were caught.
- _(If you try one yourself, replace this with your own result. A quick one: delete the line `self._next_id += 1` in `order_manager.py` and run the tests.)_

**Where lookahead could still sneak in**
- `limit_fill_price` uses a bar's high and low and does not check when the order was created. The broker must only apply it to bars after the order existed (Day 10).
- Same-bar fills are still not prevented anywhere. That is the broker's job.

**What broke and how I fixed it**
- Under my short `pyproject.toml`, ruff runs on its default rules, and a newer ruff version enforces more than before. My first draft was flagged for an unsorted `__slots__` list and a `zip` that should use `itertools.pairwise`. I fixed both before committing and re-checked with the exact configuration CI uses.
- _(Add anything that failed for you today, for example a CI error or a file missing from a commit. If nothing did, delete this line.)_

**Lessons**
- Make illegal states impossible rather than checking for them later. Putting the rules inside `Order` means the broker cannot create an inconsistent order by mistake.
- Run the checks with the same configuration CI uses, not just the one you wrote.

## Next

- Day 10: simulated broker with fee and slippage models, and the rule that a signal on bar t fills at bar t+1's open.
- Day 11: portfolio accounting.
- Day 12: invariant tests for the portfolio.

## Day 10: Simulated broker, fees and slippage

**Built**
- `execution/costs.py` with fee models (`ZeroFee`, `FixedFee`, `PercentageFee(bps, minimum)`) and slippage models (`NoSlippage`, `BpsSlippage(bps)`). They are small immutable objects, checked when created.
- `execution/broker.py` with `SimulatedBroker`. `attach(engine)` registers a handler that records order requests as pending orders, and a handler that tries to fill pending orders on each new bar and returns the `FillEvent`s for the engine to queue. It also has `cancel`, `cancel_all`, and an `orders` property giving access to the `OrderManager`.
- 89 new tests (464 in total). Most are integration tests that run a real `Engine` and `DataHandler` with a stand-in strategy that sends orders on chosen bars, plus a Hypothesis test over random bars and random orders.
- `docs/DESIGN.md` updated: module map, diagram, fill-timing decision (now implemented), a new decision on costs and pricing, limitations and open questions. The strategy and portfolio are still marked **Planned**.
- Code generated with Claude in the chat, then reviewed and tested by me.

**Design decisions**
- An order created on bar t fills at bar t+1's open. The broker fills an order only on a bar whose timestamp is strictly later than the order's `created_at`. The engine adds a second protection: orders returned from handlers are submitted only after every handler for the current bar has run. A test confirms the result is identical whatever order the handlers were registered in.
- Market orders fill in full at the open plus slippage, clamped into the bar's high-low range, because a trade cannot happen outside the range the bar traded in.
- Limit orders use `limit_fill_price` with no slippage, since a limit order never fills worse than its limit.
- Slippage always works against the trader (buys pay more, sells receive less), and slippage of 10,000 bps or more is rejected so a price can never reach zero.
- Commission is charged on the traded value after slippage.
- The `OrderManager` is the only place order state lives. The broker keeps no copy of order status.
- Orders fill in full with no volume limit, and orders still open when the data ends are left open.

**Checking that the tests can fail**
- I planted 18 bugs in the broker and cost models one at a time (a same-bar fill allowed, filling at the close, the clamp removed, slippage on limit orders, fees charged before slippage, reversed order of fills, other symbols' orders filled, slippage helping the trader, a wrong basis-point divisor, and more). All 18 were caught.
- One planted bug at first survived. My first draft had an extra "latest bar seen" check meant to catch orders with stale timestamps, and removing it changed no outcome. Working out why showed it was redundant, because the engine's queue already guarantees the order. I deleted the check instead of keeping code that gives false assurance.
- _(If you try one yourself, replace this with your own result. Quick one: change `>` to `>=` in `_may_fill_on` in `broker.py` and run the tests.)_

**Where a same-bar or future fill could still happen**
- An order stamped with an earlier time than its bar and passed straight to `broker.on_order()` before the broker's `on_market` for that bar (bypassing the event queue) would fill on that bar. Going through the engine avoids it.
- Orders stamped with a future time are only delayed, which is safe but surprising.
- Mixing timezone-aware and naive timestamps makes the comparison raise an error instead of filling wrongly.
- Adjusted Yahoo prices and daily-bar timing are still the caveats from `DESIGN.md`.

**What broke and how I fixed it**
- Under my short `pyproject.toml`, ruff runs on its default rules, which no longer flagged lambdas I had marked with `# noqa` comments for stricter rules. The unused suppression comments were themselves flagged, so I replaced the lambdas with small named functions, and the code passes under both configurations.
- _(Add anything that failed for you today, such as a CI error or a file missing from a commit. If nothing did, delete this line.)_

**Lessons**
- A planted bug that survives means either a missing test or code that does nothing. Find out which before moving on.
- Prefer one clear, explicit rule over several overlapping ones, and write down the exact conditions under which it could still fail.

## Next

- Day 11: portfolio accounting (cash, positions, average cost, realised and unrealised PnL).
- Day 12: invariant tests for the portfolio.
- Day 13: buy-and-hold strategy and the `quantforge backtest` command.
- Day 14: refactor, docs and a tag for the end of Week 2.

## Day 11: Portfolio accounting and position snapshots

**Built**
- Added `src/quantforge/portfolio/position.py` with the frozen `Position` snapshot.
- Added `src/quantforge/portfolio/portfolio.py` with cash, signed positions, weighted average cost, gross realised PnL, unrealised PnL, commissions and equity.
- Added `src/quantforge/portfolio/__init__.py` exports.
- Added hand-calculated, Hypothesis, copy-safety and real-engine integration tests in `tests/test_position.py` and `tests/test_portfolio.py`.
- Updated `docs/DESIGN.md` with the portfolio module, accounting conventions and limitations.

**Design decisions**
- Positive quantities are long; negative quantities are short.
- The same-direction average cost is quantity-weighted.
- Realised PnL is gross of commission; commissions are tracked separately.
- Quantities within `1e-9` are treated as flat.
- A fill on a bar updates that bar's latest equity entry because fills are processed after the bar's market handler.
- The portfolio tracks accounting only and does not enforce cash, margin or leverage limits.

**What broke and how I fixed it**
- The initial integration test expected the wrong equity on the fill bar, so I corrected the first-fill state to preserve the latest mark.
- The data extra was initially missing, causing 26 Yahoo tests to fail; installing `.[data]` restored the Parquet engine.

**Validation**
- `ruff check .` passed.
- `mypy src` passed.
- `pytest` passed with 445 tests.

## Day 13: Buy-and-hold strategy and backtest CLI
Built

Added strategies/BuyAndHold, which validates a positive finite quantity, emits exactly one market BUY on the first bar and then holds.
Added the quantforge backtest command for local OHLCV CSV files, with required symbol, initial cash and quantity arguments. It runs the existing load_csv, DataHandler, Engine, SimulatedBroker and Portfolio components and prints a deterministic accounting summary.
Registered the quantforge console script in pyproject.toml.
Added strategy unit tests and CLI integration tests for exact next-bar fills, final accounting, one-bar pending orders, malformed CSV and invalid numeric arguments.
Updated the README and design module map to describe the implemented command and limited strategy.
Design decisions

The first market bar submits the order; the broker fills it no earlier than a later bar. A one-bar input leaves the order pending and the CLI reports that status.
This first CLI accepts local CSV only and uses the broker's default zero-fee and zero-slippage models. There are no cost flags or general strategy interface yet.
Initial cash, quantity, symbol and CSV path are required rather than silently defaulted.
What broke and how I fixed it

Ruff required Sequence to be imported from collections.abc, not typing; changed the import.
Strict mypy could not infer the strategy's state attributes; added explicit float and bool annotations.
The integration test now checks both equity identities using the CLI's reported values.
Validation

ruff check . passed.
mypy src passed.
pytest passed: 469 tests.
Next
Day 14: refactor the end-of-Week-2 implementation, update documentation, and prepare/tag v0.0.1.
Day 15: add a general Strategy base class and registry.

## Day 14: Week 2 refactor and release preparation

**Built**
- Removed a redundant self-assignment in portfolio fill handling; behavior is unchanged.
- Updated the README and design documentation to distinguish implemented local-CSV buy-and-hold behavior from planned strategies, metrics, YAML configuration and RL features.
- Updated `pyproject.toml` and `quantforge.__version__` to `0.0.2`, matching the safe next release version.
- Corrected the roadmap and historical note to explain that the existing `v0.0.1` tag marks the Week 1 documentation milestone.

**Release outcome**
- No tag was created because the worktree contains uncommitted Day 11-14 changes, including earlier work that predates this Day 14 task. The existing `v0.0.1` tag was not modified. Create an annotated `v0.0.2` tag only after the intended release changes are reviewed, committed, and the worktree is clean.

**Validation**
- `ruff check .` passed.
- `mypy src` passed.
- `pytest` passed: 469 tests.
- The installed `quantforge --help` and `quantforge backtest --help` commands worked; package metadata reports `0.0.2`.

##  Day 15: Strategy contract, registry, and CI fix

**Built**
- Added an abstract `Strategy` contract with an `on_market` handler that receives the current `MarketEvent` and returns optional follow-up events.
- Added `StrategyRegistry` under `quantforge.strategies`, registered `buy_and_hold`, and routed the CLI through the registry without changing its options.
- Added tests for the strategy contract, registry validation and lookup, factory results, and existing BuyAndHold/CLI behavior.
- Updated the README and design docs to describe the implemented strategy interface and registry.

**What broke and how I fixed it**
- GitHub Actions failed at `mypy src`: a root-level `quantforge/registry.py` imported `quantforge.strategies.strategy`, but that strategy module was missing from the pushed commit.
- Moved the registry into `quantforge/strategies/registry.py`, added `quantforge/strategies/strategy.py`, updated package exports, and made the CLI use the package registry.
- The Node.js 20 deprecation notice in Actions was a warning, not the cause of the failure.

**Design decisions**
- Strategy handlers receive only the current event, not the Engine or underlying data source. Any future history access must use an explicit cursor-safe interface.
- Registry names use lowercase snake case. Invalid or duplicate names raise `ValueError`; unknown names raise `KeyError`; factories returning non-Strategy objects raise `TypeError`.
- Factory arguments are forwarded as keyword arguments.

**Validation**
- `ruff check .` passed.
- `mypy src` passed.
- `pytest` passed: 469 tests.

## Day 16: SMA crossover and safe strategy history

**Built**
- Added an immutable `StrategyContext` containing a defensive tuple of market events through the current bar.
- Added `Engine.register_strategy()` to provide strategies with past-only history without exposing the engine or data handler.
- Updated `BuyAndHold` to accept the new strategy context without changing its one-buy-on-first-bar behavior.
- Added `SMACrossover` and registered it as `sma_crossover`.
- The strategy uses close-price SMAs, waits for warm-up, buys on bullish crossings while flat, and sells held quantity on bearish crossings. It does not open short positions.
- Preserved the existing next-bar fill behavior and CLI default strategy.

**Design decisions**
- A crossover needs both current and prior SMA values, requiring at least `slow_window + 1` closes.
- Bullish crossover: prior fast <= prior slow and current fast > current slow.
- Bearish crossover: prior fast >= prior slow and current fast < current slow.
- Equal SMA values are treated as no crossover.
- The strategy tracks intended flat/long state and emits no duplicate orders while already in the target state.

**Validation**
- `ruff check .` passed.
- `mypy src` passed.
- `pytest` passed: 504 tests.
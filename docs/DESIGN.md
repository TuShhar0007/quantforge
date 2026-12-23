# quantforge design

Status: first draft, updated in Week 2 (event queue, engine loop, order lifecycle and simulated broker added). Parts that do not exist yet are marked **Planned**; everything else describes code that is in the repository today.

## 1. Overview and goals

quantforge is a Python backtesting framework with a reinforcement-learning trading layer on top. The problem it targets is that many backtests are quietly wrong: they use future data by accident, ignore trading costs, or validate on a single train/test split.

Goals, in priority order:

1. **Correctness over speed.** A strategy must never be able to see data from its own future.
2. **Bad data stops at the door.** Every data source is validated before it reaches the engine.
3. **Repeatable runs.** The same inputs give the same results, including cached downloads.
4. **One engine for everything.** Classical strategies and the RL agent (Planned) run through the same event loop under the same costs.

Week 1 delivered the data layer: events, validation, two loaders and a replay handler. Week 2 has started on the engine: an event queue and main loop that dispatch events to registered handlers, an order lifecycle (orders, their states and a manager), and a simulated broker that fills orders with fees and slippage. Portfolio accounting is also implemented. The strategy interface, metrics and RL layers are **Planned** for Weeks 2-7 (see `docs/ROADMAP.md`).

## 2. Architecture

```mermaid
flowchart LR
    CSV[CSV file] --> LC[load_csv]
    YF[Yahoo Finance] --> LY[load_yahoo]
    LY <--> CACHE[(Parquet cache)]
    LC --> V[validate_bars]
    LY --> V
    V --> DH[DataHandler]
    DH -->|one MarketEvent per bar| ENG[Engine and EventQueue]
    ENG -->|dispatch by event type| H[Registered handlers]
    H -->|returned follow-up events| ENG
    ENG -->|history| H
    H -.-> STRAT[Strategy - Planned]
    STRAT -.->|SignalEvent| PORT[Portfolio]
    PORT -.->|OrderEvent| ENG
    ENG -->|MarketEvent and OrderEvent| BROKER[SimulatedBroker]
    BROKER -->|returned FillEvents| ENG
    ENG -.->|FillEvent| PORT
    BROKER --> OM[OrderManager]
    COSTS[Fee and slippage models] --> BROKER
    ENV[Gymnasium env - Planned] -.-> ENG
```

Solid lines exist today. Dashed lines and nodes marked Planned do not. The broker and portfolio are attached to the engine; the portfolio consumes `FillEvent`s and marks from `MarketEvent`s, and nothing produces `SignalEvent`s or `OrderEvent`s outside the tests, which use small stand-in handlers.

Data flow today: a loader reads bars into a pandas DataFrame, `validate_bars` checks it, and `DataHandler` replays it one bar at a time. `Engine.run()` takes each bar as a `MarketEvent`, puts it on an `EventQueue`, and drains the queue, calling the handlers registered for each event's type. Handlers read market data only through `Engine.history()`.

## 3. Module map

| File | Purpose |
|---|---|
| `src/quantforge/__init__.py` | Package version. |
| `src/quantforge/events.py` | Frozen, self-validating event dataclasses (`MarketEvent`, `SignalEvent`, `OrderEvent`, `FillEvent`), the enums `Side`, `OrderType`, `SignalDirection`, and the `Event` union type. |
| `src/quantforge/data/schema.py` | `validate_bars`: the single definition of what a valid bar frame is. |
| `src/quantforge/data/csv_loader.py` | `load_csv`: reads an OHLCV CSV, normalises headers, parses dates, sorts, validates. |
| `src/quantforge/data/yahoo.py` | `load_yahoo`: downloads daily bars, validates them, caches them as Parquet. |
| `src/quantforge/data/handler.py` | `DataHandler`: replays bars one at a time and exposes only past data. |
| `src/quantforge/data/__init__.py` | Public exports of the data package. |
| `src/quantforge/engine/queue.py` | `EventQueue`: a first-in, first-out queue that only accepts the four event classes. |
| `src/quantforge/engine/engine.py` | `Engine` (register handlers, run the loop, `history()`) and `RunStats`. |
| `src/quantforge/engine/__init__.py` | Public exports of the engine package. |
| `src/quantforge/execution/orders.py` | `Order` (a request plus everything that has happened to it), `OrderStatus`, `OrderStateError`, and `limit_fill_price`. |
| `src/quantforge/execution/order_manager.py` | `OrderManager`: creates orders from requests, assigns ids, and looks them up. |
| `src/quantforge/execution/costs.py` | Fee models (`ZeroFee`, `FixedFee`, `PercentageFee`) and slippage models (`NoSlippage`, `BpsSlippage`). |
| `src/quantforge/execution/broker.py` | `SimulatedBroker`: records orders and fills them against later bars. |
| `src/quantforge/execution/__init__.py` | Public exports of the execution package. |
| `src/quantforge/portfolio/position.py` | `Position`: immutable signed-position snapshot with market value and PnL. |
| `src/quantforge/portfolio/portfolio.py` | `Portfolio`: cash, fills, marks, positions and bar-close equity accounting. |
| `src/quantforge/portfolio/__init__.py` | Public exports of the portfolio package. |

## 4. Key decisions

Each entry: the decision, the reason, and the trade-off.

**Event-driven engine rather than vectorized.** Bars flow through the system one event at a time. This makes lookahead structurally hard (a strategy only ever holds what it was handed), and it can later model fills, costs and an RL environment with the same code. The trade-off is speed: a Python event loop is much slower than vectorized array maths. Details in `docs/decisions/0001-event-driven-engine.md`.

**Events are frozen and validate themselves.** Each event is an immutable dataclass whose `__post_init__` rejects invalid values (non-positive prices, negative volume, inconsistent OHLC, a limit order without a limit price). An invalid event can therefore never enter the engine. Trade-off: every construction pays a small validation cost, and a real data feed with one bad bar raises an error instead of passing through.

**Quantity is always positive; the side carries direction.** `OrderEvent` and `FillEvent` hold a positive quantity and a `Side` (BUY or SELL). This avoids sign confusion between orders and fills. Trade-off: code that wants a signed position change must combine the two.

**Floats and naive timestamps for now.** Prices and quantities are floats, so exact decimal accounting is out of scope. Timestamps may be timezone-naive; enforcing UTC may come later. Both keep the first version simple at the cost of precision and clarity at timezone boundaries.

**Portfolio accounting uses signed quantities.** A positive quantity is long and a negative quantity is short. Adding to the same direction uses a quantity-weighted average cost. Closing uses gross realised PnL (fill price minus average cost for longs, average cost minus fill price for shorts), with no commission deducted from realised PnL; commission is tracked separately. A flip remainder opens at the fill price. Quantities within `1e-9` are flat, and a flat position has zero average cost and unrealised PnL. Discarding such a dust remainder can leave a small cash/equity reconciliation difference proportional to the remainder's marked value. Equity is marked at the bar close; a fill on that bar then updates the latest bar entry so the bar's close equity includes the fill.

**Validate, never repair.** `validate_bars` raises on bad data and returns a copy when the data is fine. It never fixes anything, so a problem in the source is visible instead of hidden. The one exception is in the Yahoo loader, which drops rows that have no prices at all (Yahoo returns these on some holidays). Rows with only some prices missing are rejected. Trade-off: strict checks mean some real-world files need cleaning before they load.

**Validate before returning, and before caching.** Both loaders pass their result through `validate_bars`. The Yahoo loader validates before writing the cache, so bad data is never saved. A cached file that is corrupt, or that no longer passes validation, triggers a fresh download.

**Yahoo prices are adjusted; the cache never refreshes on its own.** Requests use `auto_adjust=True`, so a split does not appear as a crash. The cache key is the symbol and date range, and cached data is reused until `refresh=True` is passed. This keeps runs repeatable, but means Yahoo's later corrections are not picked up automatically. `end` is exclusive, as in yfinance.

**Fill timing: an order created on bar t fills at bar t+1's open.** A strategy that sees bar t's close cannot trade at that close. `SimulatedBroker` enforces this in two ways: it fills an order only on a bar whose timestamp is strictly later than the order's `created_at`, and the engine submits orders returned by handlers only after every handler for the current bar has run, so the broker's fill step for that bar has already happened. Breaking this rule is one of the most common causes of unrealistic backtests. Trade-off: the rule trusts orders to be stamped with the time of the bar that produced them.

**Handlers return follow-up events; the engine owns the queue.** A handler is a function from one event to an optional iterable of new events, and the engine appends them in the order returned. Handlers never touch the queue, which keeps them pure and easy to test, and means ordering is decided in one place. Trade-off: a handler cannot jump the queue or cancel an event that is already waiting.

**The queue is drained after every bar, with a per-bar event limit.** Everything caused by bar t (signals, orders, fills) is processed before bar t+1 is read, in first-in, first-out order. A limit on events per bar (default 1000) turns a feedback loop between handlers into an error instead of a hang. Trade-off: a legitimate burst of events above the limit needs a higher setting.

**Orders have an explicit lifecycle, tracked outside the events.** An `OrderEvent` is only a request. An `Order` records what happened to it: `PENDING`, then `PARTIALLY_FILLED` or `FILLED`, or `CANCELLED` or `REJECTED`. Filled, cancelled and rejected are final, and an order that has been partly filled can be cancelled but not rejected. The `Order` itself enforces this, and also refuses fills for the wrong symbol or side, fills larger than what remains, and fills that break a limit price, so an inconsistent order cannot exist. Events carry no order id; whoever applies a fill (the broker, or `OrderManager`) names the order it belongs to. Trade-off: that link lives outside the events, so a fill cannot say which order it belongs to on its own.

**Limit orders fill by a simple bar rule.** A buy limit fills if the bar traded at or below the limit, at the bar's open if it opened at or below the limit and otherwise at the limit; a sell limit is the mirror image. `limit_fill_price` implements this as a pure function so it can be tested alone. Trade-off: it ignores intra-bar price path, traded volume and queue position, so it can be optimistic for large orders.

**Costs are small pluggable models, and the broker prices fills conservatively.** A fee model maps a fill's size and price to a commission, and a slippage model maps a quoted price to the price traded, always against the trader (buys pay more, sells receive less). Market orders fill at the next bar's open plus slippage, clamped into that bar's high-low range, because a trade cannot happen outside the range the bar traded in. Limit orders fill at the price from `limit_fill_price` with no slippage, since a limit order never fills worse than its limit. Commission is charged on the traded value after slippage. Trade-off: orders always fill in full, with no limit from traded volume, so large orders are treated too kindly.

**Optional dependencies are optional.** `yfinance` and `pyarrow` live in a `data` extra and `yfinance` is imported lazily inside `load_yahoo`, so the rest of the package works without them. A missing dependency raises an `ImportError` that says how to install it.

## 5. The no-lookahead guarantee

**How it is enforced.** `DataHandler` validates the bars and keeps its own private copy, so later changes to the caller's frame cannot affect it. It tracks a cursor (the number of bars handed out). `history()` slices rows up to the cursor with an exclusive end, so the next bar is never included, and it returns a fresh copy on every call. There is no public accessor for the full frame, and the total bar count is not exposed; `has_next()` is the only signal that data remains. `Engine` keeps its `DataHandler` private and offers `Engine.history()` as the only read path for handlers, so a handler running inside the engine cannot reach a future bar through the engine's public interface.

**How it is tested** (`tests/test_handler.py`):

- At every step, `history()` has exactly one more row than the step before, and its last timestamp equals the bar just returned.
- A sentinel value (a huge volume) is planted in future rows, and the test asserts it never appears in any history returned earlier.
- A Hypothesis property test generates random valid bar frames and checks that `history()` always equals a prefix of the original data.
- Mutating a returned history, or the original input, does not change later results.
- `tests/test_engine.py` repeats the checks through `Engine.history()`: the history inside a handler has exactly as many bars as have been processed, the future sentinel never appears early, and the engine has no public attribute that returns the data source or a DataFrame.
- The tests were also checked by deliberately breaking the handler (a slice one bar too long, ignoring the cursor, not copying the input) and confirming they failed. One of these, removing the `.copy()` in `history()`, is only detected on pandas 2, because pandas 3 copy-on-write makes the slice behave like a copy anyway. The copy is kept as a defence for older pandas.

**Ways lookahead could still enter.**

- Python cannot enforce privacy: code that reads `engine._data` or `handler._bars` bypasses the guarantee.
- A handler that already holds the original DataFrame (for example the same object that was used to build the `DataHandler`) can read it directly, so strategies should only be given the engine's `history()`.
- Same-bar fills are prevented by the broker's timestamp check and by the engine's queue order (see the fill-timing decision). They could still happen if an order stamped with an earlier time than its bar were handed to `SimulatedBroker.on_order` directly, before the broker's `on_market` for that bar, instead of going through the engine's event flow.
- Adjusted prices: Yahoo restates old prices using later splits and dividends, so history carries a little information from its own future.
- A daily bar's timestamp is its date, but its high, low and close are only known at the end of that day.
- Survivorship: choosing symbols that exist today bakes the future into the universe.
- Indicators computed by a strategy over a full frame it obtained some other way, outside the handler.

## 6. Testing strategy

- **Unit tests** for every module, with strict failure cases for each validation rule (`tests/test_events.py`, `tests/test_schema.py`, and so on).
- **Property tests** with Hypothesis for the no-lookahead invariant.
- **Engine tests** cover FIFO ordering, draining before the next bar, handler registration order, strict mode, the per-bar limit (including its boundary), and handler errors propagating unchanged. Each of these was checked by deliberately breaking the engine and confirming that a test fails.
- **Broker and cost tests** run a real `Engine` over a real `DataHandler` with a stand-in strategy that sends orders on chosen bars. They check that an order created on bar t fills at bar t+1's open whatever order the handlers were registered in, that an order on the last bar stays pending, slippage direction, clamping, fees, limit-order fills, cancels, and a Hypothesis test that every fill lies inside its bar and strictly after its order. These were also checked by breaking the code on purpose.
- **Order tests** cover every allowed and forbidden status transition, fill validation, float-dust handling, the limit-fill rule on both sides, the manager, and Hypothesis tests that random sequences of operations never leave an order inconsistent. These were also checked by breaking the code on purpose.
- **Fixture files** for the CSV loader: small CSVs under `tests/fixtures/` covering clean, unsorted, Yahoo-style, missing-column, bad-date, duplicate and invalid-bar cases.
- **No network in tests.** The Yahoo tests replace `yfinance` with a fake module that records calls and returns canned frames. They cover cache hit, miss and refresh, both column layouts, timezone handling, empty results, invalid data and missing dependencies.
- **Pandas versions.** The suite has been run against both pandas 2.x and 3.x.
- **CI** runs `ruff`, `mypy` and `pytest` on every push through GitHub Actions. The check order matters: a failure in an earlier step stops later ones.

## 7. Known limitations

- The data layer, the engine loop, the order lifecycle, the simulated broker and portfolio accounting exist, but the strategy interface and metrics are **Planned**. The portfolio enforces no cash or leverage limits and does not model dividends or interest. It also keeps no trade log yet.
- One symbol per frame and per `DataHandler`. Multi-asset support is **Planned** for Week 4.
- Yahoo loading is daily bars only.
- Dates in CSV files use pandas' inference, so a day-first format such as `03/04/2024` would be read month-first.
- The symbol travels in `df.attrs["symbol"]`. Pandas does not always preserve `attrs` across operations such as merges.
- Only market and limit orders exist. There are no stop orders, orders always fill in full with no volume limit, and the limit-fill rule ignores volume and queue position.
- Slippage is a fixed number of basis points. It does not depend on order size, volatility or volume.
- Orders still open when the data ends are left open, not cancelled.
- Strict validation can reject real data that has minor flaws.
- Prices are floats, timestamps may be naive, and Yahoo prices are adjusted retroactively.

## 8. Open questions

- Should the engine reject a handler's follow-up event whose timestamp is earlier than the current bar? Nothing checks this today.
- Should `OrderEvent` and `FillEvent` carry an order id, instead of the applier naming the order?
- Should a fill be limited by the bar's traded volume, with the rest filled on later bars?
- Should the broker, rather than the strategy, stamp each order with the current bar's time, so the next-bar rule does not depend on the strategy stamping it correctly?
- Should `Engine.run()` be resumable or restartable, or is one run per `DataHandler` enough? Today a second call finds no bars left.
- Should timestamps be forced to timezone-aware UTC at the boundary?
- What is the repair policy for bad bars: drop, fix, or always fail? Today the answer is "fail", with one narrow exception.
- Should money be modelled with `Decimal` or integers instead of floats?
- Should Yahoo's `end` date be inclusive to match what most people expect?
- How should `DataHandler` serve several symbols in lockstep, and where should symbol metadata live if not in `attrs`?
- Which fill model is realistic enough: next open only, or with a volume-based slippage model?
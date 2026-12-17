# quantforge design

Status: first draft, end of Week 1. Parts that do not exist yet are marked **Planned**; everything else describes code that is in the repository today.

## 1. Overview and goals

quantforge is a Python backtesting framework with a reinforcement-learning trading layer on top. The problem it targets is that many backtests are quietly wrong: they use future data by accident, ignore trading costs, or validate on a single train/test split.

Goals, in priority order:

1. **Correctness over speed.** A strategy must never be able to see data from its own future.
2. **Bad data stops at the door.** Every data source is validated before it reaches the engine.
3. **Repeatable runs.** The same inputs give the same results, including cached downloads.
4. **One engine for everything.** Classical strategies and the RL agent (Planned) run through the same event loop under the same costs.

Week 1 delivers the data layer: events, validation, two loaders and a replay handler. The engine, broker, portfolio, metrics and RL layers are **Planned** for Weeks 2-7 (see `docs/ROADMAP.md`).

## 2. Architecture

```mermaid
flowchart LR
    CSV[CSV file] --> LC[load_csv]
    YF[Yahoo Finance] --> LY[load_yahoo]
    LY <--> CACHE[(Parquet cache)]
    LC --> V[validate_bars]
    LY --> V
    V --> DH[DataHandler]
    DH -->|MarketEvent| LOOP[Event loop - Planned]
    DH -->|history| STRAT[Strategy - Planned]
    STRAT -.->|SignalEvent| PORT[Portfolio - Planned]
    PORT -.->|OrderEvent| BROKER[Broker - Planned]
    BROKER -.->|FillEvent| PORT
    ENV[Gymnasium env - Planned] -.-> LOOP
```

Solid lines exist today. Dashed lines and nodes marked Planned do not. `SignalEvent`, `OrderEvent` and `FillEvent` are already defined in `events.py`, but nothing produces or consumes them yet.

Data flow today: a loader reads bars into a pandas DataFrame, `validate_bars` checks it, and `DataHandler` replays it one bar at a time as `MarketEvent`s while answering `history()` queries from a cursor.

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

## 4. Key decisions

Each entry: the decision, the reason, and the trade-off.

**Event-driven engine rather than vectorized.** Bars flow through the system one event at a time. This makes lookahead structurally hard (a strategy only ever holds what it was handed), and it can later model fills, costs and an RL environment with the same code. The trade-off is speed: a Python event loop is much slower than vectorized array maths. Details in `docs/decisions/0001-event-driven-engine.md`.

**Events are frozen and validate themselves.** Each event is an immutable dataclass whose `__post_init__` rejects invalid values (non-positive prices, negative volume, inconsistent OHLC, a limit order without a limit price). An invalid event can therefore never enter the engine. Trade-off: every construction pays a small validation cost, and a real data feed with one bad bar raises an error instead of passing through.

**Quantity is always positive; the side carries direction.** `OrderEvent` and `FillEvent` hold a positive quantity and a `Side` (BUY or SELL). This avoids sign confusion between orders and fills. Trade-off: code that wants a signed position change must combine the two.

**Floats and naive timestamps for now.** Prices and quantities are floats, so exact decimal accounting is out of scope. Timestamps may be timezone-naive; enforcing UTC may come later. Both keep the first version simple at the cost of precision and clarity at timezone boundaries.

**Validate, never repair.** `validate_bars` raises on bad data and returns a copy when the data is fine. It never fixes anything, so a problem in the source is visible instead of hidden. The one exception is in the Yahoo loader, which drops rows that have no prices at all (Yahoo returns these on some holidays). Rows with only some prices missing are rejected. Trade-off: strict checks mean some real-world files need cleaning before they load.

**Validate before returning, and before caching.** Both loaders pass their result through `validate_bars`. The Yahoo loader validates before writing the cache, so bad data is never saved. A cached file that is corrupt, or that no longer passes validation, triggers a fresh download.

**Yahoo prices are adjusted; the cache never refreshes on its own.** Requests use `auto_adjust=True`, so a split does not appear as a crash. The cache key is the symbol and date range, and cached data is reused until `refresh=True` is passed. This keeps runs repeatable, but means Yahoo's later corrections are not picked up automatically. `end` is exclusive, as in yfinance.

**Fill timing: a signal on bar t fills at bar t+1's open. Planned.** A strategy that sees bar t's close cannot trade at that close. This rule belongs to the Week 2 broker, and is recorded here because breaking it is one of the most common causes of unrealistic backtests.

**Optional dependencies are optional.** `yfinance` and `pyarrow` live in a `data` extra and `yfinance` is imported lazily inside `load_yahoo`, so the rest of the package works without them. A missing dependency raises an `ImportError` that says how to install it.

## 5. The no-lookahead guarantee

**How it is enforced.** `DataHandler` validates the bars and keeps its own private copy, so later changes to the caller's frame cannot affect it. It tracks a cursor (the number of bars handed out). `history()` slices rows up to the cursor with an exclusive end, so the next bar is never included, and it returns a fresh copy on every call. There is no public accessor for the full frame, and the total bar count is not exposed; `has_next()` is the only signal that data remains.

**How it is tested** (`tests/test_handler.py`):

- At every step, `history()` has exactly one more row than the step before, and its last timestamp equals the bar just returned.
- A sentinel value (a huge volume) is planted in future rows, and the test asserts it never appears in any history returned earlier.
- A Hypothesis property test generates random valid bar frames and checks that `history()` always equals a prefix of the original data.
- Mutating a returned history, or the original input, does not change later results.
- The tests were also checked by deliberately breaking the handler (a slice one bar too long, ignoring the cursor, not copying the input) and confirming they failed. One of these, removing the `.copy()` in `history()`, is only detected on pandas 2, because pandas 3 copy-on-write makes the slice behave like a copy anyway. The copy is kept as a defence for older pandas.

**Ways lookahead could still enter.**

- Python cannot enforce privacy: code that reads `handler._bars` bypasses the guarantee. The engine must give strategies the output of `history()`, never the handler.
- Same-bar fills (see the fill-timing decision). Not yet enforced because no broker exists.
- Adjusted prices: Yahoo restates old prices using later splits and dividends, so history carries a little information from its own future.
- A daily bar's timestamp is its date, but its high, low and close are only known at the end of that day.
- Survivorship: choosing symbols that exist today bakes the future into the universe.
- Indicators computed by a strategy over a full frame it obtained some other way, outside the handler.

## 6. Testing strategy

- **Unit tests** for every module, with strict failure cases for each validation rule (`tests/test_events.py`, `tests/test_schema.py`, and so on).
- **Property tests** with Hypothesis for the no-lookahead invariant.
- **Fixture files** for the CSV loader: small CSVs under `tests/fixtures/` covering clean, unsorted, Yahoo-style, missing-column, bad-date, duplicate and invalid-bar cases.
- **No network in tests.** The Yahoo tests replace `yfinance` with a fake module that records calls and returns canned frames. They cover cache hit, miss and refresh, both column layouts, timezone handling, empty results, invalid data and missing dependencies.
- **Pandas versions.** The suite has been run against both pandas 2.x and 3.x.
- **CI** runs `ruff`, `mypy` and `pytest` on every push through GitHub Actions. The check order matters: a failure in an earlier step stops later ones.

## 7. Known limitations

- Only the data layer exists. There is no engine, broker, portfolio, strategy interface or metrics yet (**Planned**).
- One symbol per frame and per `DataHandler`. Multi-asset support is **Planned** for Week 4.
- Yahoo loading is daily bars only.
- Dates in CSV files use pandas' inference, so a day-first format such as `03/04/2024` would be read month-first.
- The symbol travels in `df.attrs["symbol"]`. Pandas does not always preserve `attrs` across operations such as merges.
- Strict validation can reject real data that has minor flaws.
- Prices are floats, timestamps may be naive, and Yahoo prices are adjusted retroactively.

## 8. Open questions

- Should timestamps be forced to timezone-aware UTC at the boundary?
- What is the repair policy for bad bars: drop, fix, or always fail? Today the answer is "fail", with one narrow exception.
- Should money be modelled with `Decimal` or integers instead of floats?
- Should Yahoo's `end` date be inclusive to match what most people expect?
- How should `DataHandler` serve several symbols in lockstep, and where should symbol metadata live if not in `attrs`?
- Which fill model is realistic enough: next open only, or with a volume-based slippage model?
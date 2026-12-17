# 0001: Use an event-driven engine

- **Status:** Accepted
- **Date:** 2026-12-17

## Context

quantforge must run trading strategies over historical data, and later a reinforcement-learning agent, and produce results a reader can trust. The most damaging failure of a backtester is lookahead bias: a strategy that is, even by accident, able to use information from its own future. Such a backtest looks profitable and means nothing.

The engine also has to model things that matter for realism and for RL: orders that are placed and filled at different times, trading costs, and a step-by-step interface that a Gymnasium environment can wrap.

## Decision

Build the engine around events processed one at a time. Market data is replayed by a `DataHandler` that emits one `MarketEvent` per bar and answers history queries only up to the current bar. Strategies, the portfolio and the broker (**Planned** for Week 2 onward) communicate through `SignalEvent`, `OrderEvent` and `FillEvent`, which are already defined in `src/quantforge/events.py`.

Only the data side of this exists today: events, validation, the loaders and `DataHandler`.

## Alternatives considered

**Vectorized backtesting.** Compute signals and returns for the whole history with array operations (the approach of many pandas-based tools).

- Pros: much faster, and shorter to write for simple strategies.
- Cons: the full history is in memory when the strategy runs, so lookahead is one wrong `shift()` away and is hard to see in review. Order timing, partial fills and costs are awkward to express, and it does not give an RL environment a natural step interface.

**Hybrid: vectorized signals, event-driven execution.** Compute signals in bulk, then replay orders through an event loop.

- Pros: faster signal research while keeping realistic execution.
- Cons: the lookahead risk returns at the signal stage, which is the most error-prone part. It adds a second code path to maintain.

## Consequences

Positive:

- Lookahead is structurally hard. A strategy only receives what the handler has handed out, and this is checked by tests (an exact-size history at every step, a planted future sentinel, and a Hypothesis property test).
- The same loop serves classical strategies, cost modelling and an RL environment.
- Each component (data, strategy, portfolio, broker) can be tested on its own with plain event objects.

Negative:

- Slower than vectorized code, because a Python loop handles every bar. Hot paths may need profiling and optimisation (Week 8 in the roadmap).
- More code and more moving parts than a vectorized script.
- The guarantee depends on discipline: Python cannot hide `handler._bars`, so the engine must pass strategies the result of `history()` and never the handler itself.

## Related

- `docs/DESIGN.md`, sections 4 and 5
- `src/quantforge/events.py`, `src/quantforge/data/handler.py`
- `tests/test_handler.py`
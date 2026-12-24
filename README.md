# quantforge

An event-driven backtesting engine with a reinforcement-learning trading layer, built in Python.

`quantforge` simulates trading strategies bar by bar so that a strategy can never see future data. On top of that engine it provides a Gymnasium environment and a TDQN-style deep RL agent, evaluated against classical baselines with walk-forward validation.

> **Status:** in active development. See [docs/ROADMAP.md](docs/ROADMAP.md) for the plan and the checklist below for what works today.

---

## Why this project

Most backtests are quietly wrong: lookahead bias, ignored costs, and overfitting to one train/test split. This project is built around avoiding those mistakes:

- **No lookahead by construction.** Strategies receive data through an event loop that only ever exposes the past.
- **Realistic execution.** Orders go through a simulated broker with fees and slippage.
- **Honest evaluation.** Walk-forward validation, standard risk metrics, and baseline comparisons.
- **Tested accounting.** Portfolio invariants (cash + positions = equity) are checked by unit and property-based tests.

## Features

Tick items off as they land.

- [ ] Data layer: CSV and Yahoo Finance loaders with Parquet caching and validation
- [ ] Event-driven engine (market, signal, order, fill events)
- [ ] Simulated broker with configurable fees and slippage
- [ ] Portfolio and position accounting
- [ ] Strategy interface plus baselines (buy-and-hold, SMA crossover, mean reversion)
- [ ] Metrics: CAGR, Sharpe, Sortino, max drawdown, Calmar, turnover
- [ ] Walk-forward evaluation with embargo
- [ ] YAML-configured runs and a CLI
- [ ] Gymnasium trading environment
- [ ] TDQN-style DQN agent (PyTorch)
- [ ] Experiment runner and report generator

## Architecture

```mermaid
flowchart LR
    D[DataHandler] -->|MarketEvent| E[Event Loop]
    E -->|bar history| S[Strategy]
    S -->|SignalEvent| P[Portfolio]
    P -->|OrderEvent| B[Broker]
    B -->|FillEvent| P
    P --> M[Metrics & Report]
    A[RL Agent] -.acts as.-> S
    G[Gymnasium Env] -.wraps.-> E
    A --- G
```

The RL agent plugs in as just another strategy through the Gymnasium environment, so every strategy is evaluated by the same engine under the same costs.

## Project structure

```
quantforge/
├── src/quantforge/
│   ├── cli.py              # local-CSV backtest command
│   ├── config.py           # pydantic config models
│   ├── events.py           # event dataclasses
│   ├── data/               # loaders, cache, validation
│   ├── engine/             # event loop, clock
│   ├── execution/          # broker, fees, slippage, orders
│   ├── portfolio/          # positions and accounting
│   ├── strategies/         # buy-and-hold (general interface planned)
│   ├── rl/                 # env, features, rewards, agents, training
│   └── evaluation/         # metrics, walk-forward, reports
├── tests/                  # unit, integration, property-based
├── configs/                # example YAML runs
├── docs/                   # roadmap, architecture, design decisions
├── notebooks/              # exploration only, no core logic
└── .github/workflows/      # CI
```

## Quickstart

```bash
git clone https://github.com/<your-username>/quantforge.git
cd quantforge
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

Run the implemented buy-and-hold backtest with a local OHLCV CSV:

```bash
quantforge backtest --csv data/AAPL.csv --symbol AAPL --initial-cash 10000 --quantity 10
```

The order is submitted on the first bar and can fill no earlier than the next
bar. This minimal command uses the broker's default zero-fee and zero-slippage
models; a one-bar input leaves the order pending.

## Writing a strategy

A general strategy interface and registry are planned. The current built-in
example is `BuyAndHold`, which emits one market buy order on its first bar.

```python
from quantforge.strategies import BuyAndHold

strategy = BuyAndHold(quantity=10)
```

## Evaluation methodology

Results are reported out-of-sample using walk-forward splits with an embargo gap between train and test windows. Every strategy is compared against buy-and-hold under identical costs. A dedicated test shifts the input data to confirm that strategies cannot profit from future information.

## Results

_To be filled in once the experiments are run (Week 7)._

## Development

```bash
make lint      # ruff
make typecheck # mypy
make test      # pytest with coverage
```

CI runs lint, type checks and tests on every push. Design decisions are recorded in [DESIGN.md](DESIGN.md).

## References

- Théate, T. & Ernst, D. (2021). *An application of deep reinforcement learning to algorithmic trading.* Expert Systems with Applications.
- López de Prado, M. (2018). *Advances in Financial Machine Learning.* Wiley.

## Disclaimer

This is a research and engineering project, not financial advice. Backtested performance does not predict real-world results.

## License

MIT

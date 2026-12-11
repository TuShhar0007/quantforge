# Roadmap: 8 weeks to v0.1.0

Goal: a tested, documented, event-driven backtester with an RL agent, built with daily commits.

## Daily loop

1. Pick one small issue (create it on GitHub first, so history shows planning).
2. Write the test first, or at least alongside the code.
3. Build with your terminal AI assistant, then **read the whole diff** before committing.
4. Commit with a clear message (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`).
5. Keep a short `docs/dev-log.md` noting what the AI got wrong or what you changed and why.

Merge through short-lived branches and PRs for bigger features. Keep CI green.

---

## Week 1: Foundations and data layer

**Deliverable:** CI is green and bars can be loaded, validated and streamed one at a time.

- **Day 1:** Init repo, `pyproject.toml`, ruff, mypy, pytest, pre-commit, GitHub Actions, MIT license, stub README
- **Day 2:** `events.py` and a `Bar` dataclass with schema validation
- **Day 3:** CSV loader plus tests with fixture files
- **Day 4:** Yahoo Finance loader with Parquet cache
- **Day 5:** Data validation (sorted timestamps, duplicates, gaps, NaNs) with clear errors
- **Day 6:** `DataHandler` that yields one bar at a time and exposes only past history; test that future data is unreachable
- **Day 7:** First draft of `DESIGN.md` and ADR-001 (event-driven vs vectorized, and why)

## Week 2: Engine, broker and portfolio

**Deliverable:** buy-and-hold runs end to end from the CLI.

- **Day 8:** Event queue and main loop
- **Day 9:** Order types (market, limit) and order lifecycle
- **Day 10:** Broker with fee and slippage models
- **Day 11:** Portfolio: cash, positions, average cost, realised and unrealised PnL
- **Day 12:** Invariant tests (equity = cash + marked positions), edge cases (short, partial fills)
- **Day 13:** Buy-and-hold strategy plus `quantforge backtest` CLI command
- **Day 14:** Refactor, update docs, tag `v0.0.1`

## Week 3: Strategies and metrics

**Deliverable:** three baseline strategies with a metrics report.

- **Day 15:** `Strategy` base class and registry
- **Day 16:** SMA crossover
- **Day 17:** Mean-reversion strategy (z-score)
- **Day 18:** Metrics: CAGR, volatility, Sharpe, Sortino
- **Day 19:** Max drawdown, Calmar, turnover, win rate
- **Day 20:** Equity-curve and drawdown plots; Markdown report output
- **Day 21:** Golden regression test (fixed data gives fixed results) and property-based tests with Hypothesis

## Week 4: Evaluation rigor and configuration

**Deliverable:** reproducible, config-driven, leak-free evaluation.

- **Day 22:** Pydantic config models and YAML loading
- **Day 23:** Multi-asset support
- **Day 24:** Walk-forward splitter
- **Day 25:** Embargo and purging between train and test
- **Day 26:** Lookahead detector test (shift data, results must not improve)
- **Day 27:** Benchmark comparison and seed management for reproducibility
- **Day 28:** Docs pass, `ARCHITECTURE.md` with the diagram, tag `v0.1.0-alpha`

## Week 5: Gymnasium environment

**Deliverable:** a valid trading environment that a random agent can run in.

- **Day 29:** `TradingEnv` skeleton wrapping the engine
- **Day 30:** Action space (for example long, flat, short) and position handling
- **Day 31:** Feature builder (windowed returns, volatility, position state)
- **Day 32:** Reward functions (log return, differential Sharpe)
- **Day 33:** Transaction costs inside the env; env tests
- **Day 34:** Run `gymnasium.utils.env_checker`; random-agent and always-long baselines
- **Day 35:** Docs and a notebook demonstrating the env

## Week 6: The agent

**Deliverable:** a DQN/TDQN agent that trains and checkpoints.

- **Day 36:** Replay buffer with tests
- **Day 37:** Q-network (PyTorch) and epsilon-greedy policy
- **Day 38:** Target network, Double DQN update
- **Day 39:** Training loop with logging (CSV or TensorBoard)
- **Day 40:** Checkpointing and resume
- **Day 41:** Train on a first ticker, then debug unstable training
- **Day 42:** `quantforge train` CLI command; seed-controlled reproducibility check

## Week 7: Experiments and analysis

**Deliverable:** honest comparison of RL vs baselines, out of sample.

- **Day 43:** Experiment runner over multiple tickers and splits
- **Day 44:** Run RL vs buy-and-hold vs SMA vs mean reversion
- **Day 45:** Cost-sensitivity experiment (fees and slippage)
- **Day 46:** Reward-function ablation
- **Day 47:** Multiple seeds and confidence intervals
- **Day 48:** Results table and charts in the README
- **Day 49:** Write an analysis, including where the agent fails and why (overfitting, regime shift)

## Week 8: Performance, polish and release

**Deliverable:** `v0.1.0` release.

- **Day 50:** Profile the engine and optimise hot paths
- **Day 51:** Type-check strictness and test coverage target (aim for 85% or more)
- **Day 52:** Docs site (MkDocs) or a thorough `docs/` folder
- **Day 53:** Dockerfile and a one-command reproduction script
- **Day 54:** Demo recording (asciinema) and README polish
- **Day 55:** CHANGELOG, release notes, tag `v0.1.0`
- **Day 56:** Open "future work" issues (live paper trading, order-book data, portfolio-level RL)

---

## After v0.1.0 (keeps the repo active)

- Add a new strategy or feature each week from the issue list
- Try other agents (PPO, A2C) via Stable-Baselines3 against your own TDQN
- Add intraday data support
- Write a blog-style post on a bug you found (for example, a leakage bug you introduced and caught)

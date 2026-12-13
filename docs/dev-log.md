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
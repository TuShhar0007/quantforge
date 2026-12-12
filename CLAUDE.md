# Project conventions

- Python 3.10+, src layout (`src/quantforge/`), tests in `tests/`
- Strict type hints (mypy strict), docstrings on public classes and functions
- Lint with ruff, test with pytest. All three checks must pass before committing: `ruff check .`, `mypy src`, `pytest`
- Never use future data: strategies only see past bars. Flag anything that could cause lookahead bias
- Keep changes small and scoped to the task; don't edit unrelated files
- Write tests alongside every feature, including edge cases
- Commit messages follow conventional commits (feat:, fix:, test:, docs:, chore:)
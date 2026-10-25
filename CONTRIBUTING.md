# Contributing

This is a single-maintainer research repo, but every change goes through the same checks CI runs.

## Set up

```bash
uv sync
uv run pytest
```

Add a dependency with `uv add <package>` (or `uv add --dev <package>` for tooling) so `pyproject.toml` and `uv.lock` change together.
CI runs `uv sync --locked` and fails when the two disagree.

## Before you push

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest --cov
```

The coverage gate lives in `[tool.coverage.report] fail_under` in `pyproject.toml`.
Raise it when you add tests, never lower it to get a change through.

## Tests

- Name test files `test_*.py` and keep them next to the component they cover, or in `backtest/tests/`.
- Never hit the network. `conftest.py` blocks sockets past loopback and every `curl_cffi` request, so mock the HTTP call instead.
- Never read the real 1-minute archive. Use the `synthetic_archive` fixture or build a small frame with the `synth` fixture.
  If a check only makes sense on real data, mark it `@pytest.mark.needs_data` and it will skip in CI.
- For a server, load it with the `load_module` fixture (three components ship a `server.py`) and drive its handler on a `127.0.0.1:0` socket.
- For a research script that does `from backtest import ...`, load it with the `legacy_module` fixture, which stands `backtest/backtest.py` in for that import.
- When an engine signal ports a study script, add a test that runs both on the same synthetic bars and compares them bar for bar, as `backtest/tests/test_signal_fourcond.py` does.
- A bug fix lands with a test that fails without the fix.

## Code layout

- `backtest/engine/`, the dashboards, `news-alerts/` and the tests are maintained code, formatted by `ruff format`.
- Research scripts in `backtest/` are records of finished experiments and skip the formatter through `backtest/ruff.toml`.
  Do not reformat or rewrite one unless you are changing what it computes, and record any changed verdict in `docs/RESEARCH-LOG.md`.
- Keep files under 500 lines. Split by responsibility, as `alert-system/aliceblue.py` was split out of `server.py`.

## House rules for strategy work

These come from `CLAUDE.md` and each one has cost real money or time when skipped.

1. Read `docs/RESEARCH-LOG.md` before proposing a strategy. Most obvious ideas are already refuted there with numbers.
2. Report every backtest net of Indian costs. Gross numbers are noise.
3. Tune on 2022 to 2024 only. 2025 to 2026 is the holdout, and `purpose: tune` configs cannot read it.
4. Validate a winner on the liquid-50 universe with at least 3 bp slippage.
5. Signals fire on closed candles only, in live code and in backtests.
6. Never commit `config.json`, `session.json`, `.env` or any credential.
7. Never rewrite `alert-system/signals_history.jsonl` or `buildup-scanner/history/`; they are append-only captured data.

## Commits

Use Conventional Commits, for example `fix(alert-system): parse epoch candle times`.
Keep each commit to one change, and land behavior changes together with their tests.

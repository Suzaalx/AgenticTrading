"""Final multi-stock study: every system on the same bars, dates, cadence and position cap.

    # rule + RL baselines on 4 stocks x 8 quarterly windows (no LLM, minutes)
    uv run --extra rl python scripts/multistock_study.py baselines

    # LLM head-to-head on the post-cutoff window, one stock per call (free-tier quotas)
    SENTINEL_LLM__PROVIDER=gemini uv run --extra rl --extra tradingagents \
        python scripts/multistock_study.py llm --symbol AAPL --model gemini-3.5-flash-lite

    # tables + figures for the report
    uv run python scripts/multistock_study.py summarize

Fairness rules applied to every row (the professor's feedback on PR 3 / midterm):
- same cadence: every pipeline, rule and RL included, decides only on the same bars
  (``rule_cadence="same"``); fills at the next open with 5 bps slippage;
- same position cap: 100% of equity for every system (``max_position_pct_equity=100``);
- same information: price/indicator history only (Sentinel replay has no news, and
  TradingAgents runs its market analyst only: ``tradingagents_price``);
- no look-ahead: decisions use bars up to the decision date; the RL ensemble is trained
  on 2012-2024 only; the LLM window (Sep-Nov 2026) is after the models' training data.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
from datetime import date
from pathlib import Path

from sentinel.config.settings import load_settings
from sentinel.eval import ExperimentSpec, run_experiment
from sentinel.eval.experiment import load_result_rows
from sentinel.store.db import connect, run_migrations, sentinel_home

SYMBOLS = ("AAPL", "MSFT", "NVDA", "TSLA")
WINDOWS = {
    "2025Q1": (date(2025, 1, 2), date(2025, 3, 31)),
    "2025Q2": (date(2025, 4, 1), date(2025, 6, 30)),
    "2025Q3": (date(2025, 7, 1), date(2025, 9, 30)),
    "2025Q4": (date(2025, 10, 1), date(2025, 12, 31)),
    "2026Q1": (date(2026, 1, 2), date(2026, 3, 31)),
    "2026Q2": (date(2026, 4, 1), date(2026, 6, 30)),
    "2026Q3": (date(2026, 7, 1), date(2026, 9, 30)),

}
LLM_WINDOW = (date(2026, 8, 31), date(2026, 11, 27))
BASELINES = ("buy_hold", "sma_trend", "rl_v2", "rl_v2_cautious")
LLM_PIPELINES = ("sentinel_debate_on", "sentinel_debate_off_judge", "tradingagents_price")
RL_POLICY = sentinel_home() / "models" / "rl_v2_ensemble"  # drawdown penalty 0.1 (best 2023-24 validation Sharpe)
RL_CAUTIOUS = sentinel_home() / "models" / "rl_v2_cautious"  # penalty 0.25: ~same validation Sharpe, ~half the exposure
OUT = Path("docs/study")


def _spec(experiment: str, symbols: tuple[str, ...], window: tuple[date, date], pipelines: tuple[str, ...],
          cadence: int | str, resume: bool = False) -> ExperimentSpec:
    return ExperimentSpec(
        experiment_id=experiment,
        symbols=list(symbols),
        start=window[0],
        end=window[1],
        pipelines=list(pipelines),
        cadence=cadence,
        rule_cadence="same",
        max_position_pct_equity=100.0,
        strategy_params={"rl_v2_policy": RL_POLICY, "rl_v2_cautious_policy": RL_CAUTIOUS},
        resume=resume,
    )


def baselines(cadence: int) -> None:
    for name, window in WINDOWS.items():
        exp = f"study_base_{name}"
        print(f"== {exp} {window[0]}..{window[1]}", flush=True)
        run_experiment(_spec(exp, SYMBOLS, window, BASELINES, cadence), print_table=True)


def llm(symbol: str, model: str, cadence: int, history_bars: int, pipelines: tuple[str, ...]) -> None:
    settings = load_settings(Path.cwd())
    settings = settings.model_copy(update={
        "llm": settings.llm.model_copy(update={"quick_model": model, "deep_model": model, "role_models": {}}),
        "pipeline": settings.pipeline.model_copy(update={"analyst_history_bars": history_bars}),
    })
    exp = f"study_llm_{symbol}"
    run_experiment(_spec(exp, (symbol,), LLM_WINDOW, pipelines, cadence, resume=True), settings=settings,
                   print_table=True)


def llm_baselines(cadence: int) -> None:
    """Rule/RL rows for the LLM window at the LLM cadence, in each stock's LLM experiment."""

    for sym in SYMBOLS:
        run_experiment(_spec(f"study_llm_{sym}", (sym,), LLM_WINDOW, BASELINES, cadence), print_table=True)


def _rows(experiment: str) -> list[dict]:
    db = sentinel_home() / "experiments" / experiment / "experiment.db"
    if not db.exists():
        return []
    conn = connect(db)
    try:
        run_migrations(conn)
        return [{**r.as_record(), "equity_curve": r.equity_curve} for r in load_result_rows(conn, experiment)]
    finally:
        conn.close()


def _decisions(experiment: str) -> list[dict]:
    """Per-decision trace for the LLM rows: plan stance/conviction, trader action, rating."""

    db = sentinel_home() / "experiments" / experiment / "experiment.db"
    if not db.exists():
        return []
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    out = []
    try:
        for r in conn.execute("SELECT run_id, agent, payload_json FROM reports ORDER BY run_id"):
            out.append({"run_id": r["run_id"], "agent": r["agent"], "payload": r["payload_json"]})
    except sqlite3.Error:
        pass
    finally:
        conn.close()
    return out


def summarize() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    data = {"windows": {k: [v[0].isoformat(), v[1].isoformat()] for k, v in WINDOWS.items()},
            "base": {}, "llm": {}}
    for name in WINDOWS:
        data["base"][name] = _rows(f"study_base_{name}")
    for sym in SYMBOLS:
        data["llm"][sym] = _rows(f"study_llm_{sym}")
    (OUT / "study_results.json").write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    print(f"wrote {OUT / 'study_results.json'}")


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("baselines")
    b.add_argument("--cadence", type=int, default=5)
    l_ = sub.add_parser("llm")
    l_.add_argument("--symbol", required=True)
    l_.add_argument("--model", required=True)
    l_.add_argument("--cadence", type=int, default=10)
    l_.add_argument("--history-bars", type=int, default=60)
    l_.add_argument("--pipelines", default=",".join(LLM_PIPELINES))
    lb = sub.add_parser("llm-baselines")
    lb.add_argument("--cadence", type=int, default=10)
    sub.add_parser("summarize")
    args = parser.parse_args()
    if args.cmd == "baselines":
        baselines(args.cadence)
    elif args.cmd == "llm":
        llm(args.symbol.upper(), args.model, args.cadence, args.history_bars, tuple(args.pipelines.split(",")))
    elif args.cmd == "llm-baselines":
        llm_baselines(args.cadence)
    else:
        summarize()


if __name__ == "__main__":
    asyncio.set_event_loop_policy(None)
    main()

"""Fairness controls for the final multi-stock study: same cadence, warm-started SMA trend,
price-only TradingAgents, and the improved RL baseline (rl_v2)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from sentinel.backtest.strategies.base import BarContext
from sentinel.backtest.strategies.sma_trend import SMATrendStrategy
from sentinel.eval import ExperimentSpec, run_experiment_async
from tests.eval.test_experiment import synthetic_bars
from tests.orchestrator._helpers import FixtureRouter, fake_llm, mandate, settings


def _ctx(bars: pd.DataFrame, upto: int, position_qty: float = 0.0) -> BarContext:
    history = bars.iloc[:upto]
    close = float(history["close"].iloc[-1])
    return BarContext(symbol="X", timestamp=history.index[-1], bar=history.iloc[-1], history=history,
                      cash=10_000.0 - position_qty * close, position_qty=position_qty,
                      position_value=position_qty * close, equity=10_000.0)


def test_sma_trend_is_state_based_and_uses_prehistory() -> None:
    bars = synthetic_bars(n=160)
    pre, window = bars.iloc[:60], bars.iloc[60:]
    cold = SMATrendStrategy(20, 50)
    warm = SMATrendStrategy(20, 50, prehistory=pre)
    assert cold.on_bar(_ctx(window, 5)).action == "HOLD"  # not enough window history
    close = bars["close"].iloc[:65]
    expected = "BUY" if close.iloc[-20:].mean() > close.iloc[-50:].mean() else "HOLD"
    assert warm.on_bar(_ctx(window, 5)).action == expected
    # state-based: while short > long it keeps asking to be long, whenever it is consulted
    up = pd.DataFrame({"close": np.linspace(100, 150, 80)}, index=pd.bdate_range("2025-01-02", periods=80))
    strat = SMATrendStrategy(5, 20)
    assert strat.on_bar(_ctx(up, 60)).action == "BUY"
    assert strat.on_bar(_ctx(up, 70, position_qty=10)).action == "HOLD"
    down = up.iloc[::-1].set_axis(up.index)
    assert strat.on_bar(_ctx(down, 60, position_qty=10)).action == "SELL"


@pytest.mark.asyncio
async def test_rule_cadence_same_limits_rules_to_agent_decision_bars(tmp_path: Path) -> None:
    bars = synthetic_bars()
    common: dict[str, Any] = dict(experiment_id="cad", symbols=["NVDA"], start=bars.index[0].date(),
                                  end=bars.index[-1].date(), pipelines=["sma_cross", "buy_hold"],
                                  cadence=10, strategy_params={"short_window": 5, "long_window": 20})
    daily = await run_experiment_async(ExperimentSpec(**common, out_dir=tmp_path / "d"), settings=settings(),
                                       mandate=mandate(), llm=fake_llm(), router=FixtureRouter(),
                                       bars={"NVDA": bars})
    same = await run_experiment_async(ExperimentSpec(**common, rule_cadence="same", out_dir=tmp_path / "s"),
                                      settings=settings(), mandate=mandate(), llm=fake_llm(),
                                      router=FixtureRouter(), bars={"NVDA": bars})
    by = {r.pipeline: r for r in daily}
    gated = {r.pipeline: r for r in same}
    assert by["sma_cross"].decisions == len(bars)
    assert gated["sma_cross"].decisions == len(range(0, len(bars), 10))
    assert json.loads(gated["buy_hold"].config)["cadence"] == 10
    assert json.loads(by["buy_hold"].config)["cadence"] == "daily"


def test_price_only_tradingagents_config(tmp_path: Path) -> None:
    pytest.importorskip("tradingagents")
    from sentinel.eval.pipelines import PIPELINES
    from sentinel.eval.tradingagents_adapter import ANALYSTS_KEY, tradingagents_config

    cfg = tradingagents_config(provider="gemini", quick_model="m", deep_model="m", workdir=tmp_path,
                               selected_analysts=("market",))
    assert cfg[ANALYSTS_KEY] == ("market",)
    assert ANALYSTS_KEY not in tradingagents_config(provider="gemini", quick_model="m", deep_model="m",
                                                    workdir=tmp_path)
    assert PIPELINES["tradingagents_price"].config["analysts"] == ["market"]


def test_rl_v2_features_have_no_lookahead() -> None:
    from sentinel.eval.rl_v2 import FEATURES, feature_frame

    close = synthetic_bars(n=150)["close"]
    full = feature_frame(close)
    cut = feature_frame(close.iloc[:100])
    assert list(full.columns) == list(FEATURES)
    pd.testing.assert_frame_equal(full.iloc[:100], cut)


def test_rl_v2_env_fills_next_open_and_penalises_drawdown() -> None:
    pytest.importorskip("gymnasium")
    from sentinel.eval.rl_v2 import WeeklyTradingEnv

    n = 200
    close = np.concatenate([np.full(100, 100.0), np.linspace(100, 60, 100)])
    frame = pd.DataFrame({"open": close, "close": close}, index=pd.bdate_range("2020-01-01", periods=n))
    flat = WeeklyTradingEnv([frame], dd_penalty=0.0, slippage_bps=0.0, episode_steps=4, seed=0)
    risky = WeeklyTradingEnv([frame], dd_penalty=2.0, slippage_bps=0.0, episode_steps=4, seed=0)
    for env in (flat, risky):
        env._reset_state(0, 120)  # inside the decline
    _, r_flat, *_ = flat.step(2)  # all-in
    _, r_risky, *_ = risky.step(2)
    assert r_flat < 0 and r_risky < r_flat  # the drawdown term adds to the raw loss
    _, r_cash, *_ = WeeklyTradingEnv([frame], dd_penalty=2.0, episode_steps=4, seed=0).step(0)
    assert r_cash == 0.0

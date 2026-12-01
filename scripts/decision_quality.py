"""Decision quality and significance for the final study (no new LLM calls).

    uv run --extra rl --with scipy python scripts/decision_quality.py

1. Hit rates: was each system's *view* on a decision date right about the next 10 trading days?
   Every system is scored on the same 28 LLM-window decision dates (7 per stock), using the
   stored LLM decisions and recomputing the rule/RL signals on those dates. The rule/RL signals
   are also scored on every weekly date of the 28 stock-quarters (n ~ 360) for context.
2. Full-size replay: the LLM systems' own calls, but sized at 100% when positive (and 0% when
   negative), through the same engine and fills. Separates "was the call right" from "was the bet
   big enough".
3. Significance: paired tests of each baseline against buy-and-hold over the 28 stock-quarters
   (bootstrap CIs, resampling whole quarters because stocks in one quarter move together;
   Wilcoxon signed-rank; sign test) and binomial tests on the hit rates.

Writes docs/study/decision_quality.md and *.csv.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from sentinel.backtest.engine import BacktestConfig, _is_cadence_step, run_backtest_async
from sentinel.config.settings import load_settings
from sentinel.core.models import Signal
from sentinel.data.router import DataRouter
from sentinel.eval.rl_v2 import EnsemblePolicy, feature_frame
from sentinel.store.db import sentinel_home

OUT = Path("docs/study")
SYMBOLS = ("AAPL", "MSFT", "NVDA", "TSLA")
LLM_WINDOW = (date(2026, 8, 31), date(2026, 11, 27))
CADENCE = 10
HORIZON = 10
MODELS = sentinel_home() / "models"
LABELS = {
    "sentinel_debate_on": "Sentinel, debate on",
    "sentinel_debate_off_judge": "Sentinel, debate off (same judge)",
    "tradingagents_price": "TradingAgents (price-only)",
    "rl_v2": "RL v2",
    "rl_v2_cautious": "RL v2, cautious",
    "sma_trend": "SMA 20/50 trend",
    "buy_hold": "Buy & hold (always long)",
}
RATING = {"buy": 1, "overweight": 1, "hold": 0, "underweight": -1, "sell": -1}
STANCE = {"bullish": 1, "neutral": 0, "bearish": -1}


def load(router: DataRouter, sym: str, start: date, end: date) -> pd.DataFrame:
    f = router.get_ohlcv(sym, start, end).copy()
    f.columns = [str(c).lower() for c in f.columns]
    f.index = pd.to_datetime(f.index).tz_localize(None) if getattr(f.index, "tz", None) else pd.to_datetime(f.index)
    return f.sort_index()


def fwd_return(full: pd.DataFrame, ts: pd.Timestamp, horizon: int) -> tuple[float, int]:
    """Open of the next bar -> open `horizon` bars later (or last close if the data ends first)."""

    i = full.index.get_loc(ts)
    if i + 1 >= len(full):
        return float("nan"), 0
    entry = float(full["open"].iloc[i + 1])
    j = i + 1 + horizon
    if j < len(full):
        return float(full["open"].iloc[j]) / entry - 1, horizon
    return float(full["close"].iloc[-1]) / entry - 1, len(full) - (i + 1)


def rule_views(full: pd.DataFrame, dates: list[pd.Timestamp], policies: dict[str, EnsemblePolicy]) -> dict[str, list[int]]:
    """+1/0/-1 view of each rule/RL system on each decision date (closes up to that date only)."""

    close = full["close"]
    feats = feature_frame(close)
    out: dict[str, list[int]] = {"sma_trend": [], "buy_hold": [], **{k: [] for k in policies}}
    weights = {k: 0.0 for k in policies}
    for ts in dates:
        c = close.loc[:ts]
        out["sma_trend"].append(1 if c.iloc[-20:].mean() > c.iloc[-50:].mean() else -1)
        out["buy_hold"].append(1)
        for name, pol in policies.items():
            obs = np.append(feats.loc[ts].to_numpy(np.float32), np.float32(weights[name])).astype(np.float32)
            target = pol.target(obs)
            weights[name] = target
            out[name].append({1.0: 1, 0.5: 0, 0.0: -1}[target])
    return out


def llm_views(sym: str) -> dict[str, dict[str, int]]:
    d = pd.read_csv(OUT / "llm_decisions.csv")
    d = d[d.symbol == sym]
    out: dict[str, dict[str, int]] = {}
    for p in ("sentinel_debate_on", "sentinel_debate_off_judge"):
        x = d[(d.pipeline == p) & (d.agent == "research_manager")]
        out[p] = {r.date: STANCE.get(str(r.stance).lower(), 0) for r in x.itertuples()}
    x = d[d.pipeline == "tradingagents_price"]
    out["tradingagents_price"] = {r.date: RATING.get(str(r.stance).lower(), 0) for r in x.itertuples()}
    return out


class ReplayStrategy:
    """Act on a fixed view per decision date: +1 -> 100% long, -1 -> flat, 0 -> keep the position."""

    def __init__(self, views: dict[str, int]) -> None:
        self.views = views

    def on_bar(self, context):  # type: ignore[no-untyped-def]
        v = self.views.get(context.timestamp.date().isoformat())
        if v == 1 and context.position_value < 0.95 * context.equity:
            return Signal(action="BUY", size=1.0)
        if v == -1 and context.position_qty > 0:
            return Signal(action="SELL", size=1.0)
        return Signal(action="HOLD", size=None)


async def replay(sym: str, window: pd.DataFrame, views: dict[str, int]) -> dict[str, float]:
    res = await run_backtest_async(BacktestConfig(
        symbol=sym, mode="rule", start=LLM_WINDOW[0], end=LLM_WINDOW[1], strategy=ReplayStrategy(views),
        cadence=CADENCE, starting_cash=10_000.0, slippage_bps=5.0, commission_usd=0.0, benchmark_symbol=sym,
        data=window, benchmark_data=window, persist=False, bootstrap_iterations=0, options_enabled=False))
    curve = res.equity_curve
    expo = float(np.mean([p["position_qty"] * p["close"] / p["equity"] for p in curve]))
    return {"total_return": res.total_return, "sharpe": res.sharpe, "max_drawdown": res.max_drawdown, "exposure": expo}


def binom(k: int, n: int) -> tuple[float, float, float]:
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    t = stats.binomtest(k, n, 0.5)
    ci = t.proportion_ci(0.95, method="wilson")
    return t.pvalue, ci.low, ci.high


def hit_table(rows: pd.DataFrame) -> pd.DataFrame:
    out = []
    for sys_, g in rows.groupby("system", sort=False):
        calls = g[g.view != 0]
        hits = int((np.sign(calls.fwd) == calls.view).sum())
        n = len(calls)
        p, lo, hi = binom(hits, n)
        up = g[g.view == 1].fwd.mean()
        not_up = g[g.view != 1].fwd.mean()
        neutral = g[g.view == 0].fwd.mean()
        down = g[g.view == -1].fwd.mean()
        out.append({"system": sys_, "decisions": len(g), "directional_calls": n, "hits": hits,
                    "hit_rate": hits / n if n else np.nan, "ci_low": lo, "ci_high": hi, "p_value": p,
                    "mean_fwd_when_bullish": up, "mean_fwd_otherwise": not_up,
                    "mean_fwd_when_neutral": neutral, "mean_fwd_when_bearish": down,
                    "n_bullish": int((g.view == 1).sum()), "n_neutral": int((g.view == 0).sum()),
                    "n_bearish": int((g.view == -1).sum())})
    return pd.DataFrame(out)


def paired_baselines() -> pd.DataFrame:
    df = pd.read_csv(OUT / "baselines_all_windows.csv")
    bh = df[df.pipeline == "buy_hold"].set_index(["window", "symbol"])
    rng = np.random.default_rng(0)
    quarters = sorted(df.window.unique())
    out = []
    for p in ("rl_v2", "rl_v2_cautious", "sma_trend"):
        x = df[df.pipeline == p].set_index(["window", "symbol"]).loc[bh.index]
        for metric, label in (("sharpe", "Sharpe"), ("total_return", "Return"), ("max_drawdown", "Max drawdown")):
            diff = (x[metric] - bh[metric]).rename("d").reset_index()
            mean = diff.d.mean()
            boots = []
            for _ in range(10_000):  # resample whole quarters (cluster bootstrap)
                qs = rng.choice(quarters, size=len(quarters), replace=True)
                boots.append(pd.concat([diff[diff.window == q] for q in qs]).d.mean())
            lo, hi = np.percentile(boots, [2.5, 97.5])
            nz = diff.d[diff.d.abs() > 1e-12]
            w_p = stats.wilcoxon(nz).pvalue if len(nz) >= 5 else np.nan
            better = int((nz > 0).sum())
            s_p = stats.binomtest(better, len(nz), 0.5).pvalue if len(nz) else np.nan
            out.append({"system": p, "metric": label, "mean_diff_vs_bh": mean, "ci_low": lo, "ci_high": hi,
                        "wilcoxon_p": w_p, "better": better, "worse": int((nz < 0).sum()),
                        "ties": int(len(diff) - len(nz)), "sign_test_p": s_p})
    return pd.DataFrame(out)


def breadth_hits(router: DataRouter, policies: dict[str, EnsemblePolicy]) -> pd.DataFrame:
    """Rule/RL views on every weekly date of the 28 stock-quarters, scored on the next 5 bars."""

    rows = []
    for sym in SYMBOLS:
        full = load(router, sym, date(2024, 6, 1), date(2026, 11, 30))
        window = full.loc["2025-01-02":"2026-09-30"]
        quarters = window.groupby(window.index.to_period("Q"))
        for _, q in quarters:
            dates = [ts for i, ts in enumerate(q.index) if _is_cadence_step(i, 5)]
            views = rule_views(full, dates, policies)
            for k, ts in enumerate(dates):
                f, _h = fwd_return(full, ts, 5)
                for s in ("sma_trend", "rl_v2", "rl_v2_cautious", "buy_hold"):
                    rows.append({"system": s, "symbol": sym, "date": ts.date().isoformat(), "view": views[s][k], "fwd": f})
    return pd.DataFrame(rows)


def pct(x: float) -> str:
    return "n/a" if pd.isna(x) else f"{x * 100:+.1f}%"


def main() -> None:
    router = DataRouter(settings=load_settings(Path.cwd()))
    policies = {"rl_v2": EnsemblePolicy(MODELS / "rl_v2_ensemble"), "rl_v2_cautious": EnsemblePolicy(MODELS / "rl_v2_cautious")}
    rows, replays = [], []
    for sym in SYMBOLS:
        full = load(router, sym, date(2026, 1, 2), date(2026, 11, 30))
        window = full.loc[str(LLM_WINDOW[0]):str(LLM_WINDOW[1])]
        dates = [ts for i, ts in enumerate(window.index) if _is_cadence_step(i, CADENCE)]
        rv = rule_views(full, dates, policies)
        lv = llm_views(sym)
        for k, ts in enumerate(dates):
            f, h = fwd_return(full, ts, HORIZON)
            day = ts.date().isoformat()
            for s in LABELS:
                view = rv[s][k] if s in rv else lv[s].get(day, 0)
                rows.append({"system": s, "symbol": sym, "date": day, "view": view, "fwd": f, "horizon": h})
        for s in ("sentinel_debate_on", "sentinel_debate_off_judge", "tradingagents_price"):
            r = asyncio.run(replay(sym, window, lv[s]))
            replays.append({"system": s, "symbol": sym, **r})
    dec = pd.DataFrame(rows)
    dec.to_csv(OUT / "decision_views.csv", index=False)
    hits = hit_table(dec)
    hits.to_csv(OUT / "hit_rates_llm_window.csv", index=False)
    breadth = breadth_hits(router, policies)
    bh_hits = hit_table(breadth)
    bh_hits.to_csv(OUT / "hit_rates_28_quarters.csv", index=False)
    rep = pd.DataFrame(replays)
    rep.to_csv(OUT / "full_size_replay.csv", index=False)
    paired = paired_baselines()
    paired.to_csv(OUT / "paired_tests.csv", index=False)
    actual = pd.read_csv(OUT / "llm_window_all.csv")

    md = ["## Hit rates in the LLM window (28 decision dates per system, next 10 trading days)\n",
          "| System | Bullish / neutral / bearish | Hit rate on directional calls (95% CI) | p vs 50% | Next-10-day return after bullish | ... neutral | ... bearish |",
          "|---|---|---|---|---|---|---|"]
    for r in hits.itertuples():
        md.append(f"| {LABELS[r.system]} | {r.n_bullish} / {r.n_neutral} / {r.n_bearish} | "
                  f"{'n/a' if pd.isna(r.hit_rate) else f'{r.hit_rate * 100:.0f}% of {r.directional_calls} ({r.ci_low * 100:.0f}-{r.ci_high * 100:.0f}%)'} | "
                  f"{'n/a' if pd.isna(r.p_value) else f'{r.p_value:.2f}'} | {pct(r.mean_fwd_when_bullish)} | {pct(r.mean_fwd_when_neutral)} | {pct(r.mean_fwd_when_bearish)} |")
    md += ["\n## Hit rates of the rule/RL views over the 28 stock-quarters (weekly dates, next 5 trading days)\n",
           "| System | Directional calls | Hit rate (95% CI) | p vs 50% | Mean 5-day return after a bullish view | ... after any other view |", "|---|---|---|---|---|---|"]
    for r in bh_hits.itertuples():
        md.append(f"| {LABELS[r.system]} | {r.directional_calls} | {r.hit_rate * 100:.0f}% ({r.ci_low * 100:.0f}-{r.ci_high * 100:.0f}%) | "
                  f"{r.p_value:.2f} | {pct(r.mean_fwd_when_bullish)} | {pct(r.mean_fwd_otherwise)} |")
    md += ["\n## Full-size replay of the LLM calls (bullish -> 100% long, bearish -> flat, neutral -> keep)\n",
           "| System | Stock | Actual return | Full-size return | Full-size max DD | Full-size exposure |", "|---|---|---|---|---|---|"]
    for r in rep.itertuples():
        a = actual[(actual.pipeline == r.system) & (actual.symbol == r.symbol)].total_return.iloc[0]
        md.append(f"| {LABELS[r.system]} | {r.symbol} | {pct(a)} | {pct(r.total_return)} | {pct(r.max_drawdown)} | {r.exposure * 100:.0f}% |")
    md += ["\n## Paired tests against buy-and-hold over the 28 stock-quarters\n",
           "| System | Metric | Mean difference vs B&H | 95% CI (quarter bootstrap) | Better / worse / tied | Wilcoxon p | Sign-test p |", "|---|---|---|---|---|---|---|"]
    for r in paired.itertuples():
        fmt = (lambda v: f"{v:+.2f}") if r.metric == "Sharpe" else pct
        md.append(f"| {LABELS[r.system]} | {r.metric} | {fmt(r.mean_diff_vs_bh)} | {fmt(r.ci_low)} to {fmt(r.ci_high)} | "
                  f"{r.better} / {r.worse} / {r.ties} | {r.wilcoxon_p:.3f} | {r.sign_test_p:.3f} |")
    md += ["\n## Do the LLM views separate good from bad periods? (permutation test on the mean 10-day return)\n",
           "| System | Group A | Group B | Mean after A | Mean after B | Permutation p |", "|---|---|---|---|---|---|"]
    sep = []
    for s_, a, b, an, bn in (("sentinel_debate_on", -1, 0, "bearish", "neutral"), ("sentinel_debate_off_judge", -1, 0, "bearish", "neutral"),
                             ("tradingagents_price", 1, 0, "Overweight", "Hold")):
        g = dec[dec.system == s_]
        x, y = g[g.view == a].fwd.to_numpy(), g[g.view == b].fwd.to_numpy()
        pv = stats.permutation_test((x, y), lambda u, v, axis: u.mean(axis=axis) - v.mean(axis=axis),
                                    n_resamples=20_000, random_state=0).pvalue
        sep.append({"system": s_, "a": an, "b": bn, "n_a": len(x), "n_b": len(y), "mean_a": x.mean(), "mean_b": y.mean(), "p": pv})
        md.append(f"| {LABELS[s_]} | {an} (n={len(x)}) | {bn} (n={len(y)}) | {pct(x.mean())} | {pct(y.mean())} | {pv:.2f} |")
    pd.DataFrame(sep).to_csv(OUT / "view_separation.csv", index=False)
    (OUT / "decision_quality.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    (OUT / "decision_quality.json").write_text(json.dumps({"hits": hits.to_dict(orient="records"),
        "breadth": bh_hits.to_dict(orient="records"), "replay": rep.to_dict(orient="records"),
        "paired": paired.to_dict(orient="records")}, indent=1, default=float))


if __name__ == "__main__":
    main()

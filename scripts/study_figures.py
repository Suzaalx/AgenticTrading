"""Tables (markdown + CSV) and figures (PNG) for the final multi-stock study.

Run after scripts/multistock_study.py:  uv run python scripts/study_figures.py
Outputs go to docs/study/.
"""

from __future__ import annotations

import json
import sqlite3
from itertools import pairwise
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from sentinel.store.db import sentinel_home

OUT = Path("docs/study")
EXP = sentinel_home() / "experiments"
SYMBOLS = ("AAPL", "MSFT", "NVDA", "TSLA")
WINDOWS = ("2025Q1", "2025Q2", "2025Q3", "2025Q4", "2026Q1", "2026Q2", "2026Q3")
# Fixed entity -> colour mapping (categorical slots in fixed order; buy-and-hold is the grey reference).
COLORS = {
    "sentinel_debate_on": "#2a78d6",
    "tradingagents_price": "#eb6834",
    "rl_v2": "#1baf7a",
    "sma_trend": "#eda100",
    "sentinel_debate_off_judge": "#e87ba4",
    "rl_v2_cautious": "#6250d6",
    "buy_hold": "#7a7974",
}
LABELS = {
    "sentinel_debate_on": "Sentinel (debate on)",
    "sentinel_debate_off_judge": "Sentinel (debate off, same judge)",
    "tradingagents_price": "TradingAgents (price-only)",
    "rl_v2": "RL v2 (PPO ensemble)",
    "rl_v2_cautious": "RL v2 cautious",
    "sma_trend": "SMA 20/50 trend",
    "buy_hold": "Buy & hold",
}
ORDER = list(LABELS)
LLM = ("sentinel_debate_on", "sentinel_debate_off_judge", "tradingagents_price")
TEXT, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"

plt.rcParams.update({
    "font.family": "Helvetica", "font.size": 10, "axes.edgecolor": MUTED, "axes.labelcolor": TEXT,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "figure.facecolor": "white",
    "axes.facecolor": "white", "legend.frameon": False,
})


def rows(experiment: str) -> pd.DataFrame:
    db = EXP / experiment / "experiment.db"
    if not db.exists():
        return pd.DataFrame()
    conn = sqlite3.connect(db)
    recs = []
    for metrics, equity in conn.execute(
        "SELECT metrics_json, equity_json FROM eval_results WHERE experiment_id = ?", (experiment,)
    ):
        rec = json.loads(metrics)
        rec["equity_curve"] = json.loads(equity or "[]")
        recs.append(rec)
    conn.close()
    frame = pd.DataFrame(recs)
    if not frame.empty:
        frame["exposure"] = [_avg_exposure(c) for c in frame["equity_curve"]]
        frame["fills"] = [_fills(c) for c in frame["equity_curve"]]
    return frame


def _avg_exposure(curve: list[dict]) -> float:
    if not curve:
        return 0.0
    vals = [(p["position_qty"] * p["close"]) / p["equity"] if p["equity"] else 0.0 for p in curve]
    return float(np.mean(vals))


def _fills(curve: list[dict]) -> int:
    q = [round(p["position_qty"], 6) for p in curve]
    return int(sum(1 for a, b in pairwise(q) if a != b) + (1 if q and q[0] > 0 else 0))


def baseline_table() -> pd.DataFrame:
    frames = []
    for w in WINDOWS:
        f = rows(f"study_base_{w}")
        if not f.empty:
            f["window"] = w
            frames.append(f)
    df = pd.concat(frames, ignore_index=True)
    bh = df[df.pipeline == "buy_hold"].set_index(["window", "symbol"])
    df["beats_bh_sharpe"] = [
        r.sharpe > bh.loc[(r.window, r.symbol), "sharpe"] for r in df.itertuples()
    ]
    df["smaller_dd_than_bh"] = [
        r.max_drawdown > bh.loc[(r.window, r.symbol), "max_drawdown"] for r in df.itertuples()
    ]
    df.drop(columns=["equity_curve"]).to_csv(OUT / "baselines_all_windows.csv", index=False)
    agg = df.groupby("pipeline").agg(
        cases=("total_return", "size"),
        mean_return=("total_return", "mean"),
        median_return=("total_return", "median"),
        mean_sharpe=("sharpe", "mean"),
        mean_max_dd=("max_drawdown", "mean"),
        worst_dd=("max_drawdown", "min"),
        mean_exposure=("exposure", "mean"),
        beats_bh_sharpe=("beats_bh_sharpe", "mean"),
        smaller_dd=("smaller_dd_than_bh", "mean"),
    )
    agg = agg.reindex([p for p in ORDER if p in agg.index])
    agg.to_csv(OUT / "baselines_summary.csv")
    return df


def llm_table() -> pd.DataFrame:
    frames = []
    for s in SYMBOLS:
        f = rows(f"study_llm_{s}")
        if not f.empty:
            frames.append(f)
    df = pd.concat(frames, ignore_index=True)
    df.drop(columns=["equity_curve"]).to_csv(OUT / "llm_window_all.csv", index=False)
    return df


def pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


def md_baselines(df: pd.DataFrame) -> str:
    agg = pd.read_csv(OUT / "baselines_summary.csv", index_col=0)
    lines = ["| System | Cases | Mean return | Median return | Mean Sharpe | Mean max DD | Worst DD | Avg exposure | Beats B&H Sharpe | Smaller DD than B&H |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for p, r in agg.iterrows():
        lines.append(f"| {LABELS[p]} | {int(r.cases)} | {pct(r.mean_return)} | {pct(r.median_return)} | {r.mean_sharpe:.2f} | "
                     f"{pct(r.mean_max_dd)} | {pct(r.worst_dd)} | {r.mean_exposure * 100:.0f}% | "
                     f"{'-' if p == 'buy_hold' else f'{r.beats_bh_sharpe * 100:.0f}%'} | "
                     f"{'-' if p == 'buy_hold' else f'{r.smaller_dd * 100:.0f}%'} |")
    return "\n".join(lines)


def md_llm(df: pd.DataFrame) -> str:
    lines = ["| Stock | System | Return | Sharpe | Max DD | Avg exposure | Position changes | Tokens / decision | Seconds / decision | Failed |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for s in SYMBOLS:
        for p in ORDER:
            r = df[(df.symbol == s) & (df.pipeline == p)]
            if r.empty:
                continue
            r = r.iloc[0]
            tok = f"{r.avg_tokens_per_decision:,.0f}" if p in LLM else "0"
            sec = f"{r.avg_wall_ms_per_decision / 1000:.0f}" if p in LLM else "<1"
            lines.append(f"| {s} | {LABELS[p]} | {pct(r.total_return)} | {r.sharpe:.2f} | {pct(r.max_drawdown)} | "
                         f"{r.exposure * 100:.0f}% | {r.fills} | {tok} | {sec} | {int(r.failed_decisions)}/{int(r.decisions)} |")
    return "\n".join(lines)


def md_llm_agg(df: pd.DataFrame) -> str:
    lines = ["| System | Mean return | Mean Sharpe | Mean max DD | Avg exposure | Tokens / decision | Seconds / decision |",
             "|---|---|---|---|---|---|---|"]
    for p in ORDER:
        r = df[df.pipeline == p]
        if r.empty:
            continue
        tok = f"{r.avg_tokens_per_decision.mean():,.0f}" if p in LLM else "0"
        sec = f"{r.avg_wall_ms_per_decision.mean() / 1000:.0f}" if p in LLM else "<1"
        lines.append(f"| {LABELS[p]} | {pct(r.total_return.mean())} | {r.sharpe.mean():.2f} | {pct(r.max_drawdown.mean())} | "
                     f"{r.exposure.mean() * 100:.0f}% | {tok} | {sec} |")
    return "\n".join(lines)


def fig_llm_equity(df: pd.DataFrame) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(11, 6.6), sharex=True)
    for ax, s in zip(axes.flat, SYMBOLS, strict=True):
        for p in ORDER:
            r = df[(df.symbol == s) & (df.pipeline == p)]
            if r.empty:
                continue
            curve = pd.DataFrame(r.iloc[0]["equity_curve"])
            curve["date"] = pd.to_datetime(curve["date"])
            y = (curve["equity"] / curve["equity"].iloc[0] - 1) * 100
            ls = "--" if p == "buy_hold" else "-"
            ax.plot(curve["date"], y, color=COLORS[p], lw=2 if p in LLM else 1.6, ls=ls, label=LABELS[p])
        ax.axhline(0, color=MUTED, lw=0.8)
        ax.set_title(s, loc="left", fontsize=11, color=TEXT, fontweight="bold")
        ax.set_ylabel("Return (%)")
        ax.tick_params(axis="x", labelrotation=0)
        ax.xaxis.set_major_locator(matplotlib.dates.MonthLocator())
        ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%b"))
    handles, labels = axes.flat[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, fontsize=9)
    fig.suptitle("LLM test window (Aug 31 - Nov 27, 2026): every system, same dates, cadence and 100% cap",
                 x=0.01, ha="left", fontsize=12, color=TEXT)
    fig.tight_layout(rect=(0, 0.08, 1, 0.96))
    fig.savefig(OUT / "fig_llm_equity.png", dpi=200)
    plt.close(fig)


def fig_baselines(df: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    pipes = [p for p in ORDER if p in set(df.pipeline)]
    x = np.arange(len(WINDOWS))
    width = 0.8 / len(pipes)
    for i, p in enumerate(pipes):
        means = [df[(df.window == w) & (df.pipeline == p)].total_return.mean() * 100 for w in WINDOWS]
        axes[0].bar(x + (i - (len(pipes) - 1) / 2) * width, means, width * 0.9, color=COLORS[p], label=LABELS[p])
    axes[0].set_xticks(x, WINDOWS)
    axes[0].axhline(0, color=MUTED, lw=0.8)
    axes[0].set_ylabel("Mean return over 4 stocks (%)")
    axes[0].set_title("a) Return by quarter", loc="left", fontsize=11)
    dd = [df[df.pipeline == p].max_drawdown.mean() * 100 for p in pipes]
    worst = [df[df.pipeline == p].max_drawdown.min() * 100 for p in pipes]
    y = np.arange(len(pipes))
    axes[1].barh(y, dd, color=[COLORS[p] for p in pipes], height=0.55)
    for yi, v, w in zip(y, dd, worst, strict=True):
        axes[1].text(-0.3, yi, f"{v:.1f}%  (worst {w:.0f}%)", va="center", ha="right", color="white", fontsize=9,
                     fontweight="bold")
    axes[1].set_yticks(y, [LABELS[p] for p in pipes])
    axes[1].set_xlabel("Mean max drawdown over 28 stock-quarters (%)")
    axes[1].set_title("b) Drawdown (closer to 0 is better)", loc="left", fontsize=11)
    axes[1].grid(axis="y", visible=False)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=len(pipes), fontsize=9)
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    fig.savefig(OUT / "fig_baselines.png", dpi=200)
    plt.close(fig)


def fig_cost(df: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.4))
    pipes = [p for p in LLM if p in set(df.pipeline)]
    tok = [df[df.pipeline == p].avg_tokens_per_decision.mean() / 1000 for p in pipes]
    sec = [df[df.pipeline == p].avg_wall_ms_per_decision.mean() / 1000 for p in pipes]
    for ax, vals, title, unit in ((axes[0], tok, "a) Tokens per decision", "k"), (axes[1], sec, "b) Wall time per decision", " s")):
        bars = ax.barh([LABELS[p] for p in pipes], vals, color=[COLORS[p] for p in pipes], height=0.55)
        for b, v in zip(bars, vals, strict=True):
            ax.text(b.get_width(), b.get_y() + b.get_height() / 2, f" {v:.1f}{unit}", va="center", color=TEXT, fontsize=9)
        ax.set_title(title, loc="left", fontsize=11)
        ax.invert_yaxis()
        ax.grid(axis="y", visible=False)
    fig.tight_layout()
    fig.savefig(OUT / "fig_cost.png", dpi=200)
    plt.close(fig)


def decisions() -> pd.DataFrame:
    """One row per LLM decision: Sentinel plan stance/conviction + trader action/size; TradingAgents rating."""

    import re

    out = []
    for sym in SYMBOLS:
        root = EXP / f"study_llm_{sym}"
        db = root / "experiment.db"
        if db.exists():
            conn = sqlite3.connect(db)
            for run_id, agent, js in conn.execute(
                "SELECT run_id, agent, structured_json FROM reports WHERE agent IN ('research_manager', 'trader', 'portfolio_manager')"
            ):
                pipe = run_id.split("__")[1]
                day = run_id.rsplit(":", 1)[1]
                d = json.loads(js or "{}")
                out.append({"symbol": sym, "pipeline": pipe, "date": day, "agent": agent,
                            "stance": d.get("stance"), "conviction": d.get("conviction"),
                            "action": d.get("action"), "quantity_pct": d.get("quantity_pct"),
                            "verdict": d.get("verdict")})
            conn.close()
        log = root / "tradingagents_market" / sym / "memory" / "trading_memory.md"
        if log.exists():
            for day, rating in re.findall(r"\[(\d{4}-\d\d-\d\d) \| \w+ \| ([A-Za-z]+) \|", log.read_text()):
                out.append({"symbol": sym, "pipeline": "tradingagents_price", "date": day, "agent": "rating",
                            "stance": rating})
    df = pd.DataFrame(out)
    if not df.empty:
        df.to_csv(OUT / "llm_decisions.csv", index=False)
    return df


def md_decisions(dec: pd.DataFrame) -> str:
    if dec.empty:
        return "(no decisions yet)"
    lines = ["| System | Plans / ratings | Mean conviction | Trader actions | Mean BUY size |", "|---|---|---|---|---|"]
    for p in LLM:
        d = dec[dec.pipeline == p]
        if d.empty:
            continue
        if p == "tradingagents_price":
            r = d[d.agent == "rating"].stance.value_counts()
            lines.append(f"| {LABELS[p]} | {', '.join(f'{v} {k}' for k, v in r.items())} | - | - | - |")
            continue
        rm = d[d.agent == "research_manager"]
        tr = d[d.agent == "trader"]
        st = rm.stance.value_counts()
        ac = tr.action.value_counts()
        buys = tr[tr.action == "BUY"].quantity_pct
        lines.append(f"| {LABELS[p]} | {', '.join(f'{v} {k}' for k, v in st.items())} | {rm.conviction.mean():.0f} | "
                     f"{', '.join(f'{v} {k}' for k, v in ac.items())} | {buys.mean() if len(buys) else 0:.0f}% |")
    return "\n".join(lines)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    base = baseline_table()
    llm = llm_table()
    fig_baselines(base)
    fig_llm_equity(llm)
    fig_cost(llm)
    md = ["## Baselines, 4 stocks x 7 quarters (weekly decisions, 100% cap)\n", md_baselines(base),
          "\n\n## LLM window, mean over 4 stocks (biweekly decisions, 100% cap)\n", md_llm_agg(llm),
          "\n\n## LLM window, per stock\n", md_llm(llm),
          "\n\n## LLM decisions (all 4 stocks)\n", md_decisions(decisions()), "\n"]
    (OUT / "tables.md").write_text("\n".join(md), encoding="utf-8")
    print((OUT / "tables.md").read_text())


if __name__ == "__main__":
    main()


def fig_decision_quality() -> None:
    """Every LLM-window decision: the view taken vs the stock's next-10-day return (needs decision_quality.py)."""

    path = OUT / "decision_views.csv"
    if not path.exists():
        return
    d = pd.read_csv(path)
    systems = ["sentinel_debate_on", "sentinel_debate_off_judge", "tradingagents_price", "rl_v2_cautious", "sma_trend"]
    views = [(1, "bullish /\nOverweight / long"), (0, "neutral /\nHold / half"), (-1, "bearish /\nflat")]
    fig, ax = plt.subplots(figsize=(11, 4.2))
    rng = np.random.default_rng(1)
    width = 0.8 / len(systems)
    for i, p in enumerate(systems):
        for k, (v, _) in enumerate(views):
            y = d[(d.system == p) & (d.view == v)].fwd * 100
            if y.empty:
                continue
            x = k + (i - (len(systems) - 1) / 2) * width
            ax.scatter(x + rng.uniform(-width / 4, width / 4, len(y)), y, s=16, color=COLORS[p], alpha=0.55, edgecolor="none")
            ax.plot([x - width * 0.4, x + width * 0.4], [y.mean()] * 2, color=COLORS[p], lw=2.5)
    for p in systems:
        ax.scatter([], [], color=COLORS[p], s=30, label=LABELS[p])
    ax.axhline(0, color=MUTED, lw=0.8)
    ax.set_xticks(range(len(views)), [lab for _, lab in views])
    ax.set_ylabel("Stock return over the next 10 trading days (%)")
    ax.set_title("What happened after each call (dots = decisions, bars = mean), LLM window, 4 stocks", loc="left", fontsize=11)
    ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8.5, ncol=1)
    ax.grid(axis="x", visible=False)
    fig.tight_layout()
    fig.savefig(OUT / "fig_decision_quality.png", dpi=200)
    plt.close(fig)


if __name__ == "__main__" and (OUT / "decision_views.csv").exists():
    fig_decision_quality()

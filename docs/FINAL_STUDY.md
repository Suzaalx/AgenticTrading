# Final study: four stocks, every system under the same rules

Addresses the Progress Report 3 / midterm feedback (one stock and one window; unequal cadence,
position caps and information; confounded debate-off arm; TradingAgents and RL unfinished; look-ahead).

## Protocol

| control | setting |
|---|---|
| stocks | AAPL, MSFT, NVDA, TSLA (yfinance via the data router) |
| fills | decision after the close of *t*, fill at the open of *t+1*, 5 bps slippage, $10,000 start |
| cadence | every pipeline decides on the same bars (`rule_cadence="same"`): weekly (baselines), every 10 bars (LLM window) |
| position cap | 100% of equity for every system (`max_position_pct_equity=100`) |
| information | prices and indicators only; TradingAgents runs its market analyst only (`tradingagents_price`) |
| debate ablation | `sentinel_debate_off_judge` (same LLM research manager, no transcript) |
| LLM window | 2026-08-31 .. 2026-11-27, after both models' training data (`docs/leakage_probe.txt`) |
| LLM models | AAPL/MSFT `gemini-3.5-flash-lite`, NVDA/TSLA `gemini-3.1-flash-lite` (free tier; the three LLM systems share a model per stock) |
| RL v2 | PPO, 3 seeds vote, trained 2012-2024 on 15 symbols; drawdown penalty 0.1 (`rl_v2`) and 0.25 (`rl_v2_cautious`) chosen on 2023-24 validation (`scripts/tune_rl_v2.py`) |

## Reproduce

```bash
uv run --extra rl python scripts/tune_rl_v2.py 0.0 0.1 0.25 0.5        # validation sweep
uv run --extra rl python scripts/train_rl_v2.py 150000 0.1 rl_v2_ensemble
uv run --extra rl python scripts/train_rl_v2.py 150000 0.25 rl_v2_cautious
uv run --extra rl python scripts/multistock_study.py baselines          # 4 stocks x 7 quarters
SENTINEL_LLM__PROVIDER=gemini uv run --extra rl --extra tradingagents \
  python scripts/multistock_study.py llm --symbol AAPL --model gemini-3.5-flash-lite   # per stock; --resume built in
uv run python scripts/multistock_study.py llm-baselines                # rule/RL rows in the LLM window
uv run --with matplotlib python scripts/study_figures.py               # docs/study/*
```

## Results

See [`docs/study/tables.md`](study/tables.md) (generated) and the figures in `docs/study/`.

Headline: over 28 stock-quarters the cautious RL agent had the best mean Sharpe (0.71 vs 0.60
buy-and-hold) and a smaller drawdown than buy-and-hold in 89% of cases. In the LLM window Sentinel
(with or without the debate) stayed ~99% in cash and ended within 0.5% of zero on every stock;
TradingAgents (price-only) rated NVDA Overweight 5/7 times while it fell 30.6% and lost 18.1% there
(mean -4.5%, lowest of seven systems). Tokens per decision: Sentinel 15.1k without the debate, 21.8k
with it, TradingAgents 83.0k. 0 failed LLM decisions.

## Decision quality and significance (`scripts/decision_quality.py`, no LLM calls)

Run: `uv run --extra rl --with scipy python scripts/decision_quality.py` -> `docs/study/decision_quality.md`.

- **Hit rates.** Every system's view on the 28 LLM-window decision dates, scored on the next 10 trading
  days: LLM systems 42-55% right; every Wilson 95% interval includes 50%. Rule/RL views over the 28
  stock-quarters (160-360 weekly calls): 52-55%, best p = 0.09. No system beat a coin flip.
- **Full-size replay.** The LLM calls sized at 100% (bullish -> long, bearish -> flat, neutral -> keep):
  Sentinel's best +4.0% (AAPL, debate off); TradingAgents -34.4% on NVDA. Under-sizing was not hiding
  good calls.
- **View separation.** Next-10-day return after Sentinel bearish vs neutral plans: -3.5% vs +1.5%
  (permutation p = 0.11, driven by two NVDA calls); TradingAgents Overweight vs Hold: -2.8% vs +1.8% (p = 0.09).
- **Paired tests vs buy-and-hold (28 stock-quarters, quarter-cluster bootstrap).** Drawdown reduction is
  significant (cautious RL shallower in 24/28, +4.3 pts, CI +3.1 to +5.6; SMA trend +6.9 pts); Sharpe and
  return differences are not (cautious RL Sharpe +0.11, CI -0.25 to +0.41).

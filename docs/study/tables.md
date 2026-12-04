## Baselines, 4 stocks x 7 quarters (weekly decisions, 100% cap)

| System | Cases | Mean return | Median return | Mean Sharpe | Mean max DD | Worst DD | Avg exposure | Beats B&H Sharpe | Smaller DD than B&H |
|---|---|---|---|---|---|---|---|---|---|
| RL v2 (PPO ensemble) | 28 | +5.7% | +3.6% | 0.68 | -15.8% | -37.5% | 95% | 36% | 29% |
| RL v2 cautious | 28 | +4.4% | +1.9% | 0.71 | -12.1% | -43.0% | 69% | 54% | 89% |
| SMA 20/50 trend | 28 | +2.4% | +0.4% | 0.46 | -9.5% | -21.5% | 52% | 39% | 68% |
| Buy & hold | 28 | +5.1% | +3.6% | 0.60 | -16.5% | -48.1% | 98% | - | - |


## LLM window, mean over 4 stocks (biweekly decisions, 100% cap)

| System | Mean return | Mean Sharpe | Mean max DD | Avg exposure | Tokens / decision | Seconds / decision |
|---|---|---|---|---|---|---|
| Sentinel (debate on) | -0.1% | -0.06 | -0.4% | 1% | 21,794 | 77 |
| Sentinel (debate off, same judge) | +0.0% | 0.20 | -0.5% | 2% | 15,113 | 43 |
| TradingAgents (price-only) | -4.5% | -0.35 | -10.9% | 31% | 83,035 | 78 |
| RL v2 (PPO ensemble) | -0.2% | 0.32 | -17.8% | 96% | 0 | <1 |
| RL v2 cautious | -3.2% | -0.02 | -15.8% | 67% | 0 | <1 |
| SMA 20/50 trend | -0.9% | 0.04 | -15.7% | 85% | 0 | <1 |
| Buy & hold | -1.9% | 0.48 | -20.2% | 98% | 0 | <1 |


## LLM window, per stock

| Stock | System | Return | Sharpe | Max DD | Avg exposure | Position changes | Tokens / decision | Seconds / decision | Failed |
|---|---|---|---|---|---|---|---|---|---|
| AAPL | Sentinel (debate on) | +0.0% | 0.00 | +0.0% | 0% | 0 | 24,025 | 69 | 0/7 |
| AAPL | Sentinel (debate off, same judge) | +0.4% | 1.03 | -0.5% | 5% | 2 | 16,322 | 43 | 0/7 |
| AAPL | TradingAgents (price-only) | +2.0% | 0.98 | -2.5% | 25% | 1 | 108,056 | 69 | 0/7 |
| AAPL | RL v2 (PPO ensemble) | +13.1% | 2.33 | -4.9% | 98% | 1 | 0 | <1 | 0/7 |
| AAPL | RL v2 cautious | +6.9% | 1.85 | -3.8% | 73% | 7 | 0 | <1 | 0/7 |
| AAPL | SMA 20/50 trend | +7.8% | 1.65 | -4.9% | 83% | 1 | 0 | <1 | 0/7 |
| AAPL | Buy & hold | +13.1% | 2.33 | -4.9% | 98% | 1 | 0 | <1 | 0/7 |
| MSFT | Sentinel (debate on) | +0.0% | 0.00 | +0.0% | 0% | 0 | 20,754 | 70 | 0/7 |
| MSFT | Sentinel (debate off, same judge) | +0.0% | 0.00 | +0.0% | 0% | 0 | 12,647 | 42 | 0/7 |
| MSFT | TradingAgents (price-only) | -0.5% | -0.07 | -6.8% | 50% | 2 | 127,404 | 98 | 0/7 |
| MSFT | RL v2 (PPO ensemble) | -1.0% | -0.01 | -12.8% | 98% | 1 | 0 | <1 | 0/7 |
| MSFT | RL v2 cautious | -1.6% | -0.34 | -6.7% | 57% | 3 | 0 | <1 | 0/7 |
| MSFT | SMA 20/50 trend | -2.6% | -0.23 | -12.8% | 95% | 2 | 0 | <1 | 0/7 |
| MSFT | Buy & hold | -1.0% | -0.01 | -12.8% | 98% | 1 | 0 | <1 | 0/7 |
| NVDA | Sentinel (debate on) | +0.0% | 0.00 | +0.0% | 0% | 0 | 22,654 | 75 | 0/7 |
| NVDA | Sentinel (debate off, same judge) | +0.0% | 0.00 | +0.0% | 0% | 0 | 16,966 | 37 | 0/7 |
| NVDA | TradingAgents (price-only) | -18.1% | -2.15 | -26.1% | 32% | 5 | 51,795 | 78 | 0/7 |
| NVDA | RL v2 (PPO ensemble) | -23.7% | -2.09 | -37.7% | 90% | 3 | 0 | <1 | 0/7 |
| NVDA | RL v2 cautious | -24.9% | -2.44 | -36.9% | 66% | 6 | 0 | <1 | 0/7 |
| NVDA | SMA 20/50 trend | -20.4% | -2.43 | -29.4% | 79% | 2 | 0 | <1 | 0/7 |
| NVDA | Buy & hold | -30.6% | -1.46 | -47.5% | 98% | 1 | 0 | <1 | 0/7 |
| TSLA | Sentinel (debate on) | -0.3% | -0.25 | -1.6% | 3% | 1 | 19,745 | 92 | 0/7 |
| TSLA | Sentinel (debate off, same judge) | -0.3% | -0.25 | -1.6% | 3% | 1 | 14,519 | 52 | 0/7 |
| TSLA | TradingAgents (price-only) | -1.3% | -0.16 | -8.1% | 17% | 1 | 44,884 | 67 | 0/7 |
| TSLA | RL v2 (PPO ensemble) | +10.8% | 1.05 | -15.7% | 98% | 1 | 0 | <1 | 0/7 |
| TSLA | RL v2 cautious | +6.9% | 0.85 | -15.7% | 73% | 4 | 0 | <1 | 0/7 |
| TSLA | SMA 20/50 trend | +11.7% | 1.16 | -15.7% | 83% | 1 | 0 | <1 | 0/7 |
| TSLA | Buy & hold | +10.8% | 1.05 | -15.7% | 98% | 1 | 0 | <1 | 0/7 |


## LLM decisions (all 4 stocks)

| System | Plans / ratings | Mean conviction | Trader actions | Mean BUY size |
|---|---|---|---|---|
| Sentinel (debate on) | 19 neutral, 8 bearish, 1 bullish | 29 | 24 HOLD, 3 SELL, 1 BUY | 25% |
| Sentinel (debate off, same judge) | 17 neutral, 7 bearish, 4 bullish | 31 | 19 HOLD, 5 SELL, 4 BUY | 25% |
| TradingAgents (price-only) | 16 Hold, 12 Overweight | - | - | - |


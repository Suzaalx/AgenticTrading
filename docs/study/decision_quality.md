## Hit rates in the LLM window (28 decision dates per system, next 10 trading days)

| System | Bullish / neutral / bearish | Hit rate on directional calls (95% CI) | p vs 50% | Next-10-day return after bullish | ... neutral | ... bearish |
|---|---|---|---|---|---|---|
| Sentinel, debate on | 1 / 19 / 8 | 44% of 9 (19-73%) | 1.00 | -5.7% | +1.5% | -3.5% |
| Sentinel, debate off (same judge) | 4 / 17 / 7 | 55% of 11 (28-79%) | 1.00 | -1.0% | +1.2% | -3.1% |
| TradingAgents (price-only) | 12 / 16 / 0 | 42% of 12 (19-68%) | 0.77 | -2.8% | +1.8% | n/a |
| RL v2 | 27 / 1 / 0 | 56% of 27 (37-72%) | 0.70 | +0.4% | -16.6% | n/a |
| RL v2, cautious | 10 / 18 / 0 | 40% of 10 (17-69%) | 0.75 | -1.4% | +0.5% | n/a |
| SMA 20/50 trend | 23 / 0 / 5 | 50% of 28 (33-67%) | 1.00 | +0.0% | n/a | -1.2% |
| Buy & hold (always long) | 28 / 0 / 0 | 54% of 28 (36-70%) | 0.85 | -0.2% | n/a | n/a |

## Hit rates of the rule/RL views over the 28 stock-quarters (weekly dates, next 5 trading days)

| System | Directional calls | Hit rate (95% CI) | p vs 50% | Mean 5-day return after a bullish view | ... after any other view |
|---|---|---|---|---|---|
| SMA 20/50 trend | 360 | 52% (47-57%) | 0.49 | +0.4% | +0.4% |
| RL v2 | 338 | 55% (49-60%) | 0.09 | +0.5% | -1.4% |
| RL v2, cautious | 162 | 54% (47-62%) | 0.31 | +0.5% | +0.3% |
| Buy & hold (always long) | 360 | 53% (48-58%) | 0.23 | +0.4% | n/a |

## Full-size replay of the LLM calls (bullish -> 100% long, bearish -> flat, neutral -> keep)

| System | Stock | Actual return | Full-size return | Full-size max DD | Full-size exposure |
|---|---|---|---|---|---|
| Sentinel, debate on | AAPL | +0.0% | +0.0% | +0.0% | 0% |
| Sentinel, debate off (same judge) | AAPL | +0.4% | +4.0% | -4.9% | 51% |
| TradingAgents (price-only) | AAPL | +2.0% | +4.0% | -4.9% | 51% |
| Sentinel, debate on | MSFT | +0.0% | +0.0% | +0.0% | 0% |
| Sentinel, debate off (same judge) | MSFT | +0.0% | +0.0% | +0.0% | 0% |
| TradingAgents (price-only) | MSFT | -0.5% | -1.0% | -12.8% | 98% |
| Sentinel, debate on | NVDA | +0.0% | +0.0% | +0.0% | 0% |
| Sentinel, debate off (same judge) | NVDA | +0.0% | +0.0% | +0.0% | 0% |
| TradingAgents (price-only) | NVDA | -18.1% | -34.4% | -47.5% | 67% |
| Sentinel, debate on | TSLA | -0.3% | -2.5% | -16.2% | 35% |
| Sentinel, debate off (same judge) | TSLA | -0.3% | -2.5% | -16.2% | 35% |
| TradingAgents (price-only) | TSLA | -1.3% | -2.5% | -16.2% | 35% |

## Paired tests against buy-and-hold over the 28 stock-quarters

| System | Metric | Mean difference vs B&H | 95% CI (quarter bootstrap) | Better / worse / tied | Wilcoxon p | Sign-test p |
|---|---|---|---|---|---|---|
| RL v2 | Sharpe | +0.07 | -0.03 to +0.19 | 10 / 4 / 14 | 0.268 | 0.180 |
| RL v2 | Return | +0.6% | -0.3% to +1.9% | 10 / 4 / 14 | 0.296 | 0.180 |
| RL v2 | Max drawdown | +0.6% | -0.0% to +1.5% | 6 / 1 / 21 | 0.109 | 0.125 |
| RL v2, cautious | Sharpe | +0.11 | -0.25 to +0.41 | 15 / 13 / 0 | 0.438 | 0.851 |
| RL v2, cautious | Return | -0.8% | -4.9% to +2.5% | 15 / 13 / 0 | 0.991 | 0.851 |
| RL v2, cautious | Max drawdown | +4.3% | +3.1% to +5.6% | 24 / 1 / 3 | 0.000 | 0.000 |
| SMA 20/50 trend | Sharpe | -0.15 | -0.83 to +0.49 | 11 / 16 / 1 | 0.594 | 0.442 |
| SMA 20/50 trend | Return | -2.7% | -9.8% to +5.3% | 10 / 17 / 1 | 0.348 | 0.248 |
| SMA 20/50 trend | Max drawdown | +6.9% | +2.6% to +11.9% | 18 / 1 / 9 | 0.000 | 0.000 |

## Do the LLM views separate good from bad periods? (permutation test on the mean 10-day return)

| System | Group A | Group B | Mean after A | Mean after B | Permutation p |
|---|---|---|---|---|---|
| Sentinel, debate on | bearish (n=8) | neutral (n=19) | -3.5% | +1.5% | 0.11 |
| Sentinel, debate off (same judge) | bearish (n=7) | neutral (n=17) | -3.1% | +1.2% | 0.23 |
| TradingAgents (price-only) | Overweight (n=12) | Hold (n=16) | -2.8% | +1.8% | 0.09 |

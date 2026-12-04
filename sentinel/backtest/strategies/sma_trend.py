"""State-based SMA trend baseline: long while the short SMA is above the long SMA.

Unlike :class:`SMACrossStrategy`, which reacts to the bar on which the averages cross,
this rule only looks at which average is on top. That makes it valid at any decision
cadence (a weekly check cannot miss a crossing that happened mid-week), so it can be run
on exactly the same decision dates as the LLM pipelines. Bars before the evaluation
window (``prehistory``) warm up the averages so a 20/50 rule is live from the first bar.
"""

from __future__ import annotations

from typing import cast

import pandas as pd

from sentinel.backtest.strategies.base import BarContext
from sentinel.core.models import Signal


class SMATrendStrategy:
    def __init__(
        self,
        short_window: int = 20,
        long_window: int = 50,
        size: float = 1.0,
        prehistory: pd.DataFrame | None = None,
    ) -> None:
        if short_window <= 0 or long_window <= 0 or short_window >= long_window:
            msg = "expected 0 < short_window < long_window"
            raise ValueError(msg)
        self.short_window = short_window
        self.long_window = long_window
        self.size = size
        self.prehistory = prehistory

    def on_bar(self, context: BarContext) -> Signal:
        close = _closes(context.history, self.prehistory)
        if len(close) < self.long_window:
            return Signal(action="HOLD", size=None)
        short = float(close.iloc[-self.short_window :].mean())
        long = float(close.iloc[-self.long_window :].mean())
        if short > long and context.position_qty <= 0:
            return Signal(action="BUY", size=self.size)
        if short < long and context.position_qty > 0:
            return Signal(action="SELL", size=1.0)
        return Signal(action="HOLD", size=None)


def _closes(history: pd.DataFrame, prehistory: pd.DataFrame | None) -> pd.Series:
    window = cast(pd.Series, pd.to_numeric(history["close"], errors="coerce"))
    if prehistory is None or prehistory.empty or "close" not in prehistory:
        return window.dropna()
    first = window.index[0] if len(window) else None
    before = cast(pd.Series, pd.to_numeric(prehistory["close"], errors="coerce"))
    if first is not None:
        before = before.loc[before.index < first]
    return cast(pd.Series, pd.concat([before, window]).dropna())

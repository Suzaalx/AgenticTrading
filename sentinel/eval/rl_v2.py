"""Improved RL baseline (v2): weekly decisions, graded positions, risk-aware reward, seed ensemble.

The v1 agent (``rl_env.py``) decided every bar between all-in and all-out with a raw
log-return reward; every trained seed collapsed to buy-and-hold. v2 changes four things:

- **Same cadence as the LLM systems.** One decision every ``step_bars`` bars (5 = weekly),
  filled at the next bar's open with slippage, exactly like the evaluation engine.
- **Graded positions.** Actions are target exposures {0, 50%, 100%} of equity, so the
  agent can de-risk without leaving the market.
- **Risk-aware reward.** Weekly log return of equity minus ``dd_penalty`` times the
  *increase* in drawdown from the running equity peak. Holding through a crash costs more
  than its raw return, which is what pushes the policy away from "always long".
- **Richer, scale-free features** (1/4/12-week momentum, trend ratios, volatility regime,
  distance from the 60-day high, RSI) and **many stocks** in training, then a majority
  vote of several seeds at evaluation time.

Everything is computed from closes up to the decision bar (no lookahead), and
``train_ensemble`` refuses a training window that reaches the evaluation start.
Requires the optional ``rl`` extra for gymnasium / stable-baselines3.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

import numpy as np
import pandas as pd

from sentinel.backtest.strategies.base import BarContext
from sentinel.core.models import Signal

try:
    import gymnasium as gym
    from gymnasium import spaces
except ImportError:  # pragma: no cover - only without the rl extra
    gym = None  # type: ignore[assignment]
    spaces = None  # type: ignore[assignment]

FEATURES: tuple[str, ...] = (
    "mom_1w",
    "mom_4w",
    "mom_12w",
    "trend_20_50",
    "px_sma50",
    "vol_20",
    "vol_ratio",
    "dist_high_60",
    "rsi_14",
)
TARGETS: tuple[float, ...] = (0.0, 0.5, 1.0)
WARMUP = 60


def feature_frame(close: pd.Series) -> pd.DataFrame:
    """One row per bar; row t uses closes up to and including t only."""

    c = cast(pd.Series, pd.to_numeric(close, errors="coerce")).astype(float)
    r = c.pct_change()
    f = pd.DataFrame(index=c.index)
    f["mom_1w"] = (c / c.shift(5) - 1.0) * 10
    f["mom_4w"] = (c / c.shift(20) - 1.0) * 5
    f["mom_12w"] = (c / c.shift(60) - 1.0) * 2
    sma20, sma50 = c.rolling(20).mean(), c.rolling(50).mean()
    f["trend_20_50"] = (sma20 / sma50 - 1.0) * 10
    f["px_sma50"] = (c / sma50 - 1.0) * 5
    vol20 = r.rolling(20).std(ddof=1)
    f["vol_20"] = vol20 * math.sqrt(252)
    f["vol_ratio"] = vol20 / r.rolling(60).std(ddof=1) - 1.0
    f["dist_high_60"] = (c / c.rolling(60).max() - 1.0) * 5
    delta = c.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rsi = 100 - 100 / (1 + gain / loss.replace(0, np.nan))
    f["rsi_14"] = (rsi.fillna(50.0) - 50.0) / 50.0
    return cast(pd.DataFrame, f.replace([np.inf, -np.inf], np.nan).fillna(0.0).clip(-5, 5)[list(FEATURES)])


class WeeklyTradingEnv(gym.Env if gym is not None else object):  # type: ignore[misc]
    metadata: dict[str, Any] = {"render_modes": []}  # noqa: RUF012

    def __init__(
        self,
        frames: list[pd.DataFrame],
        *,
        step_bars: int = 5,
        episode_steps: int = 26,
        slippage_bps: float = 5.0,
        dd_penalty: float = 1.0,
        seed: int | None = None,
    ) -> None:
        if gym is None:
            msg = "gymnasium is not installed; run `uv sync --extra rl`"
            raise ImportError(msg)
        super().__init__()
        self.series: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
        for frame in frames:
            frame = frame.copy()
            frame.columns = [str(c).lower() for c in frame.columns]
            if len(frame) < WARMUP + step_bars * episode_steps + 2:
                continue
            self.series.append(
                (
                    frame["open"].to_numpy(float),
                    frame["close"].to_numpy(float),
                    feature_frame(cast(pd.Series, frame["close"])).to_numpy(np.float32),
                )
            )
        if not self.series:
            msg = "no training series long enough"
            raise ValueError(msg)
        self.step_bars, self.episode_steps = step_bars, episode_steps
        self.slip, self.dd_penalty = slippage_bps / 10_000.0, dd_penalty
        self.observation_space = spaces.Box(low=-5.0, high=5.0, shape=(len(FEATURES) + 1,), dtype=np.float32)
        self.action_space = spaces.Discrete(len(TARGETS))
        self._rng = np.random.default_rng(seed)
        self._reset_state(0, WARMUP)

    def _reset_state(self, which: int, start: int) -> None:
        self.open, self.close, self.features = self.series[which]
        self.t, self.steps = start, 0
        self.equity, self.peak, self.weight = 1.0, 1.0, 0.0

    def reset(self, *, seed: int | None = None, options: dict[str, Any] | None = None):
        if seed is not None:
            self._rng = np.random.default_rng(seed)
        which = int(self._rng.integers(len(self.series)))
        last = len(self.series[which][1]) - self.step_bars * self.episode_steps - 2
        self._reset_state(which, int(self._rng.integers(WARMUP, last + 1)))
        return self._obs(), {}

    def step(self, action: int):
        t, target = self.t, TARGETS[int(action)]
        before = self.equity
        dd_before = 1 - before / self.peak
        # Rebalance at the next open (slippage on the traded fraction), then hold to the
        # close of the bar `step_bars` later.
        o = self.open[t + 1]
        drift_weight = self.weight * (o / self.close[t]) / (1 + self.weight * (o / self.close[t] - 1))
        self.equity *= 1 + self.weight * (o / self.close[t] - 1)
        self.equity *= 1 - abs(target - drift_weight) * self.slip
        end = min(t + self.step_bars, len(self.close) - 1)
        self.equity *= 1 + target * (self.close[end] / o - 1)
        self.weight = target * (self.close[end] / o) / (1 + target * (self.close[end] / o - 1)) if target else 0.0
        self.peak = max(self.peak, self.equity)
        dd_after = 1 - self.equity / self.peak
        reward = math.log(max(self.equity, 1e-9) / max(before, 1e-9)) - self.dd_penalty * max(0.0, dd_after - dd_before)
        self.t, self.steps = end, self.steps + 1
        done = self.steps >= self.episode_steps or self.t >= len(self.close) - 2
        return self._obs(), float(reward), done, False, {"equity": self.equity}

    def _obs(self) -> np.ndarray:
        return np.append(self.features[self.t], np.float32(self.weight)).astype(np.float32)


@dataclass(frozen=True)
class RLv2Config:
    symbols: tuple[str, ...]
    train_start: date
    train_end: date
    eval_start: date
    seeds: tuple[int, ...] = (0, 1, 2)
    timesteps: int = 150_000
    dd_penalty: float = 1.0
    step_bars: int = 5
    slippage_bps: float = 5.0
    ppo_kwargs: dict[str, Any] = field(default_factory=dict)


def train_ensemble(frames: list[pd.DataFrame], cfg: RLv2Config, out_dir: Path) -> Path:
    from stable_baselines3 import PPO
    from stable_baselines3.common.monitor import Monitor

    if cfg.train_end >= cfg.eval_start:
        msg = f"training ends {cfg.train_end}, not before evaluation start {cfg.eval_start}"
        raise ValueError(msg)
    lo, hi = pd.Timestamp(cfg.train_start), pd.Timestamp(cfg.train_end)
    windows = [f.loc[(f.index >= lo) & (f.index <= hi)] for f in frames]
    out_dir.mkdir(parents=True, exist_ok=True)
    for seed in cfg.seeds:
        seed_dir = out_dir / f"seed{seed}"
        seed_dir.mkdir(exist_ok=True)
        env = Monitor(
            WeeklyTradingEnv(windows, step_bars=cfg.step_bars, slippage_bps=cfg.slippage_bps,
                             dd_penalty=cfg.dd_penalty, seed=seed),
            filename=str(seed_dir),
        )
        model = PPO("MlpPolicy", env, seed=seed, verbose=0, n_steps=1024, batch_size=256,
                    ent_coef=0.01, gamma=0.95, **cfg.ppo_kwargs)
        model.learn(total_timesteps=cfg.timesteps)
        model.save(str(seed_dir / "model.zip"))
    meta = {**{k: (v.isoformat() if isinstance(v, date) else v) for k, v in asdict(cfg).items()},
            "features": list(FEATURES), "targets": list(TARGETS),
            "training_bars": int(sum(len(w) for w in windows)),
            "trained_at": datetime.now(UTC).isoformat(timespec="seconds")}
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return out_dir


class EnsemblePolicy:
    """Majority vote of the seed policies (ties -> the more cautious target)."""

    def __init__(self, path: Path) -> None:
        from stable_baselines3 import PPO

        self.path = Path(path)
        self.models = [PPO.load(str(p)) for p in sorted(self.path.glob("seed*/model.zip"))]
        if not self.models:
            msg = f"no seed*/model.zip under {self.path}"
            raise FileNotFoundError(msg)

    def target(self, obs: np.ndarray) -> float:
        votes = Counter(int(m.predict(obs, deterministic=True)[0]) for m in self.models)
        best = max(votes.values())
        return TARGETS[min(a for a, n in votes.items() if n == best)]


@dataclass
class RLv2Strategy:
    """Drives the evaluation engine with the ensemble: target exposure -> BUY/SELL deltas."""

    policy: EnsemblePolicy
    prehistory: pd.DataFrame | None = None
    targets: list[float] = field(default_factory=list)

    def on_bar(self, context: BarContext) -> Signal:
        close = _closes(context.history, self.prehistory)
        if len(close) < WARMUP:
            return Signal(action="HOLD", size=None)
        weight = context.position_value / context.equity if context.equity > 0 else 0.0
        obs = np.append(feature_frame(close).to_numpy(np.float32)[-1], np.float32(weight)).astype(np.float32)
        target = self.policy.target(obs)
        self.targets.append(target)
        if target > weight + 0.05:
            return Signal(action="BUY", size=target)
        if target < weight - 0.05 and context.position_qty > 0:
            return Signal(action="SELL", size=1.0 if target == 0 else 1.0 - target / max(weight, 1e-9))
        return Signal(action="HOLD", size=None)


def _closes(history: pd.DataFrame, prehistory: pd.DataFrame | None) -> pd.Series:
    window = cast(pd.Series, pd.to_numeric(history["close"], errors="coerce"))
    if prehistory is None or prehistory.empty:
        return window.dropna()
    before = cast(pd.Series, pd.to_numeric(prehistory["close"], errors="coerce"))
    before = before.loc[before.index < window.index[0]]
    return cast(pd.Series, pd.concat([before, window]).dropna())

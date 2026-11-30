"""Pick rl_v2's drawdown penalty on a validation split (train 2012-2022, validate 2023-2024).

Run: uv run --extra rl python scripts/tune_rl_v2.py 0.0 0.1 0.25 0.5
Writes ~/.sentinel/models/rl_v2_tuning.json; the chosen value is then used by train_rl_v2.py.
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from sentinel.config.settings import load_settings
from sentinel.data.router import DataRouter
from sentinel.eval.rl_v2 import (
    WARMUP,
    EnsemblePolicy,
    RLv2Config,
    feature_frame,
    train_ensemble,
)
from sentinel.store.db import sentinel_home

sys.path.insert(0, str(Path(__file__).parent))
from train_rl_v2 import UNIVERSE


def simulate(policy: EnsemblePolicy, frame: pd.DataFrame, start: pd.Timestamp) -> tuple[list[float], list[float]]:
    """Weekly decisions from `start` (same fill rules as the env). Returns weekly returns and targets."""

    close, opn = frame["close"].to_numpy(float), frame["open"].to_numpy(float)
    feats = feature_frame(frame["close"]).to_numpy(np.float32)
    t = int(np.searchsorted(frame.index, start))
    t = max(t, WARMUP)
    weight, rets, targets = 0.0, [], []
    while t + 6 < len(close):
        target = policy.target(np.append(feats[t], np.float32(weight)).astype(np.float32))
        o = opn[t + 1]
        g0 = 1 + weight * (o / close[t] - 1)
        end = t + 5
        g1 = 1 + target * (close[end] / o - 1)
        rets.append(g0 * g1 * (1 - abs(target - weight) * 5e-4) - 1)
        weight = target * (close[end] / o) / g1 if target else 0.0
        targets.append(target)
        t = end
    return rets, targets


def main() -> None:
    penalties = [float(x) for x in sys.argv[1:]] or [0.0, 0.1, 0.25, 0.5]
    router = DataRouter(settings=load_settings(Path.cwd()))
    frames = {}
    for sym in UNIVERSE:
        f = router.get_ohlcv(sym, date(2012, 1, 1), date(2024, 12, 31))
        f.columns = [str(c).lower() for c in f.columns]
        frames[sym] = f
    results = {}
    for lam in penalties:
        out = sentinel_home() / "models" / f"rl_v2_tune_dd{lam}"
        cfg = RLv2Config(symbols=UNIVERSE, train_start=date(2012, 1, 1), train_end=date(2022, 12, 31),
                         eval_start=date(2023, 1, 3), timesteps=150_000, dd_penalty=lam)
        train_ensemble(list(frames.values()), cfg, out)
        policy = EnsemblePolicy(out)
        sharpes, bh_sharpes, exposure = [], [], []
        for f in frames.values():
            rets, targets = simulate(policy, f, pd.Timestamp("2023-01-03"))
            r = np.array(rets)
            sharpes.append(r.mean() / r.std() * math.sqrt(52) if r.std() > 0 else 0.0)
            exposure.append(float(np.mean(targets)))
            c = f.loc[f.index >= "2023-01-03", "close"].to_numpy(float)
            w = c[::5][1:] / c[::5][:-1] - 1
            bh_sharpes.append(w.mean() / w.std() * math.sqrt(52))
        results[lam] = {"val_sharpe": float(np.mean(sharpes)), "bh_sharpe": float(np.mean(bh_sharpes)),
                        "mean_exposure": float(np.mean(exposure))}
        print(lam, results[lam], flush=True)
    (sentinel_home() / "models" / "rl_v2_tuning.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()

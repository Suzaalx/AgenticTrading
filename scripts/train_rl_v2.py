"""Train the improved RL baseline (rl_v2) ensemble. Run: uv run --extra rl python scripts/train_rl_v2.py"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

from sentinel.config.settings import load_settings
from sentinel.data.router import DataRouter
from sentinel.eval.rl_v2 import RLv2Config, train_ensemble
from sentinel.store.db import sentinel_home

UNIVERSE = ("AAPL", "MSFT", "NVDA", "TSLA", "AMZN", "GOOGL", "META", "JPM", "XOM", "JNJ", "WMT", "KO", "INTC", "SPY", "QQQ")


def main() -> None:
    timesteps = int(sys.argv[1]) if len(sys.argv) > 1 else 150_000
    dd_penalty = float(sys.argv[2]) if len(sys.argv) > 2 else 0.1  # chosen on 2023-24 validation (tune_rl_v2.py)
    name = sys.argv[3] if len(sys.argv) > 3 else "rl_v2_ensemble"
    cfg = RLv2Config(symbols=UNIVERSE, train_start=date(2012, 1, 1), train_end=date(2024, 12, 31),
                     eval_start=date(2025, 1, 2), timesteps=timesteps, dd_penalty=dd_penalty)
    router = DataRouter(settings=load_settings(Path.cwd()))
    frames = []
    for sym in UNIVERSE:
        frame = router.get_ohlcv(sym, cfg.train_start, cfg.train_end)
        frame.columns = [str(c).lower() for c in frame.columns]
        frames.append(frame)
        print(sym, len(frame), flush=True)
    out = sentinel_home() / "models" / name
    train_ensemble(frames, cfg, out)
    print("saved", out)


if __name__ == "__main__":
    main()

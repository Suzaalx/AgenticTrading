"""Registry of pipelines that can be compared through the shared evaluation harness.

Every pipeline is described by a :class:`PipelineSpec` and, when built for an experiment,
yields a :class:`BuiltPipeline` — either a rule ``Strategy`` (evaluated every bar) or an
async agent callable (evaluated on the experiment cadence). Both are executed by the same
backtest engine on the same bars with the same fill model, so their metric rows are
directly comparable.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from sentinel.backtest.strategies.base import BarContext, Strategy
from sentinel.core.models import Signal

if TYPE_CHECKING:
    from sentinel.eval.experiment import ExperimentContext

PipelineKind = Literal["rule", "agent"]


@dataclass
class InstrumentedStrategy:
    """Wrap a rule ``Strategy`` to count decisions/signals and time each ``on_bar``."""

    inner: Strategy
    # None: consult the rule every bar. Otherwise only on the agent pipelines' decision bars
    # (same index rule as the engine), so every system acts on the same dates.
    cadence: str | int | None = None
    decisions: int = 0
    signals: int = 0
    wall_ms_total: int = 0

    def on_bar(self, context: BarContext) -> Any:
        if self.cadence is not None:
            from sentinel.backtest.engine import _is_cadence_step

            if not _is_cadence_step(len(context.history) - 1, self.cadence):
                return Signal(action="HOLD", size=None)
        started = time.perf_counter()
        decision = self.inner.on_bar(context)
        self.wall_ms_total += int((time.perf_counter() - started) * 1000)
        self.decisions += 1
        if getattr(decision, "action", "HOLD") != "HOLD":
            self.signals += 1
        return decision

    def summary(self) -> dict[str, Any]:
        return {
            "decisions": self.decisions,
            "signals": self.signals,
            "failed_decisions": 0,
            "avg_wall_ms": (self.wall_ms_total / self.decisions) if self.decisions else 0.0,
        }


@dataclass
class BuiltPipeline:
    """A pipeline instantiated for one (experiment, symbol) run."""

    kind: PipelineKind
    strategy: InstrumentedStrategy | None = None
    agent: Callable[..., Any] | None = None
    summarize: Callable[[], dict[str, Any]] = field(default=lambda: {})
    # Extra per-run notes (e.g. failed decisions) surfaced in the results table.
    notes: Callable[[], list[str]] = field(default=list)


@dataclass(frozen=True)
class PipelineSpec:
    name: str
    kind: PipelineKind
    description: str
    # Config that distinguishes this pipeline row in the results table.
    config: dict[str, Any]
    build: Callable[[ExperimentContext, str], BuiltPipeline]


def _build_sentinel(
    *, debate_enabled: bool, debate_off_planner: str = "rollup"
) -> Callable[[ExperimentContext, str], BuiltPipeline]:
    def build(ctx: ExperimentContext, symbol: str) -> BuiltPipeline:
        from sentinel.eval.sentinel_adapter import SentinelPipelineAdapter, summarize_traces
        from sentinel.orchestrator.runner import OrchestratorRunner

        settings = ctx.settings.model_copy(
            update={
                "pipeline": ctx.settings.pipeline.model_copy(
                    update={"debate_enabled": debate_enabled, "debate_off_planner": debate_off_planner}
                )
            }
        )
        llm_config = {
            "provider": settings.llm.provider,
            "quick_model": settings.llm.quick_model,
            "deep_model": settings.llm.deep_model,
            "role_models": dict(settings.llm.role_models),
            "analyst_history_bars": settings.pipeline.analyst_history_bars,
            "max_debate_rounds": settings.pipeline.max_debate_rounds,
            "debate_off_planner": None if debate_enabled else debate_off_planner,
            "max_position_pct_equity": ctx.mandate.max_position_pct_equity,
        }
        runner = OrchestratorRunner(
            bus=ctx.bus,
            conn=ctx.conn,
            settings=settings,
            mandate=ctx.mandate,
            llm=ctx.llm,
            router=ctx.router,
        )
        adapter = SentinelPipelineAdapter(
            runner=runner,
            mandate=ctx.mandate,
            equity_hint=ctx.starting_cash,
            cached=dict(ctx.resume_cache.get(symbol, {})),
        )
        def summarize() -> dict[str, Any]:
            return {**summarize_traces(adapter.traces), "llm": llm_config, "reused_decisions": adapter.reused}

        return BuiltPipeline(
            kind="agent",
            agent=adapter,
            summarize=summarize,
            notes=lambda: [
                f"{t.as_of}: {t.status} {t.error}" for t in adapter.traces if t.status == "failed" or t.error
            ],
        )

    return build


def rule_cadence(ctx: ExperimentContext) -> str | int | None:
    """Decision cadence for rule/RL pipelines: every bar, or the agents' cadence when ``rule_cadence='same'``."""

    return ctx.spec.cadence if ctx.spec.rule_cadence == "same" else None


def _build_rule(factory: Callable[[dict[str, Any]], Strategy]) -> Callable[[ExperimentContext, str], BuiltPipeline]:
    def build(ctx: ExperimentContext, symbol: str) -> BuiltPipeline:
        params = dict(ctx.strategy_params or {})
        params["_prehistory"] = ctx.prehistory.get(symbol.upper())
        strategy = InstrumentedStrategy(factory(params), cadence=rule_cadence(ctx))
        return BuiltPipeline(kind="rule", strategy=strategy, summarize=strategy.summary)

    return build


def _sma_cross(params: dict[str, Any]) -> Strategy:
    from sentinel.backtest.strategies.sma_cross import SMACrossStrategy

    return SMACrossStrategy(**{k: v for k, v in params.items() if k in {"short_window", "long_window", "size"}})


def _sma_trend(params: dict[str, Any]) -> Strategy:
    from sentinel.backtest.strategies.sma_trend import SMATrendStrategy

    return SMATrendStrategy(
        short_window=int(params.get("trend_short_window", 20)),
        long_window=int(params.get("trend_long_window", 50)),
        prehistory=params.get("_prehistory"),
    )


def _buy_hold(params: dict[str, Any]) -> Strategy:
    from sentinel.backtest.strategies.buy_hold import BuyHoldStrategy

    return BuyHoldStrategy(**{k: v for k, v in params.items() if k in {"size"}})


def _build_finrl(ctx: ExperimentContext, symbol: str) -> BuiltPipeline:
    """FinRL seam: a policy (trained elsewhere) drives the engine bar-by-bar; stubbed if absent."""

    from sentinel.eval.finrl_adapter import FinRLStrategy, load_policy

    params = dict(ctx.strategy_params or {})
    inner = FinRLStrategy(
        policy=load_policy(params.get("finrl_policy")),
        warmup_bars=int(params.get("finrl_warmup_bars", 50)),
        prehistory=ctx.prehistory.get(symbol.upper()),
    )
    strategy = InstrumentedStrategy(inner, cadence=rule_cadence(ctx))

    def summarize() -> dict[str, Any]:
        summary = strategy.summary()
        summary["policy"] = inner.policy.name
        summary["stub"] = inner.is_stub
        return summary

    return BuiltPipeline(kind="rule", strategy=strategy, summarize=summarize, notes=inner.notes)


def _build_tradingagents(
    analysts: tuple[str, ...] | None = None,
) -> Callable[[ExperimentContext, str], BuiltPipeline]:
    def build(ctx: ExperimentContext, symbol: str) -> BuiltPipeline:
        return _build_tradingagents_for(ctx, symbol, analysts)

    return build


def _build_tradingagents_for(
    ctx: ExperimentContext, symbol: str, analysts: tuple[str, ...] | None
) -> BuiltPipeline:
    """TradingAgents on the same provider/models as the Sentinel rows of this experiment."""

    from sentinel.eval.sentinel_adapter import summarize_traces
    from sentinel.eval.tradingagents_adapter import (
        TradingAgentsPipelineAdapter,
        default_graph_factory,
        tradingagents_config,
    )

    llm = ctx.settings.llm
    params = dict(ctx.strategy_params or {})
    rounds = int(params.get("ta_debate_rounds", 1))
    factory = params.get("ta_graph_factory")  # tests inject a fake graph here
    if factory is None:
        suffix = "" if analysts is None else "_" + "-".join(analysts)
        workdir = ctx.spec.resolved_out_dir() / f"tradingagents{suffix}" / symbol.upper()
        factory = default_graph_factory(
            tradingagents_config(
                provider=llm.provider, quick_model=llm.quick_model, deep_model=llm.deep_model,
                workdir=workdir, max_debate_rounds=rounds, max_risk_rounds=rounds,
                selected_analysts=analysts,
            )
        )
    adapter = TradingAgentsPipelineAdapter(graph_factory=factory, symbol=symbol.upper(), mandate=ctx.mandate, conn=ctx.conn)
    llm_config = {"provider": llm.provider, "quick_model": llm.quick_model, "deep_model": llm.deep_model,
                  "debate_rounds": rounds, "max_position_pct_equity": ctx.mandate.max_position_pct_equity,
                  "analysts": list(analysts) if analysts else ["market", "social", "news", "fundamentals"]}

    def summarize() -> dict[str, Any]:
        return {**summarize_traces(adapter.traces), "llm": llm_config}

    return BuiltPipeline(
        kind="agent",
        agent=adapter,
        summarize=summarize,
        notes=lambda: [f"{t.as_of}: {t.error}" for t in adapter.traces if t.error],
    )


def _build_rl_v2(param: str) -> Callable[[ExperimentContext, str], BuiltPipeline]:
    def build(ctx: ExperimentContext, symbol: str) -> BuiltPipeline:
        return _build_rl_v2_for(ctx, symbol, param)

    return build


def _build_rl_v2_for(ctx: ExperimentContext, symbol: str, param: str) -> BuiltPipeline:
    """Improved RL baseline: seed-ensemble PPO from ``sentinel/eval/rl_v2.py`` (needs the rl extra)."""

    from sentinel.eval.rl_v2 import EnsemblePolicy, RLv2Strategy

    params = dict(ctx.strategy_params or {})
    path = params.get(param)
    if path is None:
        msg = f"this pipeline needs strategy_params[{param!r}] (an ensemble dir from rl_v2.train_ensemble)"
        raise ValueError(msg)
    inner = RLv2Strategy(policy=EnsemblePolicy(path), prehistory=ctx.prehistory.get(symbol.upper()))
    strategy = InstrumentedStrategy(inner, cadence=rule_cadence(ctx))

    def summarize() -> dict[str, Any]:
        summary = strategy.summary()
        summary["policy"] = str(path)
        summary["mean_target"] = (sum(inner.targets) / len(inner.targets)) if inner.targets else None
        return summary

    return BuiltPipeline(kind="rule", strategy=strategy, summarize=summarize)


PIPELINES: dict[str, PipelineSpec] = {
    "sentinel_debate_on": PipelineSpec(
        name="sentinel_debate_on",
        kind="agent",
        description="Sentinel 11-node multi-agent pipeline with the bull/bear research debate enabled.",
        config={"debate_enabled": True},
        build=_build_sentinel(debate_enabled=True),
    ),
    "sentinel_debate_off": PipelineSpec(
        name="sentinel_debate_off",
        kind="agent",
        description="Sentinel pipeline with the research debate bypassed (deterministic analyst roll-up).",
        config={"debate_enabled": False},
        build=_build_sentinel(debate_enabled=False),
    ),
    "sentinel_debate_off_judge": PipelineSpec(
        name="sentinel_debate_off_judge",
        kind="agent",
        description=(
            "Sentinel with the research debate bypassed but the same LLM research manager "
            "writing the plan from the analyst reports (fairer ablation: isolates the debate)."
        ),
        config={"debate_enabled": False, "debate_off_planner": "research_manager"},
        build=_build_sentinel(debate_enabled=False, debate_off_planner="research_manager"),
    ),
    "sma_cross": PipelineSpec(
        name="sma_cross",
        kind="rule",
        description="Rule baseline: SMA crossover (short/long window from strategy params).",
        config={"strategy": "sma_cross"},
        build=_build_rule(_sma_cross),
    ),
    "sma_trend": PipelineSpec(
        name="sma_trend",
        kind="rule",
        description="Rule baseline: long while SMA(20) > SMA(50) (state-based, warm-started; valid at any cadence).",
        config={"strategy": "sma_trend"},
        build=_build_rule(_sma_trend),
    ),
    "buy_hold": PipelineSpec(
        name="buy_hold",
        kind="rule",
        description="Rule baseline: buy on the first bar and hold.",
        config={"strategy": "buy_hold"},
        build=_build_rule(_buy_hold),
    ),
    "tradingagents": PipelineSpec(
        name="tradingagents",
        kind="agent",
        description=(
            "TradingAgents (Xiao et al., 2024), unmodified, on the same LLM provider/models as the "
            "Sentinel rows; 5-tier rating mapped to the mandate allowance. Needs `uv sync --extra tradingagents`."
        ),
        config={"system": "tradingagents"},
        build=_build_tradingagents(),
    ),
    "tradingagents_price": PipelineSpec(
        name="tradingagents_price",
        kind="agent",
        description=(
            "TradingAgents with only its market (price/indicator) analyst: the same information Sentinel "
            "sees in replay (no news, social or fundamentals). Information-parity variant."
        ),
        config={"system": "tradingagents", "analysts": ["market"]},
        build=_build_tradingagents(("market",)),
    ),
    "rl_v2": PipelineSpec(
        name="rl_v2",
        kind="rule",
        description=(
            "Improved RL baseline: PPO seed ensemble, weekly decisions, 0/50/100% target exposure, "
            "drawdown-penalised reward, trained on many stocks (strategy_params['rl_v2_policy'])."
        ),
        config={"strategy": "rl_v2"},
        build=_build_rl_v2("rl_v2_policy"),
    ),
    "rl_v2_cautious": PipelineSpec(
        name="rl_v2_cautious",
        kind="rule",
        description="rl_v2 trained with a larger drawdown penalty (strategy_params['rl_v2_cautious_policy']).",
        config={"strategy": "rl_v2_cautious"},
        build=_build_rl_v2("rl_v2_cautious_policy"),
    ),
    "finrl": PipelineSpec(
        name="finrl",
        kind="rule",
        description=(
            "FinRL-style deep-RL baseline (PPO, sentinel/eval/rl_env.py). Train with "
            "`sentinel eval train-rl`, then pass --finrl-policy <dir or model.zip>; without a "
            "policy it runs as a HOLD-only stub flagged in `notes`."
        ),
        config={"strategy": "finrl"},
        build=_build_finrl,
    ),
}


def get_pipeline(name: str) -> PipelineSpec:
    try:
        return PIPELINES[name]
    except KeyError as exc:
        msg = f"unknown pipeline {name!r}; available: {sorted(PIPELINES)}"
        raise ValueError(msg) from exc

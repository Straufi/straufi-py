from enum import StrEnum
from typing import NotRequired, TypedDict

Budget = dict[str, dict[str, float]]


class StrategyMode(StrEnum):
    PAPER = "paper"
    LIVE = "live"


class BuildStatus(StrEnum):
    AWAITING_UPLOAD = "awaiting-upload"
    QUEUED = "queued"
    BUILDING = "building"
    AVAILABLE = "available"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    ARCHIVED = "archived"


class InstrumentInfo(TypedDict):
    base: str
    quote: str
    broker: str


class Strategy(TypedDict):
    id: str
    displayName: str
    mode: NotRequired[StrategyMode]
    isActive: bool
    baseBudget: Budget
    instruments: list[InstrumentInfo]
    recurrenceDates: list[str]
    activeBuildId: NotRequired[str]
    deployedAt: NotRequired[str]


class Build(TypedDict):
    id: str
    strategyId: str
    status: BuildStatus
    createdAt: str
    failureReason: NotRequired[str]
    failureMessage: NotRequired[str]
    uploadChecksum: NotRequired[str]
    pythonVersion: NotRequired[str]


class CreatedBuild(TypedDict):
    build: Build
    uploadUrl: str
    uploadHeaders: dict[str, str]


class Execution(TypedDict):
    id: str
    buildId: str
    executionTime: str
    status: str
    failureReason: NotRequired[str]


class SimulationStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"

    @property
    def is_finished(self) -> bool:
        return self not in (SimulationStatus.CREATED, SimulationStatus.RUNNING)


class Backtest(TypedDict):
    id: str
    buildId: str
    strategyId: str
    startDate: str
    endDate: str
    recurrence: str
    createdAt: str
    simulationsCount: int
    instruments: list[InstrumentInfo]
    finishedAt: NotRequired[str]
    """Set once all simulations have finished."""


class MetricPoint(TypedDict):
    date: str
    values: dict[str, float]


class InstrumentPnl(TypedDict):
    instrument: InstrumentInfo
    pnl: float
    """Net PnL in USD across all trades for this instrument."""


class Metrics(TypedDict):
    """Backtest metrics. Returns are fractions (0.1 = 10%); ratios with zero denominator are omitted."""

    portfolioValue: list[MetricPoint]
    buyAndHold: list[MetricPoint]
    pnl: list[MetricPoint]
    fees: list[MetricPoint]
    totalReturn: float
    buyAndHoldReturn: float
    cagr: NotRequired[float]
    volatility: float
    sharpeRatio: float
    sortinoRatio: NotRequired[float]
    calmarRatio: NotRequired[float]
    maxDrawdown: float
    maxDrawdownDurationMs: float
    timeInMarket: float
    turnover: float
    totalFees: float
    averageTrade: NotRequired[float]
    profitFactor: NotRequired[float]
    instrumentPnl: list[InstrumentPnl]


class Simulation(TypedDict):
    """A single simulation run within a backtest."""

    id: str
    backtestId: str
    instruments: list[InstrumentInfo]
    budget: Budget
    progress: float
    status: SimulationStatus
    createdAt: str
    updatedAt: str
    metrics: NotRequired[Metrics]
    failureReason: NotRequired[str]
    failureMessage: NotRequired[str]
    startedAt: NotRequired[str]
    finishedAt: NotRequired[str]


class ExecutionLog(TypedDict):
    ts: str
    """Log timestamp (simulated tick time for backtests)."""
    source: str
    message: str
    truncated: bool


class Plan(StrEnum):
    FREE = "FREE"
    STARTER = "STARTER"
    ESSENTIALS = "ESSENTIALS"
    ADVANCED = "ADVANCED"


class Quota(TypedDict):
    used: int
    limit: NotRequired[int]
    """Omitted when unlimited."""
    resetsAt: NotRequired[str]
    """Reset timestamp (full reset for backtest hours, next slot for rolling hourly builds)."""


class BudgetQuota(TypedDict):
    used: NotRequired[float]
    limit: NotRequired[int]


class StrategyUsage(TypedDict):
    total: Quota
    active: Quota
    minFrequencyMinutes: int


class LiveTradingUsage(TypedDict):
    enabled: bool
    budgetUsd: BudgetQuota


class BacktestUsage(TypedDict):
    hours: Quota
    minAgeDays: int


class BuildUsage(TypedDict):
    hourly: Quota
    inProgress: Quota
    maxUploadBytes: int


class Usage(TypedDict):
    """Account plan limits and quota usage returned by `GET /v1/usage`."""

    plan: Plan
    strategies: StrategyUsage
    liveTrading: LiveTradingUsage
    backtests: BacktestUsage
    builds: BuildUsage

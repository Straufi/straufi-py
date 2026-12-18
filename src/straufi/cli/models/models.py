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
    """Once all its simulations are finished."""


class MetricPoint(TypedDict):
    date: str
    values: dict[str, float]


class InstrumentPnl(TypedDict):
    instrument: InstrumentInfo
    pnl: float
    """The sum of the PnL of its trades in USD, net of their fees."""


class Metrics(TypedDict):
    """Returns are fractions (0.1 is 10%). The gateway leaves out the ratios whose denominator is 0."""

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
    """One run of a backtest, with one budget."""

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
    """When it was written: in backtests, the simulated time of the tick."""
    source: str
    message: str
    truncated: bool


class Quota(TypedDict):
    used: int
    limit: NotRequired[int]
    """Absent when unlimited."""
    resetsAt: NotRequired[str]
    """When the usage goes back to 0 (backtest hours), or when the next unit frees up (builds, over a rolling hour)."""


class Usage(TypedDict):
    """`GET /v1/usage`: what the account used of its plan's quotas."""

    backtestHours: Quota
    """The hours of backtests started in the plan's period."""
    builds: Quota
    """The builds created in the last hour, across all strategies."""

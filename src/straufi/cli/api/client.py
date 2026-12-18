from collections.abc import Iterator
from datetime import datetime
from typing import Any

from ...lib.errors import StraufiError
from .. import auth
from ..models import (
    Backtest,
    Budget,
    Build,
    BuildStatus,
    CreatedBuild,
    Execution,
    ExecutionLog,
    InstrumentInfo,
    Simulation,
    Strategy,
    StrategyMode,
    Usage,
)
from . import api


class StraufiClient:
    def _request(
        self, method: str, path: str, body: dict[str, Any] | None = None, query: dict[str, Any] | None = None
    ) -> Any:
        # Asked for on every request because access token lasts only 15 minutes.
        token = auth.access_token()
        if token is None:
            raise StraufiError("You are not logged in: run `straufi login` first.")
        try:
            return api.request(method, path, body, query, token)
        except api.GatewayError as e:
            if e.status == 401:
                raise auth.SessionExpiredError() from None
            raise

    def _get(self, path: str, what: str) -> Any:
        """GETs one resource, saying which one when it's not found."""
        try:
            return self._request("GET", path)
        except api.GatewayError as e:
            if e.status == 404:
                raise StraufiError(f"{what} doesn't exist, or belongs to another account.") from None
            raise

    def create_strategy(self, name: str, mode: StrategyMode) -> Strategy:
        return self._request("POST", "/v1/strategies", {"displayName": name, "mode": mode})

    def get_strategy(self, strategy_id: str) -> Strategy:
        return self._get(f"/v1/strategies/{strategy_id}", f"Strategy {strategy_id}")

    def set_active(self, strategy_id: str, active: bool) -> Strategy:
        return self._request("PATCH", f"/v1/strategies/{strategy_id}", {"isActive": active})

    def deploy(self, strategy_id: str, build_id: str, budget: Budget | None = None) -> Strategy:
        body: dict[str, Any] = {"buildId": build_id}
        if budget is not None:
            body["baseBudget"] = budget
        return self._request("POST", f"/v1/strategies/{strategy_id}/promote", body)

    def create_build(self, strategy_id: str) -> CreatedBuild:
        return self._request("POST", f"/v1/strategies/{strategy_id}/builds")

    def commit_build(
        self, build_id: str, manifest: dict[str, Any], checksum: str, size: int, python_version: str
    ) -> Build:
        body = {
            "submittedManifest": manifest,
            "uploadChecksum": checksum,
            "uploadSizeBytes": size,
            "pythonVersion": python_version,
        }
        return self._request("POST", f"/v1/builds/{build_id}/commit", body)

    def get_build(self, build_id: str) -> Build:
        return self._get(f"/v1/builds/{build_id}", f"Build {build_id}")

    def list_builds(self, strategy_id: str, status: BuildStatus | None = None, limit: int = 20) -> list[Build]:
        query = {"status": status, "pageSize": limit}
        return self._request("GET", f"/v1/strategies/{strategy_id}/builds", query=query)["builds"]

    def cancel_build(self, build_id: str) -> Build:
        return self._request("POST", f"/v1/builds/{build_id}/cancel")

    def list_executions(self, strategy_id: str, limit: int = 5) -> list[Execution]:
        query = {"pageSize": limit}
        return self._request("GET", f"/v1/strategies/{strategy_id}/executions", query=query)["executions"]

    def create_backtest(self, build_id: str, start: datetime, end: datetime, budget: Budget) -> Backtest:
        body = {
            "buildId": build_id,
            "startDate": start.isoformat().replace("+00:00", "Z"),
            "endDate": end.isoformat().replace("+00:00", "Z"),
            "budget": budget,
        }
        return self._request("POST", "/v1/backtests", body)

    def get_backtest(self, backtest_id: str) -> Backtest:
        return self._get(f"/v1/backtests/{backtest_id}", f"Backtest {backtest_id}")

    def list_backtests(self, strategy_id: str, limit: int = 20) -> list[Backtest]:
        """The last backtests of the strategy, the most recent first."""
        query = {"pageSize": limit}
        return self._request("GET", f"/v1/strategies/{strategy_id}/backtests", query=query)["backtests"]

    def cancel_backtest(self, backtest_id: str) -> Backtest:
        return self._request("POST", f"/v1/backtests/{backtest_id}/cancel")

    def list_simulations(self, backtest_id: str) -> list[Simulation]:
        return self._request("GET", f"/v1/backtests/{backtest_id}/simulations")["simulations"]

    def list_simulation_logs(self, simulation_id: str) -> Iterator[ExecutionLog]:
        """All the logs of a simulation, in order, fetching the pages as they are read."""
        token = None
        while True:
            query = {"pageSize": 1000, "pageToken": token}
            page = self._request("GET", f"/v1/simulations/{simulation_id}/logs", query=query)
            yield from page["executionLogs"]
            if not (token := page.get("nextPageToken")):
                return

    def get_usage(self) -> Usage | None:
        """Get the current account's usage quotas."""
        return self._request("GET", "/v1/usage")

    def list_instruments(self) -> list[InstrumentInfo]:
        """The instruments strategies can trade. Doesn't need a login."""
        return api.request("GET", "/v1/instruments")["instruments"]

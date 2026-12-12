"""Exact-date comparisons with one locally supplied CAD total-return index series."""

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
from pathlib import Path

from portfolio_analytics.csv_inputs import required_rows


@dataclass(frozen=True)
class BenchmarkLevel:
    date: date
    level: Decimal
    source_line: int


@dataclass(frozen=True)
class BenchmarkSeries:
    name: str
    source: str
    filename: str
    file_sha256: str
    levels: dict[date, BenchmarkLevel]

    @classmethod
    def read(cls, path: Path) -> "BenchmarkSeries":
        content = path.read_bytes()
        identity = None
        levels = {}
        for line, row in required_rows(path, "date benchmark currency return_basis level source", content):
            location = f"{path.name} line {line}"
            if (row["currency"], row["return_basis"]) != ("CAD", "total_return"):
                raise ValueError(f"{location}: expected CAD total_return levels.")
            key = (row["benchmark"], row["source"])
            if identity is not None and identity != key:
                raise ValueError(f"{location}: expected one benchmark and source throughout the file.")
            identity = key
            try:
                day = date.fromisoformat(row["date"])
                level = Decimal(row["level"])
            except (ValueError, InvalidOperation) as error:
                raise ValueError(f"{location}: invalid date or benchmark level.") from error
            if day.isoformat() != row["date"] or not level.is_finite() or level <= 0:
                raise ValueError(f"{location}: expected YYYY-MM-DD and a positive finite index level.")
            if day in levels:
                raise ValueError(f"{location}: duplicate benchmark date {day}.")
            levels[day] = BenchmarkLevel(day, level, line)
        if identity is None:
            raise ValueError(f"{path.name}: expected at least one benchmark observation.")
        return cls(*identity, path.name, sha256(content).hexdigest(), levels)

    def evidence(self) -> dict:
        return {"name": self.name, "source": self.source, "filename": self.filename, "file_sha256": self.file_sha256,
                "currency": "CAD", "return_basis": "total_return"}

    def period_return(self, start: date, end: date) -> dict:
        if end <= start:
            raise ValueError("A benchmark return requires two increasing dates.")
        opening, closing = self.levels.get(start), self.levels.get(end)
        with localcontext() as context:
            context.prec = 50
            rate = (closing.level / opening.level - 1) * 100 if opening and closing else None
        return {"start": start, "end": end, "return_pct": rate,
                "opening": asdict(opening) if opening else None, "closing": asdict(closing) if closing else None,
                "missing_dates": [day for day in (start, end) if day not in self.levels]}


def benchmark_comparison(account: dict, series: BenchmarkSeries) -> dict:
    if account["currency"] != "CAD":
        raise ValueError("Both returns must be denominated in CAD.")
    interval = series.period_return(account["start"], account["end"])
    account_pct = account["period_return_pct"] if account["status"] == "calculated" else None
    uninvested = [{"start": part["start"], "end": part["end"]} for part in account["subperiods"]
                  if part["status"] == "no_invested_capital"]
    benchmark_pct = interval["return_pct"]
    issues = []
    if account_pct is None:
        issues.append("unsupported_account_time_weighted_return")
    if uninvested:
        issues.append("account_return_excludes_uninvested_intervals")
    if benchmark_pct is None:
        issues.append("missing_benchmark_endpoint")
    with localcontext() as context:
        context.prec = 50
        difference = None if issues else account_pct - benchmark_pct
    return {
        "scope": account["scope"], "start": account["start"], "end": account["end"], "currency": "CAD",
        "benchmark": series.evidence(), "benchmark_interval": interval,
        "account_return_pct": account_pct, "benchmark_return_pct": benchmark_pct, "difference_pp": difference,
        "account_status": account["status"], "account_issues": account["issues"], "uninvested_intervals": uninvested,
        "status": "unavailable" if issues else "calculated", "issues": issues,
    }

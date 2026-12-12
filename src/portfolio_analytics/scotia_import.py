"""Read local Scotia iTRADE transaction exports for one account."""

import argparse
from collections import Counter
from collections.abc import Callable
import csv
from dataclasses import asdict
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import cache, partial
from io import StringIO
import json
from pathlib import Path
import re
import sqlite3
import sys

from portfolio_analytics.allocation import allocation_report
from portfolio_analytics.benchmark import BenchmarkSeries, benchmark_comparison
from portfolio_analytics.daily_history import calendar_dates, daily_history, performance_interval
from portfolio_analytics.distributions import distribution_report
from portfolio_analytics.drawdown import observed_drawdown
from portfolio_analytics.eodhd import snapshot_history
from portfolio_analytics.fx import DEFAULT_DB, FxObservation, lookup_rate
from portfolio_analytics.historical_valuation import HistoricalCloses, compare_holdings, reconstruct_settled_snapshot
from portfolio_analytics.ledger import (
    AccountLedger, AccountScope, CashSummary, CURRENCIES, PositionComparison,
    SourceRow, SplitReviewRequired, Transaction, ZERO,
)
from portfolio_analytics.money_weighted import money_weighted_report
from portfolio_analytics.period_change import period_change_report, valuation_endpoint
from portfolio_analytics.statements import CashStatement, read_cash_statement
from portfolio_analytics.splits import read_confirmations
from portfolio_analytics.time_weighted import time_weighted_report
from portfolio_analytics.valuation import ReportedPosition, value_settled_snapshot
from portfolio_analytics.valuation_coverage import coverage_summary, endpoint_coverage, summarize_valuations


COLUMNS = (
    "Description", "Symbol", "Transaction date", "Settlement date",
    "Account Currency", "Activity", "Quantity", "Currency of Price",
    "Price", "Settlement amount",
)
ACTIVITIES = {
    "BUY": ("buy", 1, -1),
    "SELL": ("sell", -1, 1),
    "Stock dividend": ("distribution", 0, 1),
    "Tax": ("tax", 0, -1),
    "Deposit": ("deposit", 0, 1),
    "Withdraw": ("withdrawal", 0, -1),
}


def _decimal(value: str) -> Decimal:
    if not re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", value):
        raise ValueError("Invalid decimal field.")
    return Decimal(value.replace(",", ""))


def _date(value: str) -> date:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected dates in YYYY-MM-DD format.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("Invalid calendar date.") from None


def _parse_row(values: list[str], line: int) -> Transaction:
    if len(values) != len(COLUMNS):
        raise ValueError("Unexpected column count.")
    row = dict(zip(COLUMNS, (value.strip() for value in values)))
    activity = row["Activity"]
    if activity not in ACTIVITIES:
        raise ValueError("Unsupported activity. Review the source row.")
    event, quantity_sign, cash_sign = ACTIVITIES[activity]
    transaction_date = _date(row["Transaction date"])
    settlement_date = _date(row["Settlement date"])
    if settlement_date < transaction_date:
        raise ValueError("Settlement precedes the transaction date.")
    account_currency = row["Account Currency"]
    price_currency = row["Currency of Price"]
    if account_currency not in CURRENCIES or price_currency not in CURRENCIES:
        raise ValueError("Unsupported currency.")

    symbol = row["Symbol"] or None
    quantity = _decimal(row["Quantity"])
    unit_price = _decimal(row["Price"])
    settlement = _decimal(row["Settlement amount"])
    if quantity.compare(ZERO) != quantity_sign or settlement.compare(ZERO) != cash_sign:
        raise ValueError("Unexpected quantity or settlement sign for the activity.")
    if quantity_sign and (symbol is None or unit_price <= ZERO):
        raise ValueError("A trade requires a symbol and positive price.")
    if not quantity_sign and unit_price != ZERO:
        raise ValueError("Expected a zero price for cash activity.")
    return Transaction(
        event, symbol, transaction_date, settlement_date, account_currency,
        price_currency, quantity, unit_price, settlement, row["Description"], line,
    )


def _parse_export(payload: bytes) -> list[Transaction]:
    reader = csv.reader(StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    transactions = []
    try:
        header = next(reader, [])
        if tuple(field.strip() for field in header) != COLUMNS:
            raise ValueError("Unexpected Scotia transaction CSV header.")
        for values in reader:
            if values:
                transactions.append(_parse_row(values, reader.line_num))
    except (ValueError, InvalidOperation, csv.Error) as error:
        raise ValueError(f"CSV line {reader.line_num}: {error}") from None
    if not transactions:
        raise ValueError("The export contains no transactions.")
    return transactions


def _read_positions(path: Path, *, with_values: bool) -> dict[str, ReportedPosition]:
    positions = {}
    required = {"Symbol", "Quantity"}
    if with_values:
        required.update(("Currency", "Market value ($)"))
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        try:
            header = [column.strip() for column in next(reader, [])]
            if len(set(header)) != len(header) or not required <= set(header):
                raise ValueError(f"Expected unique headers including {', '.join(sorted(required))}.")
            for values in reader:
                if not values:
                    continue
                if len(values) != len(header):
                    raise ValueError("Unexpected position column count.")
                row = dict(zip(header, (value.strip() for value in values)))
                if row.get("Asset class", "").casefold() in {"cash", "cash equivalents"}:
                    raise ValueError("Supply a positions-only reference without cash rows.")
                symbol = row["Symbol"]
                if not symbol or symbol in positions:
                    raise ValueError("Position symbols must be nonblank and unique.")
                quantity = _decimal(row["Quantity"])
                currency, value = None, None
                if with_values:
                    currency = row["Currency"]
                    if currency not in CURRENCIES:
                        raise ValueError("Expected CAD or USD for the reported market value.")
                    if row["Market value ($)"]:
                        value = _decimal(row["Market value ($)"])
                        if value and (not quantity or value.is_signed() != quantity.is_signed()):
                            raise ValueError("Market value is inconsistent with the signed quantity.")
                positions[symbol] = ReportedPosition(quantity, reader.line_num, currency, value)
        except (ValueError, InvalidOperation, csv.Error) as error:
            raise ValueError(f"Positions CSV line {reader.line_num}: {error}") from None
    return positions


def read_position_quantities(path: Path) -> dict[str, Decimal]:
    """Read a position-only CSV with one quantity per broker symbol."""
    positions = _read_positions(path, with_values=False)
    return {symbol: row.quantity for symbol, row in positions.items()}


class ScotiaAdapter:
    broker = "scotia_itrade"
    parse = staticmethod(_parse_export)


class ScotiaLedger(AccountLedger):
    """Convenience entry point for a local Scotia account."""

    def __init__(self, owner: str = "local", account: str = "local") -> None:
        super().__init__(AccountScope(owner, ScotiaAdapter.broker, account))

    def import_csv(self, path: Path) -> int:
        return self.import_export(path, self.scope, ScotiaAdapter())


def _cash_amounts(entries: list[str]) -> dict[str, Decimal]:
    amounts = {}
    for entry in entries:
        currency, separator, value = entry.partition("=")
        if not separator or currency not in CURRENCIES or currency in amounts:
            raise ValueError("Specify each cash currency once, e.g. CAD=100.00 or USD=0.")
        amounts[currency] = _decimal(value)
    return amounts


def _select_sources(labels: list[str], sources: list[SourceRow]) -> set[SourceRow]:
    selected = set()
    for label in labels:
        file, _, line = label.rpartition(":")
        matches = [
            source for source in sources
            if file in (source.filename, source.file_digest) and str(source.line) == line
        ]
        if len(matches) != 1:
            raise ValueError("Expected one candidate per FILE:LINE. Use DIGEST:LINE for ambiguous names.")
        selected.add(matches[0])
    return selected


def _dated_holdings(
    ledger: AccountLedger, path: Path | None, as_of: date, opening_positions: dict[str, Decimal],
    *, settled: bool, with_values: bool, cash: dict[str, CashSummary],
    statement: CashStatement | None, observed_cash: dict[str, Decimal],
    lookup_usd_cad: Callable[[date], FxObservation | None],
    history: HistoricalCloses | None, opening_file: Path | None,
) -> tuple[list[PositionComparison], dict | None]:
    cash_source = {"filename": statement.filename, "source_lines": statement.source_lines} if statement else None
    comparisons = []
    reference = None
    if path is not None:
        positions = _read_positions(path, with_values=with_values)
        quantities = {symbol: row.quantity for symbol, row in positions.items()}
        comparisons = ledger.reconcile_positions(quantities, as_of, opening=opening_positions, settled=settled)
        if with_values:
            reference = value_settled_snapshot(
                as_of, positions, comparisons, cash, lookup_usd_cad=lookup_usd_cad, same_day_observed_cash=observed_cash,
            )
            reference.update(
                scope=asdict(ledger.scope), positions_source=path.name, reference_date_basis="user_supplied",
                position_exceptions=[asdict(row) for row in comparisons if row.status != "match"],
            )
            if cash_source:
                reference["cash_statement"] = cash_source
    if history is None:
        return comparisons, reference

    marked = reconstruct_settled_snapshot(
        ledger, as_of, history, opening_positions, cash, opening_source=opening_file.name if opening_file else None,
        lookup_usd_cad=lookup_usd_cad, observed_cash=observed_cash,
    )
    if cash_source:
        marked["cash_statement"] = cash_source
    if reference is None:
        return comparisons, marked
    marked["broker_comparison"] = compare_holdings(marked, reference)
    marked["broker_comparison"]["quantity_counts"] = dict(Counter(row.status for row in comparisons))
    reference["reconstruction"] = marked
    return comparisons, reference


def _interim_files(entries: list[list[str]], start: date, end: date) -> dict[date, Path]:
    files = {}
    for raw_day, filename in entries:
        day = _date(raw_day)
        if not start < day < end or day in files:
            raise ValueError("Supply each interim date once per file type, strictly between the endpoints.")
        files[day] = Path(filename)
    return files


def _performance_reports(args, ledger, closing_value, opening_positions, opening_cash, observed_cash,
                         interim_files, interim_statements, lookup_usd_cad, history, start_statement) -> dict:
    def dated_value(day, positions_file, evidence):
        balances = ledger.cash_summary(
            day, opening=opening_cash, statement=evidence.balances if evidence else None,
            prior_statement=start_statement if history and day > args.period_start else None,
        )
        _, value = _dated_holdings(
            ledger, positions_file, day, opening_positions, settled=True, with_values=True,
            cash=balances, statement=evidence, lookup_usd_cad=lookup_usd_cad, history=history,
            opening_file=args.opening_positions,
            observed_cash=observed_cash if args.observed_on == day else {},
        )
        return value

    opening = dated_value(args.period_start, args.start_positions, start_statement)
    known = {args.period_start: opening, args.as_of: closing_value}

    def value_on(day):
        if day in known:
            return known[day]
        evidence = read_cash_statement(interim_statements[day], ledger.scope, day) if day in interim_statements else None
        return dated_value(day, interim_files.get(day), evidence)

    conflicts = {}
    if args.daily_history:
        for day in sorted(interim_files.keys() | interim_statements.keys()):
            known[day] = value_on(day)
            check = endpoint_coverage(valuation_endpoint(known[day]))
            conflicts[day] = [issue for issue in check["issues"] if not issue.startswith("missing_")]

    def reviewed_period(first, last):
        period = period_change_report(ledger, first, last, lookup_usd_cad=lookup_usd_cad)
        evidence_issues = [f"{day}:{issue}" for day, issues in conflicts.items()
                           if first["as_of"] < day < last["as_of"] for issue in issues]
        if evidence_issues:
            period["issues"].extend(evidence_issues)
            period.update(status="review_required", investment_gain_loss_cad=None)
        return period

    whole = reviewed_period(opening, closing_value)
    result = {"period_change": whole}
    values = [opening, closing_value]
    if args.money_weighted_return:
        result["money_weighted_return"] = money_weighted_report(whole)
    if args.time_weighted_return:
        flow_days = {flow["settlement_date"] for flow in whole["external_flows"]}
        interior = flow_days - {args.as_of}
        if not args.daily_history and interim_statements.keys() - (interior | interim_files.keys()):
            raise ValueError("An interim cash statement needs a flow date or dated positions.")
        supplied_flow_days = sorted(interior if history else interim_files.keys() & interior)
        periods = None
        if supplied_flow_days:
            values = [opening]
            for day in supplied_flow_days:
                known[day] = value_on(day)
                values.append(known[day])
            values.append(closing_value)
            periods = [reviewed_period(first, last) for first, last in zip(values, values[1:])]
        twr = time_weighted_report(whole, periods)
        twr["unused_nonflow_dates"] = sorted(interim_files.keys() - flow_days)
        result["time_weighted_return"] = twr
    if args.daily_history and args.coverage_only:
        days = calendar_dates(args.period_start, args.as_of)
        result["daily_coverage_summary"] = summarize_valuations((value_on(day) for day in days), daily=True)
    elif args.daily_history:
        last_settlement = max((row.settlement_date for _, row in ledger.reviewed_rows() if row.settlement_date <= args.as_of),
                              default=None)
        interval_on = partial(performance_interval, ledger, lookup_usd_cad=lookup_usd_cad) if args.performance_history else None
        result["daily_history"] = daily_history(
            args.period_start, args.as_of, value_on, scope=asdict(ledger.scope),
            latest_settlement=last_settlement, interval_on=interval_on,
        )
        if args.drawdown:
            result["drawdown"] = observed_drawdown(result["daily_history"])
        series = BenchmarkSeries.read(args.benchmark) if args.benchmark else None
        if series is not None:
            result["benchmark_comparison"] = benchmark_comparison(result["time_weighted_return"], series)
        if args.volatility:
            from portfolio_analytics.volatility import benchmark_risk, trailing_volatility

            result["volatility"] = trailing_volatility(result["daily_history"])
            if series is not None:
                result["benchmark_risk"] = benchmark_risk(result["volatility"], series)
    if history:
        result["historical_valuations"] = [
            {"as_of": value["as_of"], "selected_basis": value["valuation_basis"],
             "reconstruction": value.get("reconstruction", value)} for value in values
        ]
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="+", type=Path, help="Exports from the same account")
    parser.add_argument("--owner", default="local", help="Local owner label for these exports")
    parser.add_argument("--account", default="local", help="Local brokerage account label")
    parser.add_argument("--keep-row", action="append", default=[], metavar="FILE:LINE")
    parser.add_argument("--exclude-row", action="append", default=[], metavar="FILE:LINE")
    parser.add_argument("--as-of", type=_date, help="Inclusive YYYY-MM-DD cutoff")
    parser.add_argument("--trade-settlements", action="store_true",
                        help="Explain each settled buy and sell, with source file and line.")
    parser.add_argument("--distributions", action="store_true",
                        help="Show settled distribution and tax postings by holding and currency.")
    basis = parser.add_mutually_exclusive_group()
    basis.add_argument("--settled-positions", action="store_true")
    basis.add_argument("--trade-date-positions", action="store_true")
    parser.add_argument("--positions-reference", type=Path)
    parser.add_argument("--confirmed-splits", type=Path, help="Local account-scoped confirmations of dated share splits.")
    parser.add_argument("--coverage-only", action="store_true",
                        help="Print aggregate evidence counts only. A mapping and prices are optional.")
    parser.add_argument("--security-map", type=Path, help="CSV mapping broker symbols to listings for this period.")
    price_input = parser.add_mutually_exclusive_group()
    price_input.add_argument("--historical-closes", type=Path, help="CSV of dated as-traded closes with source and currency.")
    price_input.add_argument("--price-snapshot", type=Path, action="append",
                             help="Verify and use a local EODHD snapshot directory. Repeat for more listings or dates.")
    parser.add_argument("--valuation", action="store_true",
                        help="Value a dated settled holdings reference and reconstructed cash in CAD.")
    parser.add_argument("--allocation", action="store_true",
                        help="Include valuation and holding percentages of the account and securities.")
    parser.add_argument("--period-start", type=_date,
                        help="Opening end-of-day cutoff for a CAD change report ending on --as-of.")
    parser.add_argument("--money-weighted-return", action="store_true",
                        help="Show the selected period's money-weighted return and its annualized equivalent.")
    parser.add_argument("--time-weighted-return", action="store_true",
                        help="Link returns between dated settled valuations and list missing external-flow dates.")
    parser.add_argument("--daily-history", action="store_true",
                        help="Show a settled account value or an evidence gap for every calendar date in the period.")
    parser.add_argument("--performance-history", action="store_true",
                        help="Include daily history and returns between supported values, labeled with actual dates.")
    parser.add_argument("--drawdown", action="store_true",
                        help="Include performance history and the worst observed peak-to-trough loss in covered periods.")
    parser.add_argument("--volatility", action="store_true",
                        help="Measure annualized CAD volatility from the last 60 consecutive Toronto session returns.")
    parser.add_argument("--benchmark", type=Path,
                        help="Compare with a local CAD total-return index. Add --volatility for 60-session tracking error.")
    parser.add_argument("--interim-positions", nargs=2, action="append", default=[], metavar=("DATE", "CSV"),
                        help="Settled holdings on an intermediate date. Repeat for additional dates.")
    parser.add_argument("--interim-cash-statement", nargs=2, action="append", default=[], metavar=("DATE", "CSV"),
                        help="Optional same-day settled cash for an interim valuation.")
    parser.add_argument("--start-positions", type=Path, help="Settled holdings export on --period-start.")
    parser.add_argument("--start-cash-statement", type=Path,
                        help="Optional settled cash statement for the opening snapshot.")
    parser.add_argument("--fx-db", type=Path, default=DEFAULT_DB,
                        help="Local Bank of Canada SQLite cache for dated USD market values or cash.")
    opening = parser.add_mutually_exclusive_group()
    opening.add_argument("--opening-positions", type=Path)
    opening.add_argument("--assume-zero-opening", action="store_true")
    parser.add_argument("--opening-cash", action="append", default=[], metavar="CCY=AMOUNT",
                        help="Cash immediately before the imported history. Repeat per currency.")
    parser.add_argument("--observed-cash", action="append", default=[], metavar="CCY=AMOUNT",
                        help="Cash seen in the account on --observed-on. Repeat per currency.")
    parser.add_argument("--observed-on", type=_date, help="Date of the cash observation")
    parser.add_argument("--cash-statement", type=Path,
                        help="Local CSV of same-account settled statement balances on --as-of.")
    args = parser.parse_args()
    args.performance_history = args.performance_history or args.drawdown or args.volatility
    args.time_weighted_return = args.time_weighted_return or bool(args.benchmark)
    args.daily_history = args.daily_history or args.performance_history or bool(args.benchmark)
    prices_supplied = bool(args.historical_closes or args.price_snapshot)
    use_history = bool(args.daily_history or args.coverage_only or prices_supplied)
    if (prices_supplied and not args.security_map) or (args.security_map and not use_history):
        parser.error("Use --security-map with --historical-closes or --price-snapshot.")
    if (args.money_weighted_return or args.time_weighted_return) and args.period_start is None:
        parser.error("A return calculation requires --period-start.")
    if args.daily_history and args.period_start is None:
        parser.error("--daily-history requires --period-start.")
    if (args.interim_positions or args.interim_cash_statement) and not (args.time_weighted_return or args.daily_history):
        parser.error("Interim references require --time-weighted-return or --daily-history.")
    if args.start_positions and not args.period_start:
        parser.error("--start-positions requires --period-start.")
    if args.period_start and not (args.start_positions or use_history):
        parser.error("Supply --start-positions or historical closes for the opening date.")
    if args.start_cash_statement and not args.period_start:
        parser.error("--start-cash-statement requires --period-start.")
    if args.period_start and (not args.as_of or args.period_start >= args.as_of):
        parser.error("--period-start must precede an explicit --as-of date.")
    needs_valuation = bool(args.valuation or args.allocation or args.period_start or use_history)
    has_holdings = bool(args.positions_reference or use_history)
    if args.confirmed_splits and not (has_holdings and args.settled_positions):
        parser.error("--confirmed-splits requires dated holdings and --settled-positions.")
    if needs_valuation and not (has_holdings and args.settled_positions):
        parser.error("Valuation requires --settled-positions and a positions reference or historical closes.")
    if bool(args.observed_cash) != bool(args.observed_on):
        parser.error("Use --observed-cash and --observed-on together.")
    if args.cash_statement and args.as_of is None:
        parser.error("--cash-statement requires an explicit --as-of date.")
    try:
        opening_cash = _cash_amounts(args.opening_cash)
        observed_cash = _cash_amounts(args.observed_cash)
        interim_files = _interim_files(args.interim_positions, args.period_start, args.as_of)
        interim_statements = _interim_files(args.interim_cash_statement, args.period_start, args.as_of)
        if not use_history and interim_statements.keys() - interim_files.keys():
            raise ValueError("An interim cash statement requires positions for the same date.")
    except ValueError as error:
        parser.error(str(error))
    if has_holdings:
        if args.as_of is None or not (args.settled_positions or args.trade_date_positions):
            parser.error("Dated holdings require --as-of and an explicit position basis.")
        if not (args.opening_positions or args.assume_zero_opening):
            parser.error("Use --opening-positions or --assume-zero-opening.")
    elif args.opening_positions or args.assume_zero_opening:
        parser.error("Opening positions options require a positions reference or historical closes.")
    try:
        ledger = ScotiaLedger(owner=args.owner, account=args.account)
        statement = (
            read_cash_statement(args.cash_statement, ledger.scope, args.as_of)
            if args.cash_statement else None
        )
        start_statement = (read_cash_statement(args.start_cash_statement, ledger.scope, args.period_start)
                           if args.start_cash_statement else None)
        for path in args.csv:
            ledger.import_csv(path)
        if args.confirmed_splits:
            ledger.add_confirmed_splits(read_confirmations(args.confirmed_splits))
    except (OSError, ValueError) as error:
        if args.coverage_only:
            parser.exit(2, "Coverage unavailable: account inputs could not be read or validated.\n")
        parser.exit(2, f"Import failed: {error}\n")
    as_of = args.as_of or max(row.settlement_date for row in ledger.transactions)
    overlaps = ledger.overlap_groups()
    review = None
    if args.keep_row or args.exclude_row:
        sources = [source for group in overlaps.values() for source in group]
        try:
            keep = _select_sources(args.keep_row, sources)
            exclude = _select_sources(args.exclude_row, sources)
            ledger.resolve_overlaps(ledger.scope, keep=keep, exclude=exclude)
        except ValueError as error:
            parser.error(str(error))
        review = {
            "kept": [asdict(source) for source in sources if source in keep],
            "excluded": [asdict(source) for source in sources if source in exclude],
        }
    elif overlaps:
        if args.coverage_only:
            print(json.dumps({"status": "review_required", "ambiguous_groups": len(overlaps)}), file=sys.stderr)
            parser.exit(2)
        groups = []
        for row, sources in overlaps.items():
            event = asdict(row)
            del event["description"], event["source_line"]
            groups.append({"transaction": event, "sources": [asdict(source) for source in sources]})
        print(json.dumps({
            "status": "review_required", "scope": asdict(ledger.scope), "groups": groups,
        }, default=str, indent=2), file=sys.stderr)
        parser.exit(2)
    cash = ledger.cash_summary(
        as_of, opening=opening_cash, statement=statement.balances if statement else None,
        prior_statement=start_statement if use_history else None,
    )
    report = {
        "scope": asdict(ledger.scope),
        "as_of": as_of,
        "rows_imported": len(ledger.transactions),
        "position_basis": "settlement_date" if args.settled_positions else "transaction_date",
        "net_position_changes": ledger.position_changes(as_of, settled=args.settled_positions),
        "cash_currency_basis": "provisional_account_currency",
        "settled_cash": {
            currency: asdict(summary)
            for currency, summary in cash.items()
        },
    }
    if statement:
        report["cash_statement"] = {"source": "user_transcribed_statement", **asdict(statement)}
    if args.distributions:
        report["distributions"] = [asdict(holding) for holding in distribution_report(ledger, as_of)]
    if args.trade_settlements:
        trades = ledger.trade_settlements(as_of)
        report["trade_settlements"] = {
            "exact_same_currency": sum(t.settlement_minus_principal == ZERO for t in trades),
            "different_same_currency": sum(
                t.settlement_minus_principal is not None and t.settlement_minus_principal != ZERO
                for t in trades
            ),
            "cross_currency": sum(t.price_currency != t.settlement_currency for t in trades),
            "commission_status": "unverified",
            "fx_markup_status": "unverified",
            "trades": [asdict(trade) for trade in trades],
        }
    if review is not None:
        report["overlap_review"] = review
        report["rows_counted"] = len(ledger.transactions) - len(review["excluded"])
    if observed_cash:
        observations = {}
        for currency, amount in observed_cash.items():
            ending = cash[currency].calculated_ending
            observations[currency] = {
                "observed_amount": amount,
                "calculated_minus_observed": None if ending is None else ending - amount,
            }
        report["cash_observation"] = {
            "observed_on": args.observed_on,
            "ledger_as_of": as_of,
            "same_date": args.observed_on == as_of,
            "currencies": observations,
        }
    if has_holdings:
        try:
            opening_positions = (
                read_position_quantities(args.opening_positions) if args.opening_positions else {}
            )
            if args.confirmed_splits:
                roll = ledger.position_rollforward(as_of, opening=opening_positions, settled=True)
                report["confirmed_splits"] = roll.split_events
                report["net_traded_units_as_posted"] = roll.traded
                report["net_position_changes"] = {
                    symbol: units - opening_positions.get(symbol, ZERO) for symbol, units in roll.quantities.items()
                }
            lookup_usd_cad = cache(partial(lookup_rate, args.fx_db))
            history = None
            if args.price_snapshot:
                history = snapshot_history(args.security_map, args.price_snapshot)
            elif args.security_map:
                history = HistoricalCloses.read(args.security_map, args.historical_closes)
            elif use_history:
                history = HistoricalCloses({}, {}, None, None)
            comparisons, closing_value = _dated_holdings(
                ledger, args.positions_reference, as_of, opening_positions, settled=args.settled_positions,
                with_values=needs_valuation, cash=cash, statement=statement, lookup_usd_cad=lookup_usd_cad,
                history=history, opening_file=args.opening_positions,
                observed_cash=observed_cash if args.observed_on == as_of else {},
            )
            if closing_value is not None:
                report["valuation"] = closing_value
                if args.allocation:
                    report["allocation"] = allocation_report(closing_value)
                if args.period_start:
                    report.update(_performance_reports(
                        args, ledger, closing_value, opening_positions, opening_cash, observed_cash,
                        interim_files, interim_statements, lookup_usd_cad, history, start_statement,
                    ))
        except SplitReviewRequired as error:
            details = {"status": "review_required", "reason": "unresolved_split"}
            if not args.coverage_only:
                details["details"] = str(error)
            parser.exit(2, json.dumps(details) + "\n")
        except (OSError, ValueError, sqlite3.Error) as error:
            if args.coverage_only:
                parser.exit(2, "Coverage unavailable: reconciliation inputs could not be read or validated.\n")
            parser.exit(2, f"Reconciliation failed: {error}\n")
        if args.positions_reference:
            report["positions_reconciliation"] = {
                "opening_basis": "provided_positions" if args.opening_positions else "assumed_zero",
                "account_scope": "user_supplied_unverified", "symbol_basis": "broker_symbol",
                "counts": dict(Counter(row.status for row in comparisons)),
                "positions": [asdict(row) for row in comparisons],
            }
    print(json.dumps(coverage_summary(report) if args.coverage_only else report, default=str, indent=2))


if __name__ == "__main__":
    main()

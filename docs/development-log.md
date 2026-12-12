# Development log

Current work is on `phase-2/brokerage-accounting`. The audited development backtest is on `main` at `296df15`. For a new session, use the latest entry on the active branch together with the [product brief](product-brief.md) and [collaboration instructions](../AGENTS.md).

## 2026-12-11 · Paired benchmark risk

- **Delivered.** A combined volatility and benchmark request now shows both annualized volatilities and tracking error on the same 60 Toronto session returns. Each paired return traces to its dates and index observations. Unavailable pairs retain missing valuations and failed account links. [Calculation](../src/portfolio_analytics/volatility.py)
- **Verified.** The full suite passed **256 tests**. In the fictional demo the account had 15.93% annualized volatility, its CAD benchmark had 7.76%, and the annualized spread of their daily return differences was 8.17 percentage points. Tests independently calculate the sample variance with exact fractions, verify zero tracking error for matching returns and test opposite returns. Removing a single interior index level left 58 pairs while preserving the −6 percentage-point period difference. [Tests](../tests/test_benchmark.py) · [Demo](../examples/benchmark_risk_demo.py)
- **Next proposed milestone.** Expose a fictional account's existing performance and risk calculations through one read-only API report, including its scope, dates, sources and gaps. Real benchmark sourcing, authenticated account access and issuer constituents for Portfolio X-Ray remain open.

## 2026-12-11 · Same-period benchmark performance

- **Delivered.** Added local import of a user-chosen CAD total-return series and an exact-date comparison with account time-weighted performance. Each benchmark result records its source, input hash, levels and CSV lines. A missing endpoint, unsupported account return or excluded uninvested interval leaves the difference unavailable. [Calculation](../src/portfolio_analytics/benchmark.py)
- **Verified.** The full suite passed **249 tests**. A fictional account with a CAD 500 closing deposit returned 0% while the index moved from 1,000 to 1,060. The difference was −6 percentage points. Tests cover missing endpoints, estimated account returns, rebased or mixed series labels, invalid levels, duplicate dates and aggregate-only output. [Tests](../tests/test_benchmark.py) · [Demo](../examples/benchmark_demo.py)
- **Next.** Pair the index and the account's 60 Toronto session returns and measure both volatilities and tracking error on the common evidence.

## 2026-12-11 · Trailing account volatility

- **Delivered.** The settled report measures session and annualized volatility from precisely 60 consecutive Toronto close-to-close time-weighted returns. The output records source intervals, session dates, missing valuations and blocked links. [Calculation](../src/portfolio_analytics/volatility.py)
- **Verified.** The full suite passed **231 tests**. Alternating fictional CAD 100 and 101 closes yielded 1.0034% session volatility and 15.93% annualized. The closing CAD 500 deposit was removed from performance. One missing interior close left 58 usable returns. Tests independently check the sample variance and include cash-only weekends, a holiday, mixed-length intervals and a missing weekend flow valuation. [Tests](../tests/test_volatility.py) · [Demo](../examples/volatility_demo.py)
- **Next.** The approved benchmark design uses a local CAD total-return series, comparable period returns and a percentage-point difference, followed by 60-session volatility and tracking error.

## 2026-12-09 · Observed personal-account drawdown

- **Delivered.** The settled-period importer accepts `--drawdown`. The shared risk calculation follows a unit of capital through successive time-weighted returns and measures its percentage fall from its running high. It reports each connected stretch, the worst observed decline with dates, and any break that limits the full-period result. [Calculation](../src/portfolio_analytics/drawdown.py)
- **Decision.** Report the worst observed decline even with partial coverage. A full-period maximum requires a connected chain from the selected start to end. A separately estimated return cannot bridge a break. The calculation measures losses at supported closes, including the endpoints of eligible multi-day intervals.
- **Verified.** The full suite passed **223 tests**. In a fictional CAD account, a withdrawal of 100 at an unchanged price produced a 0% interval return. A missing deposit-day valuation left two observed declines of 10% and 20%. Supplying the dated holdings connected the earlier peak to the later trough and revealed a 27.27% full-period decline. Tests also cover a complete loss, flat performance, missing endpoints, contradictory evidence and aggregate-only output. [Tests](../tests/test_drawdown.py) · [Runnable demo](../examples/drawdown_demo.py)
- **Next.** Agree on the return frequency and observation window for personal-account volatility, then test the annualized figure and its coverage rules against independently calculated examples.

## 2026-12-09 · Performance between supported valuations

- **Delivered.** Added dated returns between successive supported valuations. Each interval exposes its calendar length, source of external flows, dollar gain, return, annualized equivalent and any missing valuation dates. A missing intermediate flow-day value can support a separately labeled estimate. [Calculation](../src/portfolio_analytics/daily_history.py)
- **Verified.** The full suite passed **209 tests**. The public split replay measured **2.9570% over three calendar days** from Friday to Monday. Synthetic tests show a deposit and withdrawal affecting separate intervals, a missing deposit-day close allowing only an estimate, and a contradictory non-flow-day cash statement withholding the interval and full-period results. [Tests](../tests/test_daily_history.py)
- **Next.** Measure observed drawdown from the supported return series and preserve breaks in its coverage.

## 2026-12-09 · Calendar-day account history

- **Delivered.** Added settled CAD values and evidence gaps for every calendar date. The last supported date is independent of the most recent supplied settlement. A row records the selected holdings source, price snapshot IDs, dated FX and the evidence behind each currency's cash. [History](../src/portfolio_analytics/daily_history.py)
- **Verified.** The full suite passed **205 tests**. The offline fictional Apple replay reproduced CAD 653.84 on Friday, August 28, 2020 and CAD 673.18 on Monday, August 31. Both weekend rows carried the missing-close reason. Tests also cover a cash-only weekend, a contradictory broker cash statement, no supported dates and account isolation. [Demo](../examples/public_split_replay.py) · [Tests](../tests/test_daily_history.py)
- **Corrected during review.** The aggregate mode originally counted endpoint holdings alongside status counts for the full calendar. Its dates, security observations and statuses now cover the same period.
- **Next.** Explain the return between supported observations using the actual interval dates and settled external cash flows.

## 2026-12-07 · Verified snapshots in account performance

- **Delivered.** Connected downloaded price revisions directly to the importer. A run can select several snapshots. Agreeing overlaps retain every source line, and conflicting closes require an explicit selection. The calculation consumes the same in-memory bytes that passed verification. [Loader](../src/portfolio_analytics/eodhd.py)
- **Verified.** The full suite passed **197 tests**. A fictional account holding one pre-split Apple share closed August 28, 2020 at CAD 653.84. Four shares closed August 31 at CAD 673.18. Public closes and each date's Bank of Canada USD/CAD observation yielded a **2.9570% CAD period return**. The offline replay reproduced the result with the same price snapshot and FX cache. [Demo](../examples/public_split_replay.py) · [Tests](../tests/test_eodhd.py)
- **Next.** Build dated portfolio history for dashboard and analyst consumption, retaining visible gaps when prices, cash or FX are unavailable.

## 2026-12-07 · Confirmed settled share splits

- **Delivered.** Account-scoped split confirmations now feed the same settled unit calculation used for broker reconciliation, allocation and returns. Reports show the evidence reference, source row, ratio and unit change separately from trades. [Ledger](../src/portfolio_analytics/ledger.py) · [Example confirmation](../tests/fixtures/splits/confirmed.csv)
- **Decision.** Apply whole-unit ratios before effective-day trades. Require review for fractional holdings or entitlements, reported or unknown cash in lieu, and trades unsettled across the effective date. Account and source confirmation are explicit.
- **Verified.** The full suite passed **194 tests**. In the fictional four-for-one demo, CAD 1,800 of securities remained CAD 1,800 with zero external flows and a 0% time-weighted return. Tests cover reverse splits, successive events, opening units, replay, foreign accounts and both return measures. [Tests](../tests/test_splits.py) · [Runnable demo](../examples/split_demo.py)
- **Next.** Bind accounts' reconstructed prices to specific verified download revisions for offline replay and combine coverage across listings.

## 2026-12-07 · Offline brokerage evidence coverage

- **Delivered.** Added an aggregate-only importer mode for a dated checkpoint or the dates required for a linked return. It counts matched quantities, reviewed mappings, available closes, CAD values, currency-specific cash sources and reconciliation outcomes. Account rows, holdings names, amounts and file paths stay out of the summary. [Coverage calculation](../src/portfolio_analytics/valuation_coverage.py)
- **Verified.** The full suite passed **181 tests**. The fictional two-security, three-date account produced six required security-date observations. Removing the close file preserved all six mappings and reduced priced observations to zero. An approved local account check ran offline. The repository contains synthetic examples and omits the private results. [Tests](../tests/test_valuation_coverage.py)
- **Next.** Keep exact public price revisions traceable in valuations, and address changes in share units before deriving returns across corporate actions.

## 2026-12-07 · Public historical price pilot

- **Delivered.** Download one reviewed public EODHD demo listing and date range, archive the response and produce the existing as-traded close CSV. An offline verifier reproduces the CSV from the archived bytes. Identical downloads reuse a snapshot and a changed response gets a new ID. [Importer](../src/portfolio_analytics/eodhd.py)
- **Verified.** The full suite passed **176 tests**. A live request returned four daily bars around Apple's 2020 split. The raw close was USD 499.23 on August 28 and USD 129.04 on August 31, when four new units represented one pre-split unit. Tests cover adjusted-price substitution, malformed responses, concurrent replay, corrections and corruption. [Tests](../tests/test_eodhd.py) · [Provider methodology](https://eodhd.com/help/methodology) · [Issuer split history](https://investor.apple.com/dividend-history/)
- **Scope and next work.** Only the public demo token and supported demo symbols are used. Preserve the distinction between a checked provider price and a checked account quantity. Measure broker comparison coverage offline before requesting personal price coverage.

## 2026-12-07 · Historical valuation from settled holdings

- **Delivered.** The broker-neutral valuation engine uses exact-date closing prices keyed by venue, ticker and currency. The importer can value a single date or reconstruct the dates required for performance. Each holding records its opening units, settled change, price source and source line. [Engine](../src/portfolio_analytics/historical_valuation.py) · [Runnable demo](../examples/historical_valuation_demo.py)
- **Financial decision.** A fully supported reconstructed value may feed returns. A supplied broker reference takes precedence. The report shows each security's quantity and signed CAD value difference, including holdings present on one side only. Cash evidence is separate. An opening-date statement can support later calculated cash by applying reviewed settlements after its cutoff.
- **Verified.** The full suite passed **164 tests**, including 20 new synthetic cases. The fictional deposit-day reconstruction produced CAD 10,600 and a linked four-day return of 1.8575%. Removing one close withheld the linked return and produced a separately labeled 1.8313% Modified Dietz estimate. Tests cover exact listing identity and dates, wrong price basis, dated FX, missing or conflicting cash, broker precedence and offsetting discrepancies. [Integration and input tests](../tests/test_historical_valuation.py)
- **Next.** Validate an independent source of as-traded closes, automate local price ingestion with provenance and check real holdings against a dated broker export locally. The current tests establish the calculation on synthetic data. Personal historical performance, live account linking and corporate-action coverage remain open.

## 2026-12-07 · Time-weighted returns and valuation coverage

- **Delivered.** Added a broker-neutral return calculation and a Scotia CLI workflow that reports which external-flow dates have usable CAD valuations. The report retains source references, dated FX, cash reconciliation and each interval's growth. [Calculation](../src/portfolio_analytics/time_weighted.py) · [Importer integration tests](../tests/test_period_change.py)
- **Financial decision.** Treat same-day external flows as settling at day end. Link the interval growth factors when the flow dates are valued. When an interim valuation is missing, allow a separately labeled Modified Dietz estimate if the endpoints and reviewed flows support it. Cash or quantity discrepancies remain visible and can withhold the estimate.
- **Bug fixed during development.** An early implementation offered a Dietz estimate for an incomplete optional valuation on a date with no external flow. A failing regression test reproduced the issue. The estimate now depends on coverage of actual cash-flow dates, and the CLI lists unused non-flow dates. [Regression and calculation tests](../tests/test_time_weighted.py)
- **Verified.** The full suite passed **144 tests**, up from 125 before this milestone. The four-day fictional account produced a linked **1.8575%** return with the interim valuation supplied. Omitting it produced a separately labeled **1.8313%** estimate and an empty linked-return field. Tests also cover same-day flows, zero invested capital, total loss, missing FX, contradictory evidence and account scope. [Runnable demo](../examples/time_weighted_demo.py)
- **Next.** Build historical valuation coverage for flow dates and validate it against dated broker references. Benchmark comparisons and risk charts will depend on that history.

Reproduce the checks from the repository root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe .\examples\time_weighted_demo.py
```

## Milestone history

| Date | Delivered and verified | Evidence |
| --- | --- | --- |
| 2026-12-01 | Validated price histories for five Canadian-listed ETFs and produced risk and correlation reports. Implemented constrained minimum-variance allocation and monthly walk-forward comparisons with equal weight and trading costs. The 2017–2022 development backtest checkpoint passed 21 tests. | [Backtest checkpoint](https://github.com/OwenSinclair21/portfolio-risk-analytics/commit/296df15) · [Backtest tests](../tests/test_backtest.py) |
| 2026-12-05 | Normalized Scotia transactions into an owner-, broker- and account-scoped ledger. File replay is idempotent, ambiguous fills require explicit review, and dated quantity reconciliation includes securities present on only one side. Traced distribution and tax postings by holding and currency. | [Accounting checkpoint](https://github.com/OwenSinclair21/portfolio-risk-analytics/commit/922301a) · [Distribution tests](../tests/test_distributions.py) |
| 2026-12-06 | Added an offline, revision-aware Bank of Canada USD/CAD cache and dated CAD valuation. A reported CAD holding keeps its native value, including when it was originally purchased in USD. Missing cash and missing exact-date FX produce explicit gaps. The valuation checkpoint passed 71 tests. | [FX tests](../tests/test_fx.py) · [Valuation checkpoint](https://github.com/OwenSinclair21/portfolio-risk-analytics/commit/407d460) |
| 2026-12-06 | Separated statement-reported cash from ledger reconstruction and exposed two allocation denominators. In a synthetic CAD 10,000 account, a CAD 1,800 holding represented 18% of the account and 20% of invested securities. The allocation checkpoint passed 93 tests. | [Allocation checkpoint](https://github.com/OwenSinclair21/portfolio-risk-analytics/commit/cb047a9) · [Allocation tests](../tests/test_allocation.py) |
| 2026-12-06 | Calculated period gain after reviewed external flows, with native-currency cash reconciliation. A synthetic CAD 490 change with CAD 300 net funding produced CAD 190 of gain. This checkpoint passed 108 tests. | [Period-change checkpoint](https://github.com/OwenSinclair21/portfolio-risk-analytics/commit/46a9353) · [Period tests](../tests/test_period_change.py) |
| 2026-12-06 | Implemented dated money-weighted return and a separately labeled 365-day annualized equivalent. The four-day fictional demo produced 1.83% and 423.88% respectively. Tests cover missing evidence and cash-flow schedules where a unique rate cannot be established. This checkpoint passed 125 tests. | [Return checkpoint](https://github.com/OwenSinclair21/portfolio-risk-analytics/commit/8c88431) · [Money-weighted tests](../tests/test_money_weighted.py) |

## Open work

- Establish dated valuation and cash coverage for historical performance. Verify broker-specific events such as fees, reinvestments and corporate actions when representative evidence is available.
- Complete benchmark and portfolio risk comparisons for the personal dashboard. Evaluate the frozen allocation rules on the January 2023 onward holdout before drawing out-of-sample conclusions.
- The local dashboard, ETF constituent ingestion, nested exposure paths, AI tools and hosted multi-user controls are on the [roadmap](product-brief.md#planned-architecture-and-roadmap). Broker-neutral in-memory accounting is implemented. Additional broker adapters and hosted authorization are future work.

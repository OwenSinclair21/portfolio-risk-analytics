# Portfolio Intelligence Platform

Build a read-only investment analytics platform on the existing Python project, starting with a personal Scotia iTRADE TFSA. Help investors understand what they own, how their investments performed, where risk is concentrated, and how hypothetical allocations would change historical outcomes.

For the latest tested milestone, supporting evidence and open work, read the [development log](development-log.md). The feature branch carries the active development history.

## Working today

- Validated Toronto trading sessions and adjusted ETF prices, daily returns, and offline asset, covariance, and correlation reports.
- Equal-weight and constrained minimum-variance allocation, monthly walk-forward backtests, trading costs, volatility, drawdown, and performance reports. The development evaluation covers 2017–2022. January 2023 onward is reserved for holdout evaluation. Commit `296df15` is the audited 21-test baseline.
- The Scotia importer normalizes transactions and reconciles quantities against dated holdings exports. It also compares reconstructed settled cash against a dated user observation in each supplied currency. The TFSA holdings comparison and CAD observation matched. USD ending cash is unverified. See [import discovery](scotia-itrade-import-discovery.md) for the field map and reconciliation method.

- Imports use one in-memory ledger per owner, broker and account. The Scotia adapter translates its CSV fields into normalized transactions. The shared ledger retains source rows for ambiguous fills and withholds derived balances until review. A future broker adapter can use the same accounting tests.
- Settled cash reports explain each currency's movement by activity and show net deposits after withdrawals. Reconstructed balances use an explicit opening amount. Cost-basis calculations remain planned.
- Trade settlement reports trace each reviewed buy or sell to its source row. They measure same-currency differences and cross-currency implied conversion rates. Commissions and FX markups remain unverified.
- Distribution reports show posted distribution and tax cash by holding and currency, with source rows for candidate pairs, ambiguous groups, and unpaired activity. A shared local market-data cache supports dated Bank of Canada USD/CAD observations, revisions, and offline lookup.
- Dated CAD valuation combines the positions export's reported market values with calculated settled cash. It preserves native denominations and distinguishes the subtotal of valued items from a calculated account total. Quantity differences, missing balances or prices, missing required FX, and conflicting same-date cash evidence are visible in the report.
- A local transcription of statement cash can support the dated account snapshot even when an opening cash balance is unknown. Each currency records its source and its independent reconciliation result. Owner, broker, account and date must match the report.
- Holding allocation reports expose whole-account percentages by default and invested-securities percentages alongside them. Both use the same dated CAD valuation. A missing cash balance can leave whole-account weights unavailable while invested-securities weights are available for reconciled, fully valued holdings.
- A two-date report calculates CAD investment gain or loss after external deposits and withdrawals. It uses settled account snapshots, source rows and exact-date FX for external flows. It shows cash discrepancies and withholds earnings when evidence is incomplete or inconsistent.
- Money-weighted returns use the same reconciled period and dated external flows. Both the selected-period percentage and its 365-day annualized equivalent are displayed, including for short periods. The report explains missing inputs and cases where a unique rate cannot be established.
- Time-weighted returns link reconciled intervals under the end-of-settlement-day flow convention. The report shows valuation coverage by date. Missing interim flow-day valuations can support a separately labeled Modified Dietz estimate when endpoint values and reviewed flows are complete and consistent.
- Historical valuation can reconstruct a selected close or the dates required for a return from reviewed settled units, dated as-traded prices and currency-specific cash. A supplied broker holdings reference takes precedence and exposes per-security differences. A missing input is reported with the affected date. [Runnable example](../examples/historical_valuation_demo.py)

- A public EODHD pilot downloads daily as-traded equity closes for selected US demo listings, preserves revisions locally and verifies the normalized CSV offline. Personal symbol lookups and production price licensing are pending.
- Offline coverage reports can count holdings checks, exact-date price coverage and cash evidence by currency without printing account records.
- A confirmed whole-unit split or reverse split updates settled positions before effective-day trades and flows through reconciliation, valuation and returns. Fractions, cash in lieu and crossing unsettled trades require review. [Synthetic demo](../examples/split_demo.py)
- Valuations can consume several verified public price snapshots offline. Every covered holding links its price to the snapshot ID and row. Conflicting revisions require selection. [Public-data replay with a fictional account](../examples/public_split_replay.py)

- The daily CAD account history covers every calendar date in a selected period. It reports each day's evidence, explicit valuation gaps and the last supported date. Aggregate mode counts coverage across that same calendar. [Calculation](../src/portfolio_analytics/daily_history.py)

- The performance history measures returns over actual supported intervals. End-of-day deposits and withdrawals use the same linked-return calculation as the period report. Missing flow-day valuations and contradictory intermediate evidence are visible.
- Personal-account risk reporting measures drawdown at supported closes. It identifies the worst observed decline and its peak and trough dates across covered stretches. The selected period has a maximum only when its returns connect both endpoints. [Fictional replay](../examples/drawdown_demo.py)
- Trailing CAD volatility uses 60 consecutive Toronto session returns adjusted for external flows and discloses gaps. [Volatility replay](../examples/volatility_demo.py)
- A local CAD total-return benchmark can be compared with the account over exact selected endpoints. The result exposes the two percentages, their difference in percentage points, missing dates and source rows. [Comparison replay](../examples/benchmark_demo.py)
- The backend also compares account and benchmark volatility and measures tracking error from 60 paired Toronto session returns. The report explains any gaps in the paired sample independently of the selected-period comparison. [Risk replay](../examples/benchmark_risk_demo.py)

## Portfolio X-Ray

The main differentiator is company, sector, and country exposure across direct holdings and nested ETFs. Resolve securities to stable identifiers and source dated constituent snapshots from issuers where coverage and licensing permit. Multiply the portfolio weight by each constituent weight along a path, then sum contributions by underlying company. A 20% portfolio allocation through a fund that holds 50% in a second fund with 10% in a company contributes 1 percentage point to that company. Preserve each path, its component weights, source dates, and unresolved exposure. Detect cycles and count each allocation once.

Roll up by a consistent sector taxonomy and specify the country basis, such as company domicile. Listing venue and revenue geography answer different questions. Compute weighted ETF overlap as `sum(min(weight_A[i], weight_B[i]))` across resolved underlying securities using each fund's original weight basis. Show the shared holdings behind the score and disclose missing coverage. Keep unresolved weight visible.

## Planned architecture and roadmap

Keep broker adapters, accounting, market and constituent data, and deterministic analytics in separate Python modules. Reuse the optimizer and backtester. The proposed web stack is FastAPI, PostgreSQL, and React with TypeScript. Both the dashboard and the eventual AI analyst should consume the same validated calculations and receive structured results with dates, sources, assumptions, and coverage.

The intended account experience is one initial read-only link with automatic daily updates and reauthorization when required. CSV import is the current entry point and can later supply older history. Test a provider's TFSA transaction history, cash by currency, corrections and refresh reliability against the same ledger before adopting it. Expose separate dates for account activity, prices, FX and issuer holdings so both the dashboard and the analyst can describe data freshness. Live brokerage sync and equity-price coverage for personal accounts are planned.

1. **Brokerage accounting.** Validate overlapping exports and opening balances against dated statements. Reconcile positions and CAD/USD cash, then add proven support for FX legs, fees, reinvestments, and corporate actions.
2. **Personal dashboard.** Surface the backend's holdings, CAD valuations, allocations, dollar gains, money-weighted and time-weighted returns, and valuation coverage. Add risk, attribution and benchmarks as the history supports them.
3. **Portfolio X-Ray.** Normalize dated fund constituents, test nested paths and unresolved weights, and build exposure drill-downs and the weighted overlap explorer.
4. **Optimization.** Expose the existing calculations for scenario comparisons with clear historical assumptions and transaction costs. Keep hypothetical results distinct from actual account performance.
5. **AI analyst.** Let the model select read-only tools and explain validated results. Evaluate tool selection and grounding, show data gaps and freshness, and keep the dashboard usable independently. Treat imported content as data and keep trade execution outside the product scope.
6. **Secure deployment.** Add managed authentication, private uploads, account isolation, and data deletion before external users supply records. Expand to more brokerages through separate adapters after the single-user workflow is reliable.

### Planning outlook, December 2026

Assuming three focused build-and-review sessions per week, the estimated cumulative windows from the December 6–7 planning session are as follows. Each window describes a first usable version.

| Stage | Estimated window | Main dependency |
| --- | --- | --- |
| Brokerage accounting | Already runnable, with an initial evidence review through week 2 | Dated balances and representative activity samples |
| Local personal dashboard | Weeks 3–6 | Tested performance and risk data consumed through the API |
| Portfolio X-Ray | Weeks 7–11 | Dated issuer holdings, security identifiers and nested fund coverage |
| Optimization scenarios | Weeks 9–14 | Holdout evaluation and comparable scenario inputs |
| Read-only AI analyst | Weeks 11–18 | Stable calculation outputs, provenance and grounding evaluations |
| Secure private multi-user pilot | Weeks 14–24 | Authentication, isolation, upload handling and deletion verification |

The later stages can overlap. Revisit the estimates when issuer coverage, evidence availability or the development cadence changes.

The supplied mockups illustrate the visual direction and example interactions. Use navy navigation, light content areas, green and teal accents, charts, and expandable contribution paths. Their figures are illustrative and the layouts are flexible. Keep actual brokerage records outside Git and use synthetic tests.

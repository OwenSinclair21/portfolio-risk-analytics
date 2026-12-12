# Portfolio Optimization & Investment Risk Analytics

A Python project for comparing portfolio allocation strategies across
Canadian-listed ETFs using historical market data.

See the [Portfolio Intelligence Platform product brief](docs/product-brief.md)
for the current capabilities, architecture, and roadmap. The
[development log](docs/development-log.md) records shipped milestones,
technical decisions, test results, and open work. The
[collaboration instructions](AGENTS.md) explain how these records are maintained.

## Implemented

- Validate an adjusted-price table against expected trading sessions.
- Detect duplicate dates, missing observations, and invalid prices.
- Calculate daily simple returns and verify compounding against known examples.

## Run locally on Windows

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -v
```

## Preview a local Scotia iTRADE export

```powershell
.\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import "C:\path\to\transaction_history.csv"
```

The command reads the export locally and prints net traded units and reported
settled cash movements. Cash balances are unverified without statement data.
Use `--as-of YYYY-MM-DD` for an inclusive cutoff or `--settled-positions` to
group units by settlement date. With multiple exports, supply files from one
account. Exact file replays are skipped during the run. Potential overlaps
require review before the CLI prints totals. Keep real exports outside the repo.

### Review overlapping account exports

Run the importer on two synthetic exports from a single account:

```powershell
.\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import .\tests\fixtures\overlap\earlier.csv .\tests\fixtures\overlap\later.csv --owner sample --account tfsa
```

The example reports three source rows for the same two-unit buy. It prints the
structured review to standard error and exits with code 2. Each occurrence has
a filename, file digest and CSV line. An exact file replay is skipped within one
ledger. Different fills can have the same price, quantity, and settlement amount.
Unresolved groups block cash and position calculations.

In this synthetic example, the two rows in the earlier export are genuine fills.
The row in the later export repeats one of them. Apply that review for this run:

```powershell
.\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import .\tests\fixtures\overlap\earlier.csv .\tests\fixtures\overlap\later.csv --owner sample --account tfsa --keep-row earlier.csv:3 --keep-row earlier.csv:4 --exclude-row later.csv:2 --opening-cash CAD=0
```

This counts four units and CAD 961 in ending cash. The result lists every
reviewed source row, including the excluded one. For saved commands use
`DIGEST:LINE` from the review output to bind a decision to specific file
contents. Each new run starts with a fresh ledger.

The broker adapter reads the export and the shared ledger calculates positions
and settled cash. The caller assigns the local owner and account labels because
the Scotia CSV does not identify the account. Hosted authorization will need to
establish ownership before calling this backend.

### Compare holdings against an account-details export

Add `--positions-reference "C:\path\to\positions.csv"` and pass the reference's
inclusive `--as-of YYYY-MM-DD`. Specify `--trade-date-positions` for executed
positions or `--settled-positions` for settled positions. Pass
`--opening-positions "C:\path\to\opening.csv"` for quantities immediately
before the imported history, or `--assume-zero-opening` for an exploratory run.
Both positions files require unique `Symbol` and `Quantity` columns and one row
per symbol. Use exports for the same account and subaccounts.

The comparison reports calculated minus reference units and flags missing
symbols on either side. Cash appears separately and needs dated cash
statements for verification. The comparison reads files locally and prints
results to the terminal.

### Compare cash with a dated account observation

For example, with synthetic balances:

```powershell
.\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import "C:\path\to\transaction_history.csv" --as-of 2024-01-11 --opening-cash CAD=0 --observed-cash CAD=806.00 --observed-on 2024-01-12
```

The importer adds settled movements through the inclusive cutoff to the
supplied opening cash. The observation reports calculated minus observed cash
and shows both dates. Repeat the cash options for USD when you have USD data.
A missing opening balance leaves that currency's difference unknown.

### What changed the cash balance?

For each posting currency, `settled_cash` includes `movement_by_activity`.
It sums the signed settlement amounts for each activity through the cutoff,
using the rows retained after overlap review. For example, the synthetic
review above yields a CAD 1,000 deposit, CAD 40 spent on buys, and a CAD 1
distribution. These postings explain CAD 961 of net cash movement.

`net_deposits` is the subtotal of deposits plus signed withdrawals. Adding
it to the activity breakdown would count those flows twice. A sale contributes
its full settlement proceeds to cash. Measuring its profit also requires the
cost of the units sold. A currency with no settled postings has an empty
breakdown and a null movement total. Offsetting postings can produce a known
zero movement.

### How did each trade settle?

Add `--trade-settlements` to the importer command. The report includes buys
and sells settled on or before `--as-of`, using the same reviewed rows as the
cash ledger. Each trade links back to a source filename, file digest, and CSV line.

```powershell
$report = .\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import "$env:USERPROFILE\Downloads\transaction_history.csv" --account tfsa --as-of 2026-12-02 --trade-settlements | ConvertFrom-Json
$report.trade_settlements | Select-Object exact_same_currency, different_same_currency, cross_currency
$report.trade_settlements.trades | Where-Object { $_.price_currency -ne $_.settlement_currency } | Select-Object -First 1 | Format-List
```

The signed principal is `-quantity × unit price` in the price currency. For a
same-currency trade, the report subtracts this principal from the signed cash
posting and preserves fractional cents. A negative difference means a larger
debit on a buy or a smaller credit on a sale. A difference alone does not
identify its cause.

For a cross-currency trade, divide the signed settlement by the signed
principal. For example, buying two units at USD 50 and settling for −CAD 135
implies 1.35 CAD per USD. Only the reported CAD debit enters the cash ledger.
The ratio includes any embedded costs. Verifying individual fees or an FX
markup requires additional evidence.

### What cash distributions did each holding pay?

Use the distribution report for a single account through an inclusive
settlement date. The table includes holdings with income activity during
the imported history, including positions subsequently sold.

```powershell
$report = .\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import "$env:USERPROFILE\Downloads\transaction_history.csv" --account tfsa --as-of 2026-12-02 --distributions | ConvertFrom-Json
$report.distributions | Format-Table symbol, posting_currency, distribution_cash, tax_cash, posted_net_cash
$report.distributions.days | Where-Object association -eq 'candidate_pair' | Select-Object -First 1 | ConvertTo-Json -Depth 5
```

The ledger sums signed cash postings by reported symbol and posting currency.
A synthetic distribution of CAD 8.50 and a tax debit of CAD 1.25 on that
symbol produce CAD 7.25 of net posted cash. Each activity keeps its original
file, line, amount and dates. The totals are available even when the
relationship between individual payments is uncertain.

On a given settlement date, exactly one distribution and one tax posting
for the same identified holding and currency form a `candidate_pair`.
Multiple possible links are `ambiguous`. Other groups are marked
`distribution_only`, `unmatched_tax`, or `missing_symbol`. A missing
symbol appears as null. Zero tax cash indicates zero in the included tax
postings. These figures describe posted cash and do not establish a tax
classification or withholding rate.

## Historical USD/CAD market data

Backfill a range, then look up a valuation date offline from the repository root.

```powershell
.\.venv\Scripts\python.exe -m portfolio_analytics.fx sync --start 2026-01-01 --end 2026-12-04
.\.venv\Scripts\python.exe -m portfolio_analytics.fx show 2026-12-02
```

To update one publication day, run `sync --start YYYY-MM-DD`. Both endpoints
of a range are inclusive. The local SQLite store under `data/fx/` contains
public rates and retrieval timestamps. Repeating a range skips unchanged rates
and preserves earlier revisions if the provider changes a value. Lookup uses
the latest stored revision for the exact date. A weekend or missing observation
returns an explicit missing result. This series supports retrospective daily
valuations. Historical simulations would also need a publication-time policy.
Rates are indicative business-day averages in CAD per USD.
[Bank of Canada daily exchange rates](https://www.bankofcanada.ca/rates/exchange/daily-exchange-rates/)

### Value a settled holdings snapshot in CAD

Supply a positions-only export for the same account and date as the settled
ledger cutoff. Scotia's positions CSV has no date or account field. The caller
supplies both. The following example assumes zero opening units and CAD cash
immediately before the imported history.

```powershell
$positions = "C:\path\to\dated-positions.csv"
$trades = "C:\path\to\transaction_history.csv"
.\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import $trades --account tfsa --as-of 2024-01-08 --settled-positions --positions-reference $positions --assume-zero-opening --opening-cash CAD=0 --valuation
```

The `valuation` section uses each row's `Market value ($)` in its reported
`Currency`. The amount already covers the whole position. A USD 80 market
value at a synthetic rate of 1.25 contributes CAD 100. A CAD 75 market value
contributes CAD 75 even if that security was purchased in USD. Each holding
retains the reference line and native amount. The report includes the exact
rate and its retrieval timestamp whenever conversion is needed. Arithmetic
retains decimal precision through aggregation. Only public FX rates are cached.

`reported_holdings_cad` sums the reported positions when all can be valued.
`valued_items_subtotal_cad` adds up the available converted holdings and
calculated cash. Inspect `issues` before using this subtotal.
`calculated_account_value_cad` requires matched quantities, a market value for
each holding, known CAD and USD calculated balances, and an exact-date rate for
any nonzero USD amount. A same-date cash discrepancy also withholds the total.
A calculated value retains each currency's statement-verification status.
Use `--opening-cash USD=0` only when zero is established at the opening date.
Comparing this snapshot with deposits alone does not measure investment return.

### Compare statement cash with reconstructed cash

Copy the settled balances from one dated statement into a private CSV outside
the repository. Use the same owner and account labels as the import. The
synthetic [cash reference](tests/fixtures/statement/cash.csv) shows the six
columns. Include a zero only when the statement explicitly reports zero.
Omit a currency when its balance is unknown. The importer checks every row's
owner, broker, account and date before using the amounts.

```powershell
$sample = '.\tests\fixtures\statement'
$r = .\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import "$sample\transactions.csv" --owner demo --account tfsa --as-of 2024-01-08 --cash-statement "$sample\cash.csv" --opening-cash CAD=0 --positions-reference "$sample\positions.csv" --assume-zero-opening --settled-positions --valuation | ConvertFrom-Json
$r.settled_cash.USD
$r.valuation.account_snapshot
```

Here the statement supplies USD 0 and the USD opening balance is unknown.
The dated account snapshot totals CAD 10,000. USD reconciliation reads
`statement_only`, with a null calculated USD ending and a null difference.
For a cash-only comparison, the transaction file, account labels, cutoff and
`--cash-statement` are sufficient. Supply known opening cash to calculate differences.

The snapshot uses statement cash wherever supplied and calculated cash for
other currencies. Each cash line identifies its source. The importer records
the local transcription's filename and row numbers for that run. It compares
the original ledger ending against the statement in the native currency,
including any difference. A statement mismatch withholds the calculated
account total and leaves the statement amount available for the snapshot.
Both totals require matched quantities, valued holdings, sufficient cash
coverage and consistent same-day observations for the amounts they use.

### See both holding allocation measures

Use `--allocation` on a dated, settled holdings comparison. It includes the
valuation and reuses its CAD amounts, FX observation and cash sources.

```powershell
$sample = '.\tests\fixtures\statement'
$r = .\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import "$sample\transactions.csv" --owner demo --account tfsa --as-of 2024-01-08 --cash-statement "$sample\cash.csv" --opening-cash CAD=0 --positions-reference "$sample\positions.csv" --assume-zero-opening --settled-positions --allocation | ConvertFrom-Json
$r.allocation.holdings | Format-Table symbol, value_cad, whole_account_pct, invested_securities_pct
$r.allocation.denominators | ConvertTo-Json -Depth 3
```

The synthetic FUND-A holding is worth CAD 1,800. Divide by CAD 10,000,
including cash, and its **whole-account weight is 18%**. Divide by CAD 9,000
in securities and its **invested-securities weight is 20%**. The default
meaning of portfolio percentage is whole-account weight. Each measure
returns a percentage on the 0–100 scale for a long-only, unleveraged account.
Signed balances retain their signs, so borrowing can produce a negative cash
weight. Cash has only a whole-account percentage.

The report gives the CAD denominator and any coverage issues for each measure.
A missing cash balance leaves the whole-account percentage blank. Complete
securities weights are still available. Missing holding values, FX needed to
value holdings, or a quantity mismatch withhold both sets of weights.
A zero or negative denominator makes its own percentage unavailable.
The backend uses full decimal amounts and leaves rounding to the display.

### How much of the account's change came from investing?

Compare two end-of-day snapshots of the same account. Each snapshot uses its
own settled positions export and the existing valuation and cash-source rules.
Supply transaction exports covering the whole period. The opening units and
cash options still refer to the instant before the **first imported activity**.
`--start-positions` supplies the dated market values at the **start of the
measurement period**, which can be much later. A period-start statement supplies
cash evidence at that date only.

```powershell
$first = '.\tests\fixtures\statement'
$last = '.\tests\fixtures\period'
$r = .\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import `
  "$first\transactions.csv" "$last\activity.csv" --owner demo --account tfsa `
  --assume-zero-opening --settled-positions --opening-cash CAD=0 `
  --period-start 2024-01-08 --start-positions "$first\positions.csv" --start-cash-statement "$first\cash.csv" `
  --as-of 2024-01-12 --positions-reference "$last\positions.csv" --cash-statement "$last\cash.csv" | ConvertFrom-Json
$r.period_change | Select-Object account_value_change_cad, net_external_flow_cad, investment_gain_loss_cad, status
$r.period_change.external_flows | Format-Table settlement_date, type, currency, amount, amount_cad
```

In the synthetic example the account rises from CAD 10,000 to CAD 10,490.
A CAD 500 deposit and CAD 200 withdrawal add CAD 300 net. The remaining
CAD 190 consists of CAD 180 of security gains and CAD 10 of distributions
after withholding. Sale proceeds move value from securities into cash.
Adding those proceeds to earnings would count the sale twice.

The report subtracts signed net external cash flow from the account's dollar
change. It includes settlements **after** the opening cutoff and **through**
the closing cutoff. Each flow identifies the reviewed ledger row. USD flows
use the cached CAD-per-USD observation for their settlement date. Changes in
the CAD value of USD assets held across the period remain in the dollar result.

If a snapshot or a required flow rate is missing, the report keeps the
available dollar amounts and lists the gaps. For each native currency it also
checks opening cash plus all settled postings against closing cash. When that
check or a statement reconciliation disagrees, the arithmetic residual can
remain visible while `investment_gain_loss_cad` is null. The result assumes
the supplied exports contain all activity, including external flows. A cash
check using two calculated balances draws on the same ledger. Independently
dated statements provide stronger evidence about missing activity.

### What percentage did the money I invested earn?

Run the **fictional demo account** from the repository root. It uses the same
January 8–12 fixtures as the dollar-change example above.

```powershell
.\.venv\Scripts\python.exe .\examples\money_weighted_demo.py
```

The demo earned **CAD 190**, a **1.83% money-weighted return over four
days**. The opening CAD 10,000 participated for all four days. The CAD 500
deposit on January 9 participated for three. The CAD 200 withdrawal settled
at the end of January 12. Applying the fitted growth rate to those dated
amounts reproduces the CAD 10,490 closing value.

The **423.88% annualized equivalent** is what compounding that same pace
over 365 days would imply. The report displays both percentages at every
horizon where it can calculate a rate. Only four days were observed here.

For your own data add `--money-weighted-return` to the two-snapshot importer
command above. The `money_weighted_return` section uses the same reconciled
account and the same reviewed CAD cash flows. Deposits and the opening value
are investor outlays. Withdrawals and the closing value are proceeds. Flows
on one date are combined, including a flow on the closing date.

The engine solves for the positive daily growth factor that makes the dated
net present value zero. It compounds that factor over the selected calendar
days for `period_return_pct` and over 365 days for `annualized_equivalent_pct`.
`cash_flow_span_days` shows the time between the first and last nonzero net
flows. If the selected dates extend beyond that span, the period percentage
expresses the fitted rate over that longer interval. The annual convention
follows the dated IRR equation used by Excel. [Microsoft XIRR reference](https://support.microsoft.com/en-us/excel/functions/xirr-function)

Incomplete valuations and unresolved reconciliation issues carry through from
the dollar report. Some cash-flow schedules admit several rates or no finite
rate at all. When the engine cannot establish one unique investment rate,
both percentages are null and the report gives the reason. A complete loss
with no proceeds still appears in the dollar report.

### How did the portfolio perform between deposits and withdrawals?

Run the **fictional demo account** with the January 9 valuation omitted and
then supplied. The command prints both cases.

```powershell
.\.venv\Scripts\python.exe .\examples\time_weighted_demo.py
```

The account starts with CAD 10,000. On January 9 it closes at CAD 10,600
after a CAD 500 deposit. Under the end-of-settlement-day convention,
`(10,600 − 500) / 10,000` gives the first growth factor, 1.01. The account
closes January 12 at CAD 10,490 after a CAD 200 withdrawal. The second
growth factor is `(10,490 + 200) / 10,600`. Multiplying the two factors
gives a **1.8575% four-day time-weighted return**. The report shows the
365-day annualized equivalent separately. Intraday flow timing is unknown.

Add `--time-weighted-return` to the importer command for a two-date period.
Repeat `--interim-positions YYYY-MM-DD PATH` for intervening external-flow
dates. A same-date `--interim-cash-statement YYYY-MM-DD PATH` can supply cash
evidence. Holdings and cash use the same account checks, settlement cutoff
and dated FX as the endpoint valuations. Same-day flows share a valuation.
A flow on the closing date uses the closing snapshot. Supplied non-flow dates
appear under `unused_nonflow_dates`.

The report lists valuation coverage by date. Missing or unusable flow-day
values leave the linked percentage blank. With complete endpoints and
reviewed flows, the separate `modified_dietz_estimate` divides the period
gain by opening capital plus each signed external flow weighted by the
fraction of days remaining. In the demo the deposit has a 3/4 weight and the
closing withdrawal has zero weight. The resulting estimate is
`190 / (10,000 + 500 × 3/4)`, or **1.8313%**. The estimate requires positive
weighted capital. Reconciliation discrepancies or missing endpoint or flow
amounts keep the estimate unavailable. The source describes the valuation
and geometric linking method. [GIPS calculation methodology](https://www.gipsstandards.org/wp-content/uploads/2021/03/calculation_methodology_gs_2011.pdf)

### Reconstruct a missing valuation from closing prices

Run the **fictional demo account** from the repository root.

```powershell
.\.venv\Scripts\python.exe .\examples\historical_valuation_demo.py
```

On January 9 the ledger holds 10 FUND-A units at CAD 185 and 40 FUND-B units
at CAD 181.25. That gives CAD 9,100 in securities. Settled cash adds CAD 1,500,
including that day's deposit. The USD balance rolls forward from a dated zero
balance. The CAD 10,600 reconstruction supports the four-day linked return of
1.8575%. The demo reruns with a broker checkpoint and then with a missing close.

For a local account, add both options to the settled importer command.

| Option | CSV columns | Meaning |
| --- | --- | --- |
| `--security-map PATH` | `broker,broker_symbol,venue,ticker,currency` | One reviewed listing per broker symbol for the period. The Scotia broker key is `scotia_itrade`. Split the period if the mapping changes. |
| `--historical-closes PATH` | `date,venue,ticker,currency,close,price_basis,source` | One positive, as-traded closing price per listing and trading date. Use `YYYY-MM-DD`, `as_traded_close`, and the provider or source reference. |

The [synthetic mapping](tests/fixtures/period/security-map.csv) and [synthetic closes](tests/fixtures/period/closes.csv)
show both layouts. These are local inputs for this milestone. Verify a provider's
price-adjustment convention before using its data. The development backtest uses
dividend-adjusted prices. The account ledger already includes posted distributions
and requires actual prices and the share units applicable on each date.

Use `--as-of` for a single day, or add `--period-start` and `--time-weighted-return`
to reconstruct the endpoints and intermediate deposit or withdrawal dates. Supply
settled activity covering the requested interval and a known opening position basis.
Keep personal files outside Git. A supplied positions reference remains primary.
The report compares quantities and CAD security values by symbol and shows the
signed difference (reconstruction minus broker). The two valuations share cash
inputs, so the independent comparison covers securities. A partial or contradictory
broker reference stays visible for review.

Each cash currency needs its own evidence. In historical mode an opening-date
cash statement can establish a currency balance when the earlier opening amount
is unknown. Only later settlements contribute to its roll-forward. The report
records the statement date, line and subsequent movement. Required USD values
use the exact valuation date's local FX observation. An absent close on a weekend,
an unknown listing or a missing balance leaves the affected value unavailable.

### Reconcile a confirmed share split

```powershell
.\.venv\Scripts\python.exe .\examples\split_demo.py
```

In the fictional account, 10 shares at CAD 180 become 40 shares at CAD 45.
Both positions are worth CAD 1,800. The split changes units at the start of
the effective date. It produces zero external cash flow and zero gain by itself.

Supply a private `--confirmed-splits PATH` file alongside the settled holdings
inputs when account and issuer evidence establish a split. Use the first date
on which the new units trade and the broker's symbol. The opening quantities
must precede the supplied confirmations and trades. The report identifies the
source row, new-to-old ratio, units before and after, and the separate changes
from trades and splits. A fractional entitlement, reported or unknown cash in
lieu, or an execution before the split that settles on or after its effective
date returns `review_required`. The importer does not infer splits from prices.
[Synthetic confirmation layout](tests/fixtures/splits/confirmed.csv)

### Check coverage without printing account records

To inspect an account offline, add `--coverage-only` to a settled valuation or
time-weighted return command. It prints counts and cash evidence categories. A
held security on three required dates counts as three observations. A mapping
alone can be supplied to measure how many observations still need a close.
Omitting both market inputs still checks quantities against a supplied broker
reference. The summary's FX counts cover USD amounts already identified.

Try the fictional closing-date check with no price inputs.

```powershell
.\.venv\Scripts\python.exe -m portfolio_analytics.scotia_import .\tests\fixtures\statement\transactions.csv .\tests\fixtures\period\activity.csv --as-of 2024-01-12 --positions-reference .\tests\fixtures\period\positions.csv --settled-positions --assume-zero-opening --coverage-only
```

### Public demo price snapshots

From the repository root, fetch the four available daily bars around Apple's 2020 split.

```powershell
$snapshot = .\.venv\Scripts\python.exe -m portfolio_analytics.eodhd sync AAPL.US --start 2020-08-27 --end 2020-09-01 | ConvertFrom-Json
Import-Csv $snapshot.closes_path | Format-Table date,ticker,currency,close
.\.venv\Scripts\python.exe -m portfolio_analytics.eodhd verify (Split-Path $snapshot.closes_path)
```

The downloader uses the public demo token. The response, dated request and normalized
prices stay under the ignored `data/prices/` directory. You can pass the verified
CSV to `--historical-closes`. Each snapshot describes the bars returned. Check
each required valuation date before calculating a return. The provider's raw
daily close uses the share units traded on that date. [EODHD methodology](https://eodhd.com/help/methodology)

### Replay public prices in a fictional account

```powershell
.\.venv\Scripts\python.exe .\examples\public_split_replay.py --download-public
```

This uses fictional account activity, Apple's confirmed split date, public demo
closing prices and a separate Bank of Canada observation for each required USD
valuation. To repeat offline, use `--snapshot PATH` on the example in place of
`--download-public` and keep the local FX cache. The importer accepts repeated
`--price-snapshot DIR` arguments alongside a reviewed security map. It verifies
the downloaded bytes and normalized closes, records each snapshot ID and row,
and rejects conflicting prices for a listing and date. FX uses the latest local
revision for its observation date and reports its retrieval time.

### Daily account values and evidence gaps

Add `--daily-history` to a settled period report. Each calendar date has a CAD
value or a gap with its cause. A dated broker holdings reference takes precedence
for its day. Each row identifies the holdings source, the evidence for CAD and
USD cash, and any exchange rate or price snapshots used. The last supported
valuation date and the latest supplied settlement date are separate fields.
A cash-only CAD account can have a supported weekend value. An account holding
an ETF needs that date's close. The public split replay above demonstrates a
Friday and Monday with two weekend gaps.

Combine `--daily-history` with `--coverage-only` for counts across all requested
dates. Amounts, dates, account identifiers and symbols stay out of this output.

Use `--performance-history` to add returns from each supported value to the
next. Each interval carries both dates, elapsed calendar days, dated external
flows, evidence gaps and the period and annualized percentages. In the fictional
split replay the 2.9570% return spans Friday to Monday. A missing close on a
deposit or withdrawal date leaves the linked interval percentage blank. A
separate Modified Dietz estimate can use complete endpoints and flows. Conflicting
intermediate evidence withholds the affected return and estimate.

### Observed account drawdown

Add `--drawdown` to the same settled period command. It includes the performance
history and tracks how far one unit of invested capital fell from its highest
observed level. Each supported interval grows that unit by `1 + return_pct / 100`.
A withdrawal at an unchanged price can lower your balance while leaving that unit
unchanged.

Run the fictional case from the repository root:

```powershell
.\.venv\Scripts\python.exe .\examples\drawdown_demo.py
```

The largest observed decline is 20% from January 15 to 16. January 12 had a
deposit and no valuation, so the January 9 peak cannot be linked to January 16.
The demo runs a second time with fictional January 12 holdings. That evidence
connects the two stretches and reveals a 27.27% decline from January 9 to 16.

In the JSON report, `worst_observed` identifies the deepest decline within any
supported stretch. Percentages are signed. A stretch with no decline reports
zero and has no peak/trough pair. Exact ties retain the earliest occurrence.
`full_period_max_drawdown_pct` requires a connected chain spanning both requested
endpoints. It is measured at supported closes. A supported Friday–Monday link
adds one observation on Monday, and any intermediate price movement is unknown.
`breaks` explains rejected links and `unvalued_calendar_days` counts missing
valuations, including weekends.

### Trailing account volatility

Add `--volatility` to a settled period report to measure the variability of CAD
time-weighted returns. The window ends on the last Toronto session on or before
`--as-of`. Sixty daily returns require 61 supported session closes. The report
names the required start, every missing close and each unsupported interval.
A weekend or holiday can be part of one session-to-session return.

Run the fictional account from the repository root.

```powershell
.\.venv\Scripts\python.exe .\examples\volatility_demo.py
```

Its prices alternate between CAD 100 and 101. The sample standard deviation of
the session returns is 1.0034%. Multiplying by the square root of 252 gives
15.93% historical annualized volatility. Removing June 12 leaves 58 supported
returns and an unavailable volatility. The date is needed both as a closing
value and as the next session's opening value.

### Same-period benchmark performance

Add `--benchmark PATH` to a settled period report. Supply a local UTF-8 CSV with
columns `date,benchmark,currency,return_basis,level,source`. Use ISO dates, one
consistently based series from one source, currency `CAD`, basis `total_return`
and a positive index level for each supplied date. The source must document that
its index includes reinvested distributions. The importer checks the declaration
and records the file hash and the lines behind each comparison.
[Fictional CSV](tests/fixtures/volatility/benchmark.csv)

The report compares the account's time-weighted return with the index's change
between the exact selected endpoints. Each supported result remains visible
when the other is missing. A percentage-point difference requires comparable
returns over the whole period. The report identifies any interval with zero
invested capital that the account calculation skipped.

```powershell
.\.venv\Scripts\python.exe .\examples\benchmark_demo.py
```

### Benchmark-relative risk

Use `--volatility --benchmark PATH` together to measure how closely the account
followed its benchmark over the last 60 Toronto sessions. Each row pairs the
account and index returns for the same opening and closing dates. Subtract the
index return from the account return to get the active return in percentage
points. Tracking error is the sample standard deviation of those 60 differences
multiplied by the square root of 252. The two annualized volatilities describe
how much each series varied on that same sample.

```powershell
.\.venv\Scripts\python.exe .\examples\benchmark_risk_demo.py
```

In the fictional demo, the first session returned 1.00% for the account and
0.60% for the index, giving an active return of 0.40 percentage points.
Removing one interior index level leaves the full-period difference calculable
from its endpoints. The paired risk fields are blank and the report identifies
the two affected session returns. The separate account volatility remains
available when its own 60 returns are supported.

## Historical ETF analysis

The development snapshot covers 2,258 validated Toronto trading sessions
during 2014–2022 across VFV.TO, XIC.TO, XEF.TO, XEC.TO, and XBB.TO.
It contains 2,257 daily adjusted-price returns per ETF. January 2023
onward is reserved for later evaluation.

The offline report produces asset-level returns, CAGR, annualized
volatility, covariance and correlation matrices, a correlation heatmap,
and a chart showing the growth of CAD $100 in each ETF.

To download a snapshot from the project root:

    python -m portfolio_analytics.market_data

To regenerate the report, pass the folder printed by the download:

    python -m portfolio_analytics.report data/snapshots/<snapshot-folder>

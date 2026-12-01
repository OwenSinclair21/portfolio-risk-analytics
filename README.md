# Portfolio Optimization & Investment Risk Analytics

A Python project for comparing portfolio allocation strategies across
Canadian-listed ETFs using historical market data.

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
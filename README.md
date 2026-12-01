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

## Next milestone

Retrieve adjusted ETF prices, verify historical coverage, and reproduce
an asset-level performance summary from a saved snapshot.
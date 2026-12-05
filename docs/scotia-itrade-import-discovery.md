# Scotia iTRADE import discovery

The local transaction export supports reconstructing signed position changes and reported cash movements for the covered period. The neighboring dated account-details export is a candidate positions reference. All 12 listed equity quantities match full-period net trades, with zero opening quantities assumed, and every traded symbol absent from the reference nets to zero. This is a quantity cross-check pending confirmation of the account, cutoff, and reporting basis. The reference contains no cash rows. Opening cash, ending cash, and a USD cash ledger remain unverified.

The transaction export contains 73 rows with transaction and settlement dates spanning February 4 through December 2, 2026. The audited application baseline is commit `296df15`. No source records or account identifiers are included here.

## Field map

| CSV column | Proposed field | Interpretation |
| --- | --- | --- |
| Description | `description_raw` | Broker narrative. Preserve locally as data and use as supporting evidence for classification. |
| Symbol | `symbol_raw` | Instrument lookup input. Blank on deposits and withdrawals. Confirm the mapping to a stable security identifier, especially across markets and symbol changes. |
| Transaction date | `transaction_date` | ISO calendar date. Use as the execution date for trades and the reported activity date for other rows. |
| Settlement date | `settlement_date` | ISO calendar date. Use for settled cash and for a settled-basis position comparison. Every observed trade settles one calendar day later. All other rows have matching dates. |
| Account Currency | `account_currency` | CAD throughout this file. Candidate denomination for settlement amounts, subject to statement confirmation. Attach an account key from import context. |
| Activity | `activity_raw`, `event_type` | Use the explicit activity label for the mapping below. Retain unknown labels for review. |
| Quantity | `quantity_delta` | Signed decimal. Buys are positive, sells negative, and observed non-trade rows zero. |
| Currency of Price | `price_currency` | CAD or USD quote denomination. USD occurs on nine trades. A zero price on a cash activity carries no security price. |
| Price | `unit_price` | Decimal amount per unit in the quote currency. |
| Settlement amount | `cash_delta_reported` | Signed decimal. Preserve the amount directly and provisionally post it to the account-currency ledger. |

| Activity | Rows | Position and cash effect |
| --- | ---: | --- |
| BUY | 21 | Adds units and debits cash. Seven use USD prices. |
| SELL | 4 | Removes units and credits cash. Two use USD prices. |
| Stock dividend | 27 | Credits cash with zero units. The observed rows behave as cash distributions. |
| Tax | 7 | Debits cash with zero units. Descriptions indicate withholding, and all seven have a same-symbol, same-settlement-date dividend candidate. Keep the tax posting separately and treat the link as provisional. |
| Deposit | 10 | Credits external cash with no units. |
| Withdraw | 4 | Debits external cash with no units. |

There is no commission field or separately labeled fee row. For all 16 CAD-priced trades, reported settlement is within one cent of `-quantity × price`. That bounds the visible difference for those rows. On the nine USD-priced trades, the ratio of settlement magnitude to USD principal is consistent with CAD conversion. The ratio is an implied all-in conversion and cannot isolate the exchange rate, markup, or commission. Post the reported settlement once and avoid debiting the USD principal as a second cash leg.

## Duplicate handling

The file exposes no broker transaction or order ID. There are zero exact duplicate rows and zero collisions on the structured fields excluding description. The shorter key of transaction date, activity, and symbol has a collision. Use an account-scoped file digest and source row number to make a replay of the same file idempotent. For overlapping exports, flag a candidate match using the account, both dates, activity, symbol, signed quantity, quote currency, price, account currency, and signed settlement. Keep row multiplicity and review ambiguous matches because separate fills can share those fields.

## Reconciliation

1. Confirm the positions as-of date, account scope, and whether the reference reflects executed or settled trades. Match instruments using symbol plus market or broker security ID where available. The candidate reference labels every position CAD, so use that field as reported and verify its meaning before using it to infer a trading or cash currency.
2. For each security, calculate opening units plus signed unit movements through the reference cutoff. Use transaction date for an executed-position view or settlement date for a settled-position view. Compare the union of expected and reported securities. The full-file comparison matches every listed quantity under a zero opening assumption. A dated opening statement would establish whether the starting position was actually zero.
3. For each currency independently, calculate opening settled cash plus signed settlement movements through the cutoff. The current evidence supports a provisional CAD movement ledger. Obtain dated CAD and USD cash balances for the same account and cutoff, and confirm that the balances represent settled cash. Compare each calculated balance to its statement balance. If only ending cash is available, ending cash minus known net movements gives an implied opening amount that also absorbs missing rows. Keep unsettled trades separately if the reference includes them.
4. Investigate residuals against missing activity, transfers, FX postings, and timing differences. USD-priced trades and CAD-valued holdings alone cannot establish USD cash. A USD subaccount statement or explicit USD cash postings are needed to verify that ledger.

## Open questions

- What is the confirmed date, account scope, and position basis of the account-details export? Does the transaction export cover every relevant account and the entire opening-to-reference interval?
- Can a starting and ending statement provide positions, settled CAD cash, settled USD cash, and any unsettled amounts at both boundaries?
- Do trade confirmations verify settlement denomination, commissions, FX rates, and any separate conversion legs? How are reversals, journals, and in-kind transfers represented?
- Is a stable broker transaction ID available from another export, and can it distinguish multiple fills with identical economics?

## Smallest proposed fixture

Use one seven-row synthetic CSV with the production headers and made-up dates and symbols. Include a CAD deposit of 1,000, a CAD buy of 10 units at 10 with settlement −100, a USD-priced buy of 2 units at USD 50 with CAD settlement −135, a CAD sell of 4 units at 15 with settlement +60, a cash dividend of +8, a separate withholding row of −2, and a withdrawal of −25. Give trades distinct execution and settlement dates. Leave the symbol blank on deposit and withdrawal rows and retain zero units on cash-only rows.

Supply opening balances and the ending reference as synthetic test constants. With zero opening units, CAD 0 opening cash, and USD 20 opening cash, expect 6 units of the CAD-priced instrument, 2 units of the USD-priced instrument, CAD 806, and USD 20 after final settlement. Check the trade-date versus settlement-date boundary, import the same fixture twice to test replay, and omit the opening and closing cash references in a separate assertion to check that the result reports movements with unverified balances.

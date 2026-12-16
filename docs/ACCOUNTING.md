# Accounting and statistics

Use `lm stats NAME` for the manager's financial view. The accounting system records exchange fill evidence and reconciles it against durable cycle identities. Stats V2 publishes verified snapshots rather than treating incomplete hot fill history as final. Fees, funding and open exposure have different sources and timing.

| Metric | Interpretation |
| --- | --- |
| Closed grid cycles | Reconciled completed cycles, not count of all exchange orders |
| Maker/taker volume | Executed volume classified by exchange fill evidence |
| GRID profit | Closed-cycle grid result; not total account return |
| Trading fees | Fees from confirmed fills; execution role and fee changes matter |
| Unrealized PnL | Open exposure valued at the report's BID, not necessarily the exchange mark price |
| Total PnL | Grid profit + partial-exit net + floating PnL + realized open components, with available funding added by the manager |
| Funding | Signed account bills attributed to the instance lifetime, subject to coverage/proof |
| Reference capital (1x) | Calculated grid capital reference, not the exchange account balance or pledged margin |
| Monthly/annual GRID rates | Extrapolations of the observed interval, not realized monthly/annual returns or forecasts |

Do not substitute a positive GRID result for total PnL. Check report timestamps, readiness and missing evidence. A displayed zero accompanied by a missing-data label is not evidence of zero funding. An unavailable or stale value must not be interpreted as a confirmed zero. Exchange fills, funding and open-position valuation may update on different schedules. The display is per managed instance, not necessarily a full account statement or tax report.

## Funding

The independent collector checks the local schedule once per minute. Normal collection uses hourly :05 UTC runs with overlapping history and daily reconciliation. Terminal accounting can require a final covered settlement window; a complete local proof avoids extra GETs. Where proof cannot be established, the view reports funding as unconfirmed rather than assuming a final value. HARD can leave an open position whose subsequent funding is outside the retired instance lifetime. See the [Funding Collector reference](../funding/README.md).

Terminal trading completion and funding finalization are distinct events. Preserve state, fill evidence and the Funding database when upgrading. Do not reset a ledger to make the report appear current.

## Example screenshot

The [README](../README.md#trading-statistics) contains an actual historical deployment screenshot. It is illustrative, not a representative return, a backtest, or proof that another account will obtain the same result.

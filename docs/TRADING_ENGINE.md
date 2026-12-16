# Trading engine

The current engine implements a LONG grid for linear USDT-margined perpetual swaps on one live OKX account in NET/CROSS mode. It is not a direction-neutral strategy, market maker guarantee, spot bot or SHORT grid.

## Grid execution

The engine follows an eligible BUY grid derived from market price and configured spacing. A new BUY is submitted as `post_only`, with an attached limit take-profit target. Exchange contract tick size, contract value, lot size and minimum size determine valid order parameters. Fee information is checked before new exposure is added. The grid tracks occupied levels so a level with unresolved exposure is not treated as free.

`upper_price` limits new BUY activity when market conditions exceed the configured ceiling (`WAIT_UPPER`). Existing orders and exit management are not equivalent to a stop-loss; `upper_price=0` removes the upper constraint. The number of levels and spacing determine grid depth, not a separately configured liquidation or stop price. Price movements and fills can change actual exposure.

The engine distinguishes exchange-resident TP orders from virtual TP targets maintained locally. A virtual target is not a guaranteed standing exchange order. Reconciliation, restoration and eligible reduce-only recovery paths manage outstanding exposure, including partial fills or uncertain attached TP evidence. A locally managed target depends on the engine, connection, exchange and successful verification. Maker fees are an objective, not a guarantee: attached limit exits and recovery actions can incur taker fees, and emergency exits may use reduce-only market orders.

## Durable reconciliation

Order identities and intent are persisted before mutations; uncertain exchange responses are resolved against confirmed orders, fills and positions. The API transport makes one network attempt for a mutation rather than blindly retrying it. Recovery and safety decisions require sufficient evidence; unresolved cases may block new BUYs or terminal completion. A process restart is not equivalent to clearing exchange orders or recovering a position.

Each independent engine requires exclusive ownership of its NET instrument exposure. External orders, manual position changes or a second engine can invalidate reconciliation assumptions. Do not use a new instance to take over an unresolved residual position.

## Limits and trade-offs

- The wizard checks contract validity and a fee-aware TP minimum; this does not promise a profitable cycle after all actual costs.
- Finite grid capacity can be exhausted while the market continues to fall. Cross margin may expose other account equity.
- Fees, funding, slippage, liquidation, exchange rejection and unavailable data can outweigh grid gains.
- Neither a successful regression suite nor a healthy service is evidence of future returns.

See [Bot management](BOT_MANAGEMENT.md) for exact control semantics and [Accounting](ACCOUNTING.md) for interpreting reported results.

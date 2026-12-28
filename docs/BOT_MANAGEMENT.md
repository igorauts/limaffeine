# Bot management

The manager issues durable control requests to the running engine. It does not implement normal lifecycle actions by killing the trading process. An accepted request is not proof of exchange completion. Inspect the acknowledgement and exchange state.

![Original Limaffeine bot management screen](../assets/screenshots/bot-management.png)

The screenshot shows the v0.1.1 interface, not a simulated dashboard. Actual available actions depend on the instance state.

## Commands

Use the installed launcher in an authorized interactive terminal. Substitute the registered instance name for `NAME`.

| Command | Effect |
| --- | --- |
| `lm list`, `lm status NAME`, `lm show NAME` | Inspect registered instances and configuration/status |
| `lm stats NAME`, `lm logs NAME` | Read statistics and logs |
| `lm audit NAME` | Read-only reconciliation audit; can require healthy Reader/exchange |
| `lm start NAME` | Start a nonterminal instance after audit and explicit `START NAME` confirmation |
| `lm pause NAME` | Keep current BUY orders; no new BUYs or grid moves; continue TP management |
| `lm soft NAME` or `lm stop NAME` | Cancel own BUY limit orders; continue TP management |
| `lm resume NAME` | Request RUN after PAUSE or SOFT, subject to the account latch |
| `lm hard NAME` | Terminal retirement: cancel managed orders, stop virtual TP management; **leave open position unprotected** |
| `lm panic NAME` | Terminal emergency close: reconcile cancellations and close confirmed owned exposure with reduce-only market orders |

Normal `lm start NAME` (including start from creation or the menu) can retry the complete read-only validation after eligible temporary Reader/GET failures. There are at most three attempts within a single 180-second budget, with 2- and 4-second retry delays. An explicit validation failure, missing zero-position proof, interrupted audit or exhausted retry budget prevents activation. The existing Reader error code for an upstream failure does not distinguish every transport failure from a rejected or malformed response; any retry requires an entirely fresh successful audit, never an assumed or cached position. The exact START confirmation is still required after validation. No direct position GET or order operation is allowed in the startup audit. Upgrade audits remain strict and fail fast.

PAUSE, SOFT, RESUME, HARD and PANIC require an exact interactive confirmation containing the bot name. A stopped engine cannot accept these commands. Do not manually start a terminal instance or force a requested terminal action back to RUN. Inspect unresolved exchange state rather than treating an error as safe completion.

`HARD` does not flatten the position. `PANIC` can wait for unknown attached TP reservations or ambiguous state; market execution has no guaranteed price. Confirm `RETIRED` or `PANIC_DONE` and reconcile actual orders/position independently. A successor must not share unmanaged residual exposure. Archived terminal instances retain their evidence; use the supported clone flow only after safe reconciliation.

## Account controls

`lm account-status` performs GET-only account reads. `lm reader-diagnostics` is local read-only diagnostics. Account-wide SOFT prevents new exposure; `lm account-reset` requires a reviewed account reconciliation and exact confirmation, and leaves affected bots in SOFT until separately resumed. It is not a global restart.

`lm panic-all` is an explicitly confirmed emergency operation on eligible managed bots. Each bot receives its own durable request; a skipped or failed target is **not** confirmed closed. It does not liquidate unrelated positions or guarantee that all managed exposure is closed immediately. Verify each terminal result on the exchange.

## Monitoring and outages

Use status, logs, Reader diagnostics and exchange-side checks. If the engine is unreachable, the manager cannot guarantee cancellation or closure. Do not repeatedly issue commands, delete state, restart unknown units, revoke API keys or open a second bot as a substitute for investigating. Follow your preplanned exchange-side emergency procedure if necessary, and reconcile manual interventions before returning control to the bot.

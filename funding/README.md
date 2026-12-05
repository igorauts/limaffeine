# OKX Funding Collector

Independent, GET-only account statistics; no trading engine, Reader or Governor changes.

- Local schedule check once per minute; normal GET collection remains hourly at :05 UTC (24-hour overlap), with daily 7-day reconciliation. Terminal accounting uses the last possible hourly settlement window (exclusive end at :01 UTC), not coverage through PANIC_DONE. A complete local proof gives a zero-GET fast path. A missing covered window is fetched only after its settlement minute; terminal-only collection does not refresh live snapshots. Regular hourly collection retains its existing 120-second freshness cushion. Idle checks make no OKX requests and print no IDLE JSON. Stable idle inventory is cached by nonsecret file metadata, not credential contents. Initial backfill and gap recovery use the bills archive within available history.
- Uses the existing single-account credentials and registry. Counts nonterminal bots (including stopped bots) by instrument and creation timestamp. Terminal identities are attested against the immutable engine state and accounting, bound account credentials and non-overlapping instrument lifetimes. The final funding record is retained independently of live snapshots and is not overwritten after confirmation.
- SQLite WAL, exact signed Decimal amounts, billId deduplication, atomic snapshots, seven daily backups on the VPS. Retains prior sums on failures; quarantines incompatible records and isolates instrument-level problems. No funding-based trading decisions.
- Manager and Telegram read the same locally confirmed terminal funding. PANIC does not wait to flatten the position; its single financial final uses the already covered proof immediately or waits at most 90 seconds from PANIC_DONE for the targeted collection. On failure or deadline it reports the verified trading result and explicitly unconfirmed Funding with a reason. The minute timer may delay a targeted GET until its next tick. No Telegram exchange credential reads or requests. The durable hourly proof is retained even if a successor replaces the live snapshot; the Collector freezes the terminal record, and contradictions are surfaced rather than silently replaced. No historical PANIC replay or corrective funding message. HARD shows funding only for the bot lifetime and does not claim final PnL for an open position; funding after HARD is not included. A PANIC inside a settlement minute may include an actual late-posted bill in that minute only with an isolated lifetime; an overlapping successor or unresolved attribution blocks finalization. No assumption that the nominal hour is the actual assessment instant. OKX documents settlement assessment up to a minute; the API does not provide a per-bot assessment identity or a guaranteed publication SLA. A later ledger contradiction is reported as unconfirmed. Manager reads ready active values locally and adds funding to the existing reconciled total PnL. Only the funding dot is colored in the curses viewer.

## Limaffeine deployment (OFFLINE candidate)

Do not run the old OKX Grid Bot manual installation procedure on this candidate.
The clean installer and new release attestations are pending. The intended
collector and timer are `limaffeine-funding-collector.service` and
`limaffeine-funding-collector.timer`. Code belongs in `/opt/limaffeine/funding`,
state in `/var/lib/limaffeine/funding`, and credentials are read from the single
`/etc/limaffeine/account.env`. No per-instance credentials are copied.

Existing Limaffeine databases must never be reset or replaced by an upgrade.
No authenticated collection, unit installation, enablement or restart is
performed by this OFFLINE source candidate.

The public fixture is synthetic (identifiers, instruments and amounts replaced); it retains the observed response shape, equal timestamps, signs and pagination pattern. Live history, credentials, logs and backups are not included. The benchmark is synthetic; run `PYTHONPATH="$PWD:$PWD/funding" python3 -B tests/funding/benchmark_funding.py` from the repository root locally if desired.

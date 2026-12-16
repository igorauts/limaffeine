# Architecture

Limaffeine is a single-account, self-hosted application. The server operator retains custody of the exchange account, credentials and runtime state. Each installation is independent; there is no shared Limaffeine-hosted trading backend.

```text
Operator -> lm / manager -> registry, instance configuration, control intents
                            |                    |
                            |                    v
                            |            pinned trading engine -> OKX
                            |                    |
                            v                    v
                  Shared Position Reader <- local IPC clients
                            |
                            v
                           OKX (read-only)

Local state / reconciliation / fills -> statistics, observers, Telegram
OKX bills -> Funding Collector -> local funding ledger -> statistics
```

This is a logical overview, not a complete call graph. The manager also performs authorized account and audit reads. Telegram has a separate GET-only account balance helper; the diagram does not imply that all Telegram operations are local.

## Runtime components

| Component | Responsibility |
| --- | --- |
| Manager (`okxbot.py`) | Instance registration, interactive controls, account services, local reports and pre-start audit |
| Pinned engine (`okx_bot.py` and dependencies) | Grid decisions, order intents, execution and reconciliation |
| API transport (`okx_api.py`) | Signed requests, shared gates and bounded transport behavior |
| Position Reader and Watchdog | Account-wide coordinated position reading, IPC readiness and bounded health recovery |
| Stats V2 / accounting | Reconciled cycle and fill evidence, financial snapshot publication |
| Funding Collector | Independent GET-only bills collection and terminal funding proof |
| Observers and resource collector | Operational diagnostics, not a trading strategy |
| Telegram monitor | Notifications and read-only queries, not trade execution |

## Filesystem

| Path | Purpose |
| --- | --- |
| `/usr/local/bin/lm`, `/usr/local/bin/limaffeine` | Launchers |
| `/opt/limaffeine/shared` | Shared manager/runtime code |
| `/opt/limaffeine/venv` | Shared Python environment |
| `/opt/limaffeine/telegram`, `/opt/limaffeine/funding` | Component code |
| `/etc/limaffeine` | Account and Telegram configuration |
| `/var/lib/limaffeine/registry.json` | Instance registry |
| `/var/lib/limaffeine/instances` | Per-instance pinned engine, environment and durable state |
| `/var/lib/limaffeine/account` | Shared gates and account SOFT latch |
| `/var/lib/limaffeine/funding`, `/var/lib/limaffeine/reader`, `/var/lib/limaffeine/telegram` | Component state |
| `/var/lib/limaffeine/logs` | Private file diagnostics |
| `/var/lib/limaffeine/upgrade-backups` | Native upgrade backups |
| `/run/limaffeine` | Runtime sockets and locks |

Trading units use `limaffeine-grid-*.service`; Reader, Watchdog, Telegram and collector units are account-wide. The authoritative inventory is [limaffeine_paths.py](../limaffeine_paths.py) and the installer; the registry is not reconstructed by starting unknown units.

## Execution and integrity boundaries

The engine saves durable intent before exchange mutations. Uncertain responses are reconciled using order identities rather than blind mutation retries. Shared account quotas and a centralized Reader coordinate requests across eligible instances. When evidence is missing or inconsistent, affected operations may wait or be blocked rather than assuming success. These safeguards do not guarantee exchange availability or uninterrupted protection.

Manager releases and trading-engine versions are independent. A maintenance release can update shared code while existing engines retain their original pinned bytes and process identities. Source manifests attest component and engine dependencies; runtime protection also relies on ownership, explicit activation and reconciliation. Documentation and branding assets are not installed into the trading runtime.

See [Trading engine](TRADING_ENGINE.md), [Accounting](ACCOUNTING.md), [Security](SECURITY.md) and [Maintenance](MAINTENANCE.md).

# Limaffeine Reader recovery reference

This is a recovery and compatibility reference, not an installer. Use the
[current installation guide](../../docs/INSTALLATION.md) for fresh deployment.
Do not follow old OKX Grid Bot installation paths.

- Shared code: `/opt/limaffeine/shared`
- Single account file: `/etc/limaffeine/account.env` (0600)
- Registry: `/var/lib/limaffeine/registry.json`
- Shared positions quota: `/var/lib/limaffeine/account/positions_gate.json`
- Socket: `/run/limaffeine/reader/positions.sock`
- Reader unit: `limaffeine-position-reader.service`
- Watchdog: `limaffeine-position-reader-watchdog.service`
- Telegram entrypoint: `/opt/limaffeine/telegram/okx_telegram_monitor.py`

No copied credentials, no automatic credential reload. Existing running
processes may retain credentials in RAM. Stop/restart consumers for rotation.
No exchange IO or systemd activation is authorized by this document.

## Watchdog semantics

- The watcher checks IPC `health` only (zero HTTP GET, zero exchange POST).
- It never starts an inactive/failed Reader and **never controls any trading engine**; systemd's own `Restart=on-failure` remains the primary crash recovery.
- Only a *still-active*, same-PID Reader that misses at least 3 health probes may be restarted; min 10 minutes between attempts, max 2 per hour.
- All state is local; if clock or state cannot be trusted it **does not restart**.
- Production testing of hangs/restarts requires separate explicit approval; offline unit tests are not an OKX LIVE failover claim.

## Client configuration

The shared account file is the single source for credentials and the existing
Reader configuration settings. The canonical socket is
`/run/limaffeine/reader/positions.sock`. Priority scheduling and the explicit
all-bots-priority-aware ACK retain their existing semantics.

## Host-crash quota safety (no-fsync migration)

The new FIFO refuses reservations during the first full quota window after
kernel boot (`CLOCK_BOOTTIME`, 2.05 s for positions and 2.10 s for fills).
This protects even a VALID but stale persisted quota restored after a host
crash. The file paths, inodes, schema and rate limits remain unchanged.

The fresh installer already includes both quota boot barriers. For an existing
mixed-version migration only, **before the first no-fsync consumer is deployed**,
the approved deployment procedure must install the exact reviewed
`05-quota-boot-safety.conf` in these two directories under `/etc/systemd/system`:

- `limaffeine-grid-.service.d/` (systemd dash-prefix inheritance covers all existing and future grid services)
- `limaffeine-position-reader.service.d/`

Preserve all existing Reader/bot drop-ins. Reload systemd without restarting
services. Never start stopped or terminal bots for this check. The pinned
installer inventories services using structured systemd D-Bus replies and the
registry, excludes disabled inactive bots with durable terminal evidence,
requires the prefix barrier for all startable legacy bots (including stopped
nonterminal), and checks the exact effective non-ignoring `ExecStartPre` argv
and `NeedDaemonReload=no`. An unexpected legacy service outside the prefix
blocks deployment for explicit investigation. The new in-code guard capability
is recorded in the engine manifest and verified against actual dependency bytes.
Reader requires the external barrier until its guarded installed source and
post-shared process identity are proven. Keep the two drop-ins through mixed
operation and any legacy rollback; no per-bot files are needed. When all
consumers are attested as guarded, these external barriers are not required for
that verified fleet. Missing runtime evidence conservatively requires the
external barrier again. Never bypass systemd to launch a legacy consumer during
early boot. No unit mutation or reboot is authorized by this reference.

The exact D-Bus reply format and effective prefix inheritance must be checked
on the actual VPS before the first mutation/upgrade.

The normal service template uses the reviewed priority configuration. Any
other effective recovery drop-ins must be inventoried on the actual host;
this template alone is not proof of full recovery parity. Do not remove
legacy mixed-fifo support based solely on the currently running fleet.

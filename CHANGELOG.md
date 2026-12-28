# Changelog

## Limaffeine v0.1.4 — Startup Resilience & OKX Broker integration

- User-initiated START now retries a bounded, strict read-only audit after eligible temporary Reader/GET failures, up to three attempts within the existing 180-second total budget.
- Separate manager-only child returns classified outcomes from the pinned instance engine; no raw account data or credentials in the retry protocol. Old Reader upstream errors remain explicitly opaque.
- No retries for explicit missing zero proof, invalid identity/snapshot, unresolved reconciliation, interruptions or unknown exit codes. The audit child refuses direct position GETs and exchange writes.
- Full reconciliation and financial audit are required on every attempt; explicit START confirmation is unchanged. Upgrade audits retain original fail-fast entrypoint.
- Trading engine v0.1.0 and its pinned dependencies, Reader, Telegram, exchange quota, strategy, and service definitions remain byte-identical.
- OKX API Broker approval, live fill attribution and broker commission credits confirmed. Fresh-install account template includes the official code with explicit disclosure and opt-out; existing account files are preserved.

This file covers Limaffeine releases only. The [complete v0.1.2 changelog](docs/history/CHANGELOG_V012_ORIGINAL.md) preserves the original wording and the preceding OKX Grid Bot history. References to historical entries in older release text refer to that archive.

## Limaffeine v0.1.3 — Documentation & Repository Cleanup

- English user guides, streamlined README and an installer-aligned account configuration example.
- Exact archival migration of legacy notes and original changelog; historical bytes and modes protected.
- Isolated local Git test fixtures and a pinned parent-to-candidate Git publication rehearsal.
- Trading engine v0.1.0, trading logic and component definitions unchanged.

## Limaffeine v0.1.2 — Public Identity & Licensing

- English public README, MIT software license, separate brand rights notice, original brand graphics and live CLI screenshots.
- Explicit allowlist for public graphics in release verification and staging; no assets installed into trading runtime.
- Shared maintenance preserves compatible installed file modes, applies private installer modes to new or nonconforming files, and verifies modes before completion.
- Trading engine v0.1.0, engine history, API, financial formulas, component services and launchers unchanged.
- Historical v0.1.1 candidate wording below is preserved for integrity; v0.1.1 was published and production-verified on 2026-12-06.

## Limaffeine v0.1.1 — CLI visual identity (maintenance candidate)

- Shared terminal palette, adaptive filled Lm tile, short brand slogan, copper section rules and green menu selection across the interactive manager.
- Statistics retain the verified source report; wide structured views use two columns, narrow views scroll. Funding and PnL presentation distinguish positive, negative, zero and unavailable/stale data.
- Engine v0.1.0, financial formulas, API transport, Telegram and service definitions unchanged.

## Limaffeine v0.1.0

- Independent product identity and engine history, based on the verified OKX Grid Bot v0.7.92 source. Historical entries below refer only to the previous product.
- Unified filesystem layout, one persistent account.env, separate Telegram credentials, and no per-instance API-secret copies. Running processes retain startup credentials; no hot reload or file watcher.
- New systemd namespace, dynamic instance discovery, `lm`/`limaffeine` launcher, opt-in host maintenance policy, fresh installer with all services inactive and an empty registry.
- Reader supports initial empty-registry startup and uses the dedicated instance root. Existing trading strategy, API transport, quota algorithms and financial formulas preserved.
- Manifest-driven publication with initial-empty, initial-live, no-restart maintenance, and controlled full-fleet engine rollout proofs. First publication may use a verified LIVE fleet with intact terminal archives; no empty VPS, deployment receipt or service restart is needed. Unsupported restart/deployment combinations remain blocked.
- Offline regression fixtures migrated to the new layout; historical financial and engine oracles retained through an exact reversible five-hunk startup/path migration check.
- RC2: fresh-install preflight enumerates systemd units without glob filters, then filters unit names locally. Ubuntu systemd 259.9 returned exit 1 for a filtered inventory with no matches. Unfiltered command failures remain fatal.
- RC3: place file diagnostics under the private state directory, not under the group-writable Ubuntu `/var/log` parent. Preserve strict ownership and write-permission checks for every installation destination; never chmod system log directories.
- RC4–RC7: validated installation on Ubuntu 26.04.1, Reader/Watchdog and collector activation through the manager, real start/PANIC/archive lifecycle, Telegram account balance helper attestation.
- RC8: branded terminal menu with Lm, copper heading, green selection and small/monochrome terminal fallback; explicit closure of SQLite connections in tests.
- RC9: optional startup-loaded OKX_BROKER_TAG for new REST order placements; empty default omits tag, invalid format fails closed. No POST retry or trading-strategy changes.
- Publisher compatibility: use native GitHub CLI REST array pagination, including Ubuntu gh 2.46.0; keep authenticated draft discovery and fail-closed inventory validation without requiring a CLI upgrade.
- RC9 validation: 1282 tests in 92 groups on Python 3.13.5 and 3.14.4; zero unclosed SQLite connection warnings in the latter run. Live BTC order placement, attached TP, virtual TP, reconciliation and Stats V2 recovery verified. Actual broker attribution and a nonzero tag on OKX remain unverified.

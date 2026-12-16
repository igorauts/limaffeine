# Limaffeine documentation

Start here for the current product. These guides are written in English; the current CLI is primarily in Russian. Installation and bot activation are separate, and the current engine trades real money only.

## Getting started

- [Installation](INSTALLATION.md) — verified fresh deployment on Ubuntu/systemd.
- [Quick start](QUICK_START.md) — account preparation, Reader, bot creation and explicit live activation.
- [Configuration](CONFIGURATION.md) — canonical account file, strategy settings and Telegram monitoring.
- [Risk disclosure](RISK_DISCLOSURE.md) — read before activating a trading instance.

## Operation and design

- [Bot management](BOT_MANAGEMENT.md) — exact lifecycle semantics and emergency controls.
- [Architecture](ARCHITECTURE.md) — components, runtime paths and integrity boundaries.
- [Trading engine](TRADING_ENGINE.md) — grid execution, virtual TP and reconciliation.
- [Accounting](ACCOUNTING.md) — fill-based metrics, funding and interpretation.
- [Security](SECURITY.md) — credentials, release integrity and host protection.
- [Maintenance](MAINTENANCE.md) — recovery and controlled updates.
- [OKX Broker integration](OKX_BROKER.md) — supported tag behavior and verification limits.

Component references: [Funding Collector](../funding/README.md), [Reader recovery](../deploy/reader/README_READER_RECOVERY.md), [release tooling](../tools/README.md).

## Release records

- [Changelog](../CHANGELOG.md)
- [v0.1.3 — Documentation & Repository Cleanup](releases/RELEASE_NOTES_V013.md)
- [v0.1.2 — Public Identity & Licensing](releases/RELEASE_NOTES_V012.md)
- [v0.1.1 — CLI visual identity](releases/RELEASE_NOTES_V011.md)
- [v0.1.0 — initial Limaffeine release](releases/RELEASE_NOTES_V010.md)

Release notes are preserved as originally packaged. Candidate-era statements describe the historical state, not the current installation procedure.

## Historical records

- [Original changelog through v0.1.2](history/CHANGELOG_V012_ORIGINAL.md)
- [Earlier OKX Grid Bot notes](history/)
- [Historical engine regression fixtures](../historical/)

Archived documents may contain old paths, commands, identifiers and relative links. They are evidence of prior development, not current operational instructions. Consult the original tag for the original file layout. Moving documents does not erase Git history.

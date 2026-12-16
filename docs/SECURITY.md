# Security

Limaffeine is self-hosted; the operator is responsible for the server, exchange account and data. Current deployment uses a root-run runtime model. Minimize access to that host and avoid unrelated services, untrusted scripts or third-party shell access.

## Account and credentials

- Use dedicated API credentials with the minimum required read/trade permissions and no withdrawal permission. Restrict by source IP if the exchange/account supports it and your operational setup permits it.
- Keep `/etc/limaffeine/account.env` and `/etc/limaffeine/telegram.env` private (root-owned `0600`); protect backups and logs too. Never paste credentials into chats, command arguments, screenshots or public issues.
- Use strong authentication for the exchange, VPS provider and repository accounts. Restrict SSH to trusted keys and reviewed administrative access.
- Credential rotation requires planning for live orders and consumer restarts. No automatic reload is guaranteed. Revoking API credentials does not cancel orders or close positions.

## Release integrity

Use the named release asset and a separately trusted digest. The package verifier, source bundle and engine/dependency manifests check specific bytes and paths. This does not replace trusting the publisher, reviewing source or maintaining OS/dependency security. Do not install an arbitrary source snapshot or bypass a failed verification.

The installer refuses unsafe paths and existing installations. Private runtime files use restrictive modes; shared updates preserve compatible installed modes and normalize unsafe modes to installer defaults. Do not make runtime or secret directories world-writable. Keep approved host patch and reboot windows, and verify system state after maintenance.

## Operational data

The registry, durable intents, fill stores, funding database, logs and backups are private. Back up consistent snapshots with appropriate access control and encryption. Never restore stale state over a running engine or assume that a restored disk matches current exchange orders. Historical files in the public repository describe old development and are not a private archive. The original public Git history is not erased by moving documents.

## Reporting a vulnerability

Avoid posting exploitable details or secrets in a public issue. Contact the maintainer privately using a channel you have independently verified. Share only the minimum redacted information needed to reproduce the issue, including release and engine versions. No formal security response SLA or bug bounty is asserted by this guide.

# Maintenance and recovery

The fresh installer is not an upgrade tool. Preserve the running fleet, terminal archives, credentials and durable state. Do not overwrite a live installation with a new ZIP, clone a repository directly over runtime, or restart all services after downloading a release.

## Routine checks

```sh
sudo lm --version
sudo lm list
sudo lm reader-diagnostics
sudo lm status NAME
sudo lm stats NAME
sudo lm logs NAME
```

Use the actual registered name in place of `NAME`. Inspect Reader/Watchdog and collector health, disk and memory, exchange state and the freshness of financial snapshots. For persistent logs, use the relevant systemd journal and private `/var/lib/limaffeine/logs` directory. Do not publish unredacted logs.

Host security patching, credential rotation, service recovery and reboot are separate approved maintenance operations. The host-maintenance policy intentionally avoids unattended host changes; schedule deliberate patching rather than skipping it. If a service is unexpectedly inactive, establish current exchange exposure before starting or replacing any process. See [Reader recovery](../deploy/reader/README_READER_RECOVERY.md) and [Bot management](BOT_MANAGEMENT.md).

## Shared maintenance release

The native upgrader is `okx_live_upgrade.py` in a verified release extraction. Use the release-specific procedure and inspect its `--help` before any action. Do not infer the required flags from old OKX Grid Bot notes. Manager and engine versions are independent; maintenance must not upgrade pinned instance engines or terminal archives. The supported publication workflow captures the installed parent and protected fleet **before** shared installation, then checks the actual native attempt and post-deployment proof. The Publisher never performs the installation itself.

Retain the exact parent and candidate ZIPs, expected digests, backups and receipts. The upgrader stages and verifies source before changing shared files, records attempts/completion and keeps a native backup. An interrupted or failed operation requires inspection; a backup is not proof that an arbitrary rollback is safe against live exchange state. Do not recapture after a failed deployment to conceal a mismatch.

For a maintainer publishing a release, use [the release tooling contract](../tools/README.md). Ordinary operators do not need GitHub publishing credentials. The maintainer's release process requires the appropriate authenticated GitHub CLI context. Never paste tokens into a command transcript or candidate archive. Do not force a push or retry an uncertain remote publication before checking the actual refs and release.

## Long-running local diagnostics

Keep long regression and maintenance output independent of an interactive SSH session. A detached reviewed systemd service with file logging can continue when a terminal disconnects; it is distinct from the trading services. Do not run arbitrary test suites against production paths or with trading credentials. The repository tests are offline evidence, not permission to execute LIVE integration actions. The maintainer must verify the sandbox, source and exact command before running any release procedure on a trading host.

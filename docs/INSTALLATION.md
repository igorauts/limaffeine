# Installation

This guide is for a **fresh, dedicated Ubuntu host** with systemd. It does not migrate OKX Grid Bot, reinstall an existing Limaffeine instance, or authorize a live upgrade. For existing deployments see [Maintenance](MAINTENANCE.md).

## Requirements

- Administrator access to a dedicated Ubuntu host and an interactive SSH terminal for the manager.
- Working systemd, system Python 3.10 or newer with `curses`, `sqlite3`, `ssl`, `venv` and `ensurepip`; CA certificates and network access for dependency installation and the exchange.
- A supported live OKX account: linear USDT perpetual swaps, NET position mode and cross margin. Check product eligibility and API access for your account before proceeding.
- A separately trusted release SHA-256 digest. No exchange credentials are needed to install.

The installer creates its own Python environment and installs the requirements (`websocket-client>=1.8,<2`). It is not a fully offline dependency installer. The Python dependency range is not a lockfile; preserve the validated environment during maintenance.

## 1. Obtain and verify the complete release

Download the named `limaffeine_vX.Y.Z_final.zip` asset from [GitHub Releases](https://github.com/igorauts/limaffeine/releases/latest), not the automatically generated source-code ZIP or tarball. Obtain the expected digest from the official release asset metadata or release description through a trusted channel. A matching digest checks integrity, not the identity of an untrusted download source.

The following commands are examples to run in a shell on the new host. Replace the filename and digest first. Stop if verification fails. Keep the ZIP outside the extraction directory, and do not add files to that directory before installation.

```sh
ZIP="$(realpath limaffeine_vX.Y.Z_final.zip)"
SHA=REPLACE_WITH_VERIFIED_RELEASE_ASSET_SHA256
printf '%s  %s\n' "$SHA" "$ZIP" | sha256sum -c -
```

Only after `OK`, extract the archive into a new empty private directory, preserving the permissions of the ZIP members. For example, with `unzip` already available:

```sh
umask 077
SRC="$(mktemp -d)"
unzip "$ZIP" -d "$SRC" && cd "$SRC"
```

Stop if extraction fails. Do not execute an unverified installer. Keep the verified source and digest available in the same shell for the following steps.

## 2. Inspect host maintenance policy

```sh
sudo python3 -B tools/infrastructure_hardening.py
sudo python3 -B tools/install_limaffeine.py --package "$ZIP" --sha256 "$SHA"
```

These are inspection/preflight operations. The installer requires a verified manual-maintenance policy by default. The separate hardening tool can change host-wide automatic package and restart policies only with explicit administrator approval. Review its source and `--help` before considering that action. Plan regular security patching and deliberate reboot windows; do not leave an unpatched host indefinitely. Do not bypass a failed preflight by changing unrelated permissions, deleting live data or forcing an installation.

Fresh installations include the official Limaffeine broker code. Limaffeine may receive broker commissions from eligible tagged trades. You can clear `OKX_BROKER_TAG=` in the account file before starting trading; see [broker disclosure](OKX_BROKER.md). Existing account files are never overwritten by this installer.

The installer checks source inventory, pinned manifests, Ubuntu/systemd, existing Limaffeine and legacy services, filesystem ownership, maintenance policy and Python prerequisites. It refuses existing destinations rather than overwriting them.

## 3. Install inactive runtime

After a successful preflight:

```sh
sudo python3 -B tools/install_limaffeine.py --package "$ZIP" --sha256 "$SHA" --apply
```

`--install-dependencies` is a separate opt-in with `--apply` that runs APT update/install for Python venv and CA certificates; review host impact before using it. `--allow-unhardened` is an explicit risk acceptance, not a recommended fix for failed policy checks.

Installation writes private runtime files, a new empty registry, inactive systemd definitions, and the `lm` and `limaffeine` launchers. It reloads systemd definitions but does not start trading or activate account services. `FRESH_INSTALL=PASS` is the success marker. A failed install can leave partial destinations: preserve the mutation report, investigate, and do not blindly rerun or delete existing directories.

## 4. Verify and configure

```sh
sudo lm --version
sudo lm --help
sudo stat -c '%a %U %n' /etc/limaffeine/account.env /etc/limaffeine/telegram.env
```

Both credential files should be root-owned and mode `600` under the current root-run model. Do not print their contents. The account configuration is described in [Configuration](CONFIGURATION.md). Proceed to [Quick start](QUICK_START.md) only after reviewing [Risk disclosure](RISK_DISCLOSURE.md).

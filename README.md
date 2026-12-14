# Limaffeine

![Limaffeine — The Missing Element of Disciplined Trading](assets/branding/readme-banner.svg)

[Website](https://limaffeine.com) · [Latest release](https://github.com/igorauts/limaffeine/releases/latest) · [Getting started](#getting-started)

**Limaffeine is a self-hosted algorithmic trading engine designed to extract value from market volatility through precise grid execution, controlled trading costs and verifiable financial accounting.**

Each user runs an independent installation on their own server, connects their own exchange account and retains control of their funds and API credentials. No centralized custody or Limaffeine-hosted trading infrastructure is required.

| Current release | Trading engine | Exchange | Deployment |
| --- | --- | --- | --- |
| v0.1.2 | v0.1.0 | OKX | Self-hosted |

## Built for disciplined trading

- **Maker-oriented execution.** Post-only entry orders and attached limit take-profit orders form the core of the grid strategy. Limit orders provide price control, but maker execution is not guaranteed for every fill.
- **Controlled exposure.** Configurable grid spacing, take-profit distance, order size, optional upper price limit and maximum number of grid levels, with explicit controls for pausing and stopping trading.
- **API efficiency.** Shared request-rate governance and a centralized position reader coordinate exchange access across bots within each installation.
- **Recovery and integrity.** Persistent trading state, durable order intents and exchange reconciliation support recovery from interruptions. Safety checks block affected operations when required evidence is missing or inconsistent.
- **Verifiable accounting.** Fill-based trading results, maker/taker volume, trading fees, funding, realized and unrealized PnL, and cycle reconciliation.
- **Operational visibility.** Interactive terminal management, latency and execution diagnostics, resource monitoring and optional read-only Telegram monitoring.

## See it in action

### Terminal interface

![Limaffeine v0.1.1 main menu](assets/screenshots/main-menu.png)

Manage trading instances, inspect system health, access archived bots and configure account-level services from a single terminal interface.

### Trading statistics

Actual live deployment, December 2026: one running BTC-USDT-SWAP bot, not a backtest or a simulated dashboard. The monthly and annual GRID rates shown in the interface are extrapolations, not realized returns or forecasts. The calculated 1× reference capital is not an account balance. Individual results may differ materially.

<details>
<summary>View the original trading statistics screenshot</summary>

![Limaffeine v0.1.1 trading statistics](assets/screenshots/statistics.png)

</details>

The current terminal interface is primarily in Russian. The project documentation is being prepared in English.

## Supported trading environment

| Component | Current support |
| --- | --- |
| Exchange | OKX |
| Instruments | Linear USDT-margined perpetual swaps |
| Strategy | LONG grid |
| Account configuration | One live account per installation; NET position mode, cross margin |
| Operating system | Ubuntu with systemd |
| Runtime | Python 3.10+ required by the installer |
| Interface | Interactive terminal and CLI |

Do not run multiple trading processes against the same NET position. Demo trading, SHORT grids and other exchanges are not supported by the current release.

## Getting started

Use a dedicated Ubuntu server with a functioning systemd manager. The installation procedure below is for a fresh deployment, not an upgrade or migration of an existing bot fleet. The preceding v0.1.1 release was regression-tested on Python 3.14.4 and accepted on a live Ubuntu deployment. v0.1.2 is a public-identity and packaging maintenance release; the trading engine is unchanged.

1. Download `limaffeine_v0.1.2_final.zip` from the [v0.1.2 release](https://github.com/igorauts/limaffeine/releases/tag/v0.1.2).
2. Verify the archive against the trusted release SHA-256 digest before extracting it or executing any script.

   ```sh
   # Copy the 64-character SHA-256 digest of the named ZIP from the official release asset.
   # The digest is external because the README is itself part of the ZIP.
   SHA=REPLACE_WITH_VERIFIED_RELEASE_ASSET_SHA256
   ZIP="$(realpath limaffeine_v0.1.2_final.zip)"
   printf '%s  %s\n' "$SHA" "$ZIP" | sha256sum -c -
   ```

3. Only after a successful checksum verification, extract the complete release into a new, empty directory, preserving file permissions. Keep the ZIP outside the extracted source directory. From the verified source directory, run the read-only installation preflight in the same shell:

   ```sh
   sudo python3 -B tools/install_limaffeine.py --package "$ZIP" --sha256 "$SHA"
   ```

4. Resolve any preflight blockers before proceeding. The installer requires a verified manual host-maintenance policy by default; see the [host maintenance tool](tools/infrastructure_hardening.py). The administrator must separately approve any host-wide policy changes and schedule regular security updates. With the required Python environment available and preflight passed, install:

   ```sh
   sudo python3 -B tools/install_limaffeine.py --package "$ZIP" --sha256 "$SHA" --apply
   ```

   System dependency installation is separately opt-in via `--install-dependencies`. The installer does not activate trading services or place exchange orders. If installation fails after writing files, inspect the reported mutation attempts rather than retrying over a partial installation.

5. Configure your own OKX API credentials in `/etc/limaffeine/account.env` using a secure editor. Keep permissions at `0600`. Do not pass credentials through shell arguments or publish them.
6. Open `lm`, go to Account Management (`Управление аккаунтом`), and start the shared Position Reader using `Запустить Reader и включить автозапуск`. Its readiness is required before bot creation.
7. Create a bot, review all trading and risk parameters, and explicitly authorize live trading with the required START confirmation. Creating a bot does not start trading automatically.

For the original operational notes and host-maintenance instructions, see the [v0.1.1 documentation snapshot](https://github.com/igorauts/limaffeine/blob/v0.1.1/README.md).

### Command-line access

```sh
lm --help
lm --version
lm
lm list
lm status NAME
lm stats NAME
lm logs NAME -f
lm reader-diagnostics
```

Replace `NAME` with your bot's name. Telegram is for monitoring, not remote trade execution.

## Security and engineering integrity

- OKX credentials are stored in a single protected account configuration file, not copied into individual bot directories. Telegram credentials are stored separately.
- Use dedicated API credentials with the minimum required permissions; do not grant withdrawal access. Restrict server access and protect local state and logs.
- The manager and trading engine are independently versioned. Trading instances use a pinned engine, and source integrity is checked using SHA-256 manifests.
- Installation and activation are separate operations. Live trading requires explicit confirmation.
- Revoking API credentials does not cancel existing exchange orders or close open positions.

The v0.1.1 release passed **1,312 regression tests**. Its terminal interface was accepted on a live deployment without restarting the protected trading processes. The trading engine remains at v0.1.0.

## OKX Broker integration

Limaffeine supports a configurable OKX Broker / Connect code through `OKX_BROKER_TAG` in the shared account configuration.

When configured, the engine includes the code in the `tag` field of each new order submitted through `/api/v5/trade/order`. The setting is empty by default, in which case the field is omitted. The code is read when the engine starts; existing orders are not modified by changing the configuration.

This describes technical integration support, not an assertion of approved broker status. Attribution of exchange-generated attached take-profit orders, the effect of order amendments on attribution, and actual broker rebates have not yet been verified.

## Our philosophy

**01. Chaos Is a Resource.**  
Volatility is raw material, not a guarantee of opportunity.

**02. Precision over Prediction.**  
Disciplined execution matters more than trying to predict every market move.

**03. Every Drip Matters. Every Drop Counts.**  
Every trading cycle, every fee and every execution matters.

**04. Maker by Design.**  
Less Friction. Better Extraction.

**05. Speed with Precision.**  
Latency Is a Cost.

**06. Integrity over Activity.**  
Verify. Don't Assume.

**07. Transparency by Default.**  
Verifiable results, visible limitations and honest accounting.

> What many perceive as noise, we see as both a resource and an opportunity.

## Risk disclosure

Limaffeine executes real trades in cryptocurrency derivatives. Trading involves significant risk, including adverse price movements, funding costs, liquidation, exchange or infrastructure failures, and the possible loss of all allocated capital. Grid trading does not eliminate directional exposure. Software safeguards and historical results do not guarantee future performance or prevent losses.

Limaffeine is an independent project and is not affiliated with, endorsed by or sponsored by OKX.

## License

The Limaffeine software is licensed under the [MIT License](LICENSE).

## Brand and trademarks

The Limaffeine name, logo and original brand assets are excluded from the MIT License. All rights to these brand assets are reserved.

The license does not grant permission to present modified versions or third-party products as official Limaffeine releases. Factual references to the original project are permitted.

See the [brand asset notice](assets/branding/RIGHTS.md) for details.

---

**Every Drip Matters. Every Drop Counts.**

[limaffeine.com](https://limaffeine.com)

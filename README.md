# Limaffeine

![Limaffeine — The Missing Element of Disciplined Trading](assets/branding/readme-banner.svg)

[Website](https://limaffeine.com) · [Latest release](https://github.com/igorauts/limaffeine/releases/latest) · [Getting started](#getting-started)

**Limaffeine is a self-hosted algorithmic trading engine designed to extract value from market volatility through precise grid execution, controlled trading costs and verifiable financial accounting.**

Each user runs an independent installation on their own server, connects their own exchange account and retains control of their funds and API credentials. No centralized custody or Limaffeine-hosted trading infrastructure is required.

| Current release | Trading engine | Exchange | Deployment |
| --- | --- | --- | --- |
| v0.1.3 | v0.1.0 | OKX | Self-hosted |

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

The current terminal interface is primarily in Russian. The current documentation is available in English.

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

1. Read the [risk disclosure](docs/RISK_DISCLOSURE.md) and confirm that your account and intended deployment are supported.
2. Download the complete named ZIP from the [latest GitHub release](https://github.com/igorauts/limaffeine/releases/latest), and verify its SHA-256 digest against the official release metadata before extraction.
3. Follow the [installation guide](docs/INSTALLATION.md) for a fresh Ubuntu/systemd host. Installation does not authorize live trading.
4. Follow the [quick start](docs/QUICK_START.md) to configure credentials, start the shared Reader, create an instance and separately confirm real trading.

Existing installations must follow [maintenance](docs/MAINTENANCE.md), not the fresh installer.

### Documentation

| Guide | Contents |
| --- | --- |
| [Configuration](docs/CONFIGURATION.md) | Account file, grid parameters and Telegram |
| [Bot management](docs/BOT_MANAGEMENT.md) | PAUSE, SOFT, HARD, PANIC and account controls |
| [Architecture](docs/ARCHITECTURE.md) / [Trading engine](docs/TRADING_ENGINE.md) | Components, execution and recovery |
| [Accounting](docs/ACCOUNTING.md) | Reconciled metrics and funding |
| [Security](docs/SECURITY.md) / [Maintenance](docs/MAINTENANCE.md) | Host, credentials and controlled updates |
| [OKX Broker integration](docs/OKX_BROKER.md) | Broker attribution, opt-out and limitations |
| [Documentation index](docs/README.md) / [Changelog](CHANGELOG.md) | All guides and release history |

## Security and engineering integrity

- OKX credentials are stored in a single protected account configuration file, not copied into individual bot directories. Telegram credentials are stored separately.
- Use dedicated API credentials with the minimum required permissions; do not grant withdrawal access. Restrict server access and protect local state and logs.
- The manager and trading engine are independently versioned. Trading instances use a pinned engine, and source integrity is checked using SHA-256 manifests.
- Installation and activation are separate operations. Live trading requires explicit confirmation.
- Revoking API credentials does not cancel existing exchange orders or close open positions.

Regression checks, exact source pins and a local Git descendant rehearsal are part of the release process. See the [release records](docs/README.md#release-records) for version-specific evidence, and the GitHub release asset metadata for the archive digest. The trading engine remains at v0.1.0.

## OKX Broker integration

Limaffeine is an independent, approved participant in the OKX API Broker program. Broker-attributed fills and commission credits have been observed in live operation. This helps fund development of the free, MIT-licensed software.

**Financial disclosure:** Limaffeine may receive broker commissions from eligible trading activity. Fresh installations include the official broker code `79a884cba418BCDE` in `OKX_BROKER_TAG`. You can opt out by setting `OKX_BROKER_TAG=` in `/etc/limaffeine/account.env` before starting trading. Existing account configurations are not overwritten.

The startup-loaded setting controls the `tag` field on new orders submitted through `/api/v5/trade/order`. Empty values omit the field. Existing orders are not modified. Attribution and payments depend on OKX program terms; no particular fee, rebate, or attribution of every order path is guaranteed. See [OKX Broker integration](docs/OKX_BROKER.md).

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

Limaffeine is an independent project, not operated by OKX. Its participation in the OKX API Broker program does not imply endorsement of its software or trading strategies by OKX.

## License

The Limaffeine software is licensed under the [MIT License](LICENSE).

## Brand and trademarks

The Limaffeine name, logo and original brand assets are excluded from the MIT License. All rights to these brand assets are reserved.

The license does not grant permission to present modified versions or third-party products as official Limaffeine releases. Factual references to the original project are permitted.

See the [brand asset notice](assets/branding/RIGHTS.md) for details.

---

**Every Drip Matters. Every Drop Counts.**

[limaffeine.com](https://limaffeine.com)

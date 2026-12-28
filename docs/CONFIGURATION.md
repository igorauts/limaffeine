# Configuration

## One account per installation

The canonical account file is `/etc/limaffeine/account.env`. The installer creates it with mode `0600`. Use a secure editor; never put credentials into a command line, a repository, a screenshot or a support transcript. The credential loader requires a private regular file owned by the runtime user (root in the current deployment), with one hard link, no symlink, and stable identity during the read. It rejects missing/invalid credentials and demo mode. No per-bot secret files or alternate environment fallback are supported.

The root [`.env.example`](../.env.example) is documentation only, not a second account configuration. Do not copy it over an existing account file. The installed template is defined in [the installer](../tools/install_limaffeine.py).

| Key | Purpose |
| --- | --- |
| `OKX_API_KEY` | Live API key |
| `OKX_API_SECRET` | API signing secret |
| `OKX_API_PASSPHRASE` | API passphrase |
| `OKX_DEMO` | Must be `0` |
| `OKX_BROKER_TAG` | Official code `79a884cba418BCDE` on fresh installs; empty disables attribution. See [broker disclosure](OKX_BROKER.md). |
| `OKX_POSITION_READER_SOCKET` | Canonical `/run/limaffeine/reader/positions.sock` |
| `OKX_POSITION_READER_QUOTA_SCHEDULING` | Installer default: `priority` |
| `OKX_POSITION_READER_PRIORITY_ACK` | Installer default: `ALL_BOTS_PRIORITY_AWARE` |

Keep the default Reader settings for a fresh deployment. Mixed-version scheduling and quota boot barriers are compatibility mechanisms, not tuning options. See [Reader recovery](../deploy/reader/README_READER_RECOVERY.md).

Credentials and broker tag are loaded by trading processes at startup, not hot-reloaded. Editing the file is not proof that every running service has adopted the change. Changing account credentials or identity during active trading requires a separately reviewed rotation/reconciliation procedure. It may invalidate local funding fast-path evidence. Do not restart all consumers automatically.

## Bot configuration

Use the interactive manager/wizard. Per-instance `config.json` contains instrument and strategy settings, not API secrets. It is stored with the instance under `/var/lib/limaffeine/instances/`. Do not edit active configuration or durable state files by hand.

| Setting | Meaning |
| --- | --- |
| `grid_step` | Price spacing between grid levels |
| `take_profit` | Price distance for take profit |
| `max_grids` | Maximum grid levels (wizard: 1–500) |
| BUY quantity | Base-asset quantity translated to valid contract lots |
| Tracked BUY count | Wizard: 1–25, limited by the grid count |
| Base real TP count | Wizard: 1–25; virtual targets may also be maintained |
| `upper_price` | Optional upper price limit; `0` disables this limit |

These values are constrained by exchange specifications and fee checks. A lower price boundary is not a separately specified stop-loss. The wizard's capital estimate is a reference, not reserved margin or a liquidation guarantee. See [Trading engine](TRADING_ENGINE.md).

A maximum of ten nonterminal instances is permitted per account installation; stopped nonterminal instances still occupy slots. A single NET instrument cannot safely be shared by independent engines.

## Optional Telegram

The installer also creates `/etc/limaffeine/telegram.env` (mode `0600`) with `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Configure these securely, then use the Telegram-monitor section of `lm` to activate the monitor. It reports locally observed state and selected account information; it is not a remote control channel for trading. Keep Telegram credentials separate from OKX credentials and verify the intended chat before activation. Do not expose financial reports to an untrusted group or third party.

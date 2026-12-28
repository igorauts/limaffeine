# Quick start

**Live money only.** The current release does not provide demo trading or a simulation mode. Creating an instance and authorizing trading are separate operations. Read [Risk disclosure](RISK_DISCLOSURE.md) before starting.

## 1. Prepare the account

Use a dedicated supported OKX account with NET position mode and cross margin. Avoid unrelated manual orders or another strategy on an instrument managed by Limaffeine. Confirm product eligibility, contract specification, API permissions, margin and leverage settings on OKX. Do not grant withdrawal permission. The bot cannot make an unsupported account or contract safe.

After [installation](INSTALLATION.md), edit `/etc/limaffeine/account.env` securely on the host (for example with `sudoedit`). Fill the three credentials, leave `OKX_DEMO=0`, and retain the Reader settings provided by the installer. The fresh installer includes the official Limaffeine broker code; Limaffeine may receive commissions from eligible tagged trading. To opt out, set `OKX_BROKER_TAG=` before starting trading. See [Configuration](CONFIGURATION.md).

## 2. Start account services

Run `sudo lm` in an interactive SSH terminal. The current interface is primarily Russian. Open **Управление аккаунтом** (Account management), then **Запустить Reader и включить автозапуск** (Start Reader and enable autostart). The manager verifies readiness and starts/enables the Watchdog. This does not start a trading engine. The Reader uses signed read-only exchange requests.

Inspect readiness with:

```sh
sudo lm reader-diagnostics
sudo lm account-status
```

The former reads local diagnostics/IPC without an OKX GET; the latter requests account information from OKX. Treat errors or stale information as blockers, not as permission to bypass the Reader.

## 3. Create an instance

```sh
sudo lm new
```

The interactive wizard reads the current contract and account information. Choose a unique name and instrument, review grid spacing, take-profit distance, buy quantity, maximum grid levels, the number of tracked BUY and real TP orders, and the optional upper price limit. Review the estimated capital and fee information carefully; it is not a risk limit. The configuration must pass the instrument's tick, lot and minimum-size checks. No universal profitable parameter set is provided.

Creating the instance writes its local configuration, pinned engine, environment, unit and observers. It does not automatically activate trading. When asked `Запустить реальные торги сейчас? (yes/no)`, choose `no` to review the instance first.

```sh
sudo lm list
sudo lm show NAME
sudo lm status NAME
```

Replace `NAME` with your actual registered bot name. Output may include private trading information; do not post it unredacted.

## 4. Explicit live start

Only when you understand the exposure and are ready to submit real orders, run `sudo lm start NAME`. The manager refreshes Reader registration and performs a read-only reconciliation before offering the exact `START NAME` confirmation in an interactive terminal. Type the actual confirmation yourself; do not pipe a preapproved answer into the command. A failed audit is a reason to investigate, not to force a start.

The manager enables the Funding timer and trading service, then the resource timer. If a later diagnostic step fails, trading may already be active; inspect the actual state before taking action.

## 5. Monitor and control

```sh
sudo lm status NAME
sudo lm stats NAME
sudo lm logs NAME
sudo lm reader-diagnostics
```

Check the exchange's actual orders and position, reconciled statistics and alerts. A running process or positive grid profit is not proof that all obligations are reconciled or the account is profitable. Use `lm logs NAME -f` for a continuous stream; Ctrl+C exits the viewer, not the trading engine.

Read [Bot management](BOT_MANAGEMENT.md) before pausing or stopping an instance. In particular, `lm stop NAME` means SOFT, not a process stop or position closure. Optional Telegram monitoring is described in [Configuration](CONFIGURATION.md).

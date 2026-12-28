# OKX Broker integration

Limaffeine is an independent, approved participant in the OKX API Broker program. Broker-tagged BUY and SELL fills and broker commission credits have been observed in live operation. The project may receive broker commissions from eligible tagged trading activity, supporting continued development of the free, MIT-licensed software.

## Configuration and opt-out

Fresh installations set `OKX_BROKER_TAG=79a884cba418BCDE` in the protected shared account file `/etc/limaffeine/account.env` (mode 0600). The code is public attribution metadata, not an API credential. Existing installations keep their configuration; maintenance does not inject or replace a tag.

**Use of the broker code is optional.** To disable Limaffeine attribution before first start, edit the account file with `sudoedit /etc/limaffeine/account.env` and set:

```dotenv
OKX_BROKER_TAG=
```

A configured value must contain 1–16 ASCII alphanumeric characters. An invalid value is rejected by the engine; use only an authorized code. The engine reads this setting at startup. Editing it does not change running engines or existing orders. For existing live installations, plan changes through the native maintenance procedure; never restart a fleet merely to change a tag.

## Attribution and limitations

For new order submissions to `/api/v5/trade/order`, the transport inserts the `tag` before serialization and signing. When empty, it omits the field. This does not modify attached TP fields or amend existing orders. The tag is not inserted indiscriminately into every API route.

Live observations do not establish attribution for every exchange-generated attached TP, amended order or execution path. Actual attribution, eligibility and commissions depend on OKX program terms and reporting. Limaffeine does not promise any particular trading fee, discount or rebate.

The software is self-hosted and does not take custody of funds or require withdrawal permissions. Users retain control over their credentials and funds. OKX Broker participation does not imply endorsement of the software or strategy by OKX.

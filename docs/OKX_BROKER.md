# OKX Broker integration

The engine supports an optional `OKX_BROKER_TAG` setting in the single protected `/etc/limaffeine/account.env`. It defaults to empty. A configured value must contain 1–16 ASCII alphanumeric characters. An invalid value is rejected by the engine; use only a code assigned or authorized for your integration.

At engine startup the value is loaded from the canonical account file. For new order submissions to `/api/v5/trade/order`, the transport inserts the `tag` before serialization and signing. When empty, it omits the field. This does not change the attached TP fields or amend existing orders. The tag is not inserted indiscriminately into every API route. Changing the file does not update running engines or previously placed orders.

This describes the implemented client behavior, not an exchange-side certification. No claim is made that every attached TP inherits attribution, that amendments preserve it, or that any actual broker rebates have been paid. Those questions require evidence from the authorized broker reporting and actual confirmed order/fill records. Do not infer attribution solely from a local order request or maker/taker percentage.

The software is self-hosted and does not take custody of funds. Limaffeine is an independent project and is not affiliated with, endorsed by or sponsored by OKX. Eligibility and program terms must be confirmed separately. Do not restart a live fleet simply to change a tag; plan and verify any approved change under the native maintenance procedure.

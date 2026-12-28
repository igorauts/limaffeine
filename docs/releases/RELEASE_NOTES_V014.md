# Limaffeine v0.1.4 — Startup Resilience

**Maintenance release — Startup Resilience & OKX Broker integration.**

A user-initiated launch no longer aborts immediately on an eligible temporary Reader or GET failure. The manager runs up to three separate strict read-only audit processes within the existing single 180-second deadline, pausing 2 and 4 seconds between failed attempts. Each attempt runs the instance's unchanged full reconciliation and financial validation.

- Reader IPC unavailability, quota/busy, rate-limit and opaque upstream errors are classified separately. The existing Reader protocol cannot identify the exact remote transport cause from its generic upstream error. Do not describe every upstream error as a network failure.
- Explicit invalid identity/snapshot, missing authenticated zero proof, unresolved reconciliation, unclassified exceptions, interruptions, unknown child exit codes, and timeouts without a proved complete audit remain fail-closed.
- The startup child rejects any exchange write or direct position GET. Reader scheduling and global quota are unchanged.
- The final explicit START confirmation remains mandatory; a recovered audit does not activate a bot by itself. Upgrade audits keep their original entrypoint.
- Maintenance release: engine remains v0.1.0. Existing engines and components require no restart for this manager-only behavior.

The startup-resilience manager was validated in a live maintenance deployment without a trading service restart. The engine already supports broker attribution; OKX API Broker approval, matching live fill tags and broker commission credits have been confirmed. Fresh installations now include the official broker code, with explicit commission disclosure and opt-out via an empty `OKX_BROKER_TAG`. Existing account files and engine bytes are unchanged. See [broker integration](../OKX_BROKER.md) for the limits of attribution.

**Every Drip Matters. Every Drop Counts.**

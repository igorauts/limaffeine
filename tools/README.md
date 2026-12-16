# Operator tools (not installed automatically)

Run from a reviewed source package. Existing VPS copies are not deleted or relocated by this package. The obsolete 230ms Reader audit tool has been removed; live Reader pacing remains 260ms with capacity 2. The retired shared installer and single-transition upgrader under tests/legacy/ are regression fixtures, not deployment paths.

`export_component.py funding|reader --out NEW_DIRECTORY` assembles verified copies from the canonical source files for later explicit deployment; it never writes an existing LIVE directory or restarts services.

## Offline release preflight (developer only)

For maintenance candidates the build CLI requires the verified parent ZIP and
its independently obtained SHA-256. The output is promoted only after the
real Publisher descendant Git check passes against a temporary local repository.
Keep the output outside the source tree. For subsequent engine releases also
supply the parent arguments; an initial release has no parent.

```sh
python3 -B tools/build_release_zip.py --out /path/to/candidate.zip \
  --parent-zip /path/to/published-parent.zip --parent-sha256 "$PARENT_SHA"
```

`check_release_delta.py` can repeat the check on already built, independently
pinned archives. This local rehearsal checks exact bytes/modes, history and Git
whitespace; it does not prove the actual remote parent commit or authorize a
LIVE deployment. The production Publisher retains its environment guard and
all remote checks. The test fixtures isolate Git/GH environment overrides and
user configuration; the system Git configuration remains subject to the guard.

## Publisher (developer only)

`publish_limaffeine.py` supports first publication, no-restart shared maintenance and controlled full-fleet engine rollout. It pins the exact ZIP,
repository name **and numeric repository ID**, release/engine identities and
release notes. Stage creates an initial or descendant commit and annotated tag locally and makes
only remote reads. Resume requires the stage receipt SHA256 and rechecks the
selected local proof (pristine installation or verified LIVE fleet) before writing. It never creates the repository, runs
trading tests, restarts services, overwrites a release or force-pushes.

The external JSON manifest (do not put the candidate SHA inside its own ZIP):

```json
{
  "schema": 1,
  "repository": "igorauts/limaffeine",
  "repository_id": 0,
  "mode": "initial-live",
  "candidate_sha256": "REPLACE_WITH_INDEPENDENTLY_VERIFIED_SHA256",
  "release": "0.1.0",
  "engine": "0.1.0",
  "title": "Limaffeine v0.1.0",
  "notes_path": "RELEASE_NOTES_V010.md",
  "notes_sha256": "REPLACE_WITH_REVIEWED_RELEASE_NOTES_SHA256",
  "parent": null
}
```

Example for the initial release layout only; zero repository ID and placeholder hashes are rejected. Current release notes are under `docs/releases/`; use the actual candidate path. The manifest must refer to the reviewed release notes in the exact candidate ZIP.
`--stage --manifest MANIFEST --candidate ZIP` with `initial-live` requires the
exact installed runtime, at least one active candidate-pinned engine, healthy
Reader/Watchdog/Telegram, running Combined Observers, active collector timers,
fresh verified R6 financial snapshots and matching read-only Funding proofs.
Completed, disabled terminal instances with confirmed terminal evidence and
guarded observers may remain untouched; their old dependency bytes need not
match the new release. Unknown files/instances/units still block, except for
the exact private, empty registration lock file. Stage and Resume pin the
boot, registry, active engine/process identities, terminal inventory, timers
and unit inventory; proof is rechecked before remote writes. No previously
published parent is required for the first release, and no synthetic deployment
receipt is accepted. The repository itself must still be empty before the
initial atomic push. For a pristine inactive installation, `initial-empty`
remains available with its original strict empty-registry proof. A registry
containing only stopped instances is not a LIVE proof; stopped nonterminal
instances remain blocked. No archive is deleted or upgraded.
`--resume /srv/limaffeine-publish-... --receipt-sha256 SHA --manifest MANIFEST
--candidate ZIP` is a separate publication action. GitHub authentication must
be configured separately. No tokens belong in the archive or manifest.
The Publisher uses native `gh api --paginate` REST array pagination (compatible
with GitHub CLI 2.46.0); no `--slurp`, separate jq, or CLI upgrade is required.
A failed request or malformed release inventory blocks publication.

For a subsequent **shared-only maintenance** release, set `mode` to
`active-fleet` and `parent` to the pinned published release/commit/asset SHA256.
Reader/Funding restarts, arbitrary component maintenance restarts and launcher/systemd
changes are deliberately blocked: they require a separate deployment-proof contract.
The controlled full-fleet engine rollout mode is described below.

1. Before any shared install, from the independently SHA-verified candidate
   extraction, run `python3 -B tools/publish_limaffeine.py --capture-before
   --manifest MANIFEST --candidate ZIP --parent-candidate PUBLISHED_PARENT_ZIP`.
   Capture checks the installed parent bytes, actual current fleet, R6 and
   Funding; it prints a private receipt path and SHA256. No GitHub operations.
2. Separately perform the approved native shared installation (publisher never
   installs or restarts anything). Save the actual preflight and postflight
   output. Do not recapture after deployment to bypass a failed proof.
3. Stage and Resume as above, adding `--deployment-receipt BEFORE_JSON
   --deployment-sha256 BEFORE_SHA` to both. The current fleet, boot, registry,
   terminal guards and protected service identities must match the capture.
   The latest native shared attempt must begin after capture, complete on the
   same boot, and attest the candidate manifest. Parent Git/ZIP and exact
   descendant tree are independently verified. Stage only reads GitHub.
   Resume rechecks proof before remote writes and after remote verification.

`--audit-active` accepts `initial-live` or `active-fleet` and is read-only local current-state audit, not authorization.
A maintenance receipt attests deployed bytes and unchanged protected process
identities, not a claim that every changed Python module was re-imported by
an existing process. Empty-fleet proof is not LIVE trading evidence. Actual systemd/GitHub integration must be verified for the selected publication mode; never bypass the proof or republish after a remote success.

### Controlled engine rollout (OFFLINE-tested contract)

Use the same `active-fleet` manifest with `release == engine`, strictly newer
than the published parent engine. Before any deployment, capture the exact
parent ZIP and active fleet using `--capture-before`, retaining the printed
receipt SHA independently. A current fleet audit alone does not authorize
publication. This supported mode requires all active bots to reach the target
engine, even if they started on different attested engine versions. Terminal
bots are not upgraded. No implicit or bulk restarts are performed.

- Install shared runtime using the separate reviewed native updater, with its
  existing explicit package SHA and engine/instance arguments.
- Use its separate `telegram` action with `--rollout-proof`. The candidate
  must declare the existing Telegram shared-reload gate; its startup proof
  and import preflight remain mandatory before upgrading bots.
- Execute the native `bot` action individually with `--rollout-proof`,
  `--confirm-live-stop` and the exact old engine for that instance. BTC is last
  (determined by instrument, not bot ID). No next instance on failed audit or
  failed startup. The publisher does not execute the rollout.
- Each opt-in action writes a new private native attempt before the stop/restart
  and a durable completion only after native success. The completion binds
  the attempt SHA, target ZIP/manifest, new identity and completed GET-only
  audit (engine only). No secrets or exchange response body are written.
- Stage and Resume use the same pinned `before.json` and SHA as maintenance.
  The publisher requires one successful nonoverlapping transition per active
  bot and Telegram, shared activation before Telegram, no missing or repeated
  attempts, unchanged boot/registry/terminal inventory and unchanged protected
  Reader/Watchdog/Observers/other service identities. Recheck fresh R6/Funding,
  runtime source, native Telegram startup gate and all receipts on publication.

This does not authorize single-instance/canary-only publication, partial engine
rollout, arbitrary component restarts, Reader dependency changes, Funding or
systemd/launcher changes. A missing/failed receipt blocks publication, never
triggers a restart or automatic recovery. The engine receipt proves native
GET-only audit and heartbeat success, not a guarantee of successful trading;
real systemd/OKX integration remains required before production use.

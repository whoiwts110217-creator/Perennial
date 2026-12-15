# Perennial 0.8.0

Software that sustains software, through preservation, repair and renewal under owner control. Independent sibling project to Life Bringer; local diagnostic integration available. Earlier sections retain historical version notes.

Requires Python 3.10+ (tested on 3.13.5) and `pip install -r requirements.txt` for encrypted backup features.

```sh
python demo.py
python -m unittest discover -s tests -v
```

The demonstration creates and deletes a temporary SQLite database, with a randomly generated owner token and simulated editor state. It does not touch other software. The library supports explicitly registered JSON state, owner-authorized writes and checkpoints, checksum verification, expiring single-use restore approvals, explicit cancellation, automatic preservation of valid pre-restore state, and transactional recovery. Corrupt current state is not checkpointed. A restore preserves the current active/dormant mode. Stopped state prevents restore and writes; explicit owner mode changes are required. Purge deletes live state and stored checkpoints from the logical database, revokes outstanding plans, and retains a tombstone and event metadata to prevent accidental recreation. It is not secure erasure.

## Security boundary
Local prototype, not a security sandbox against malicious Python code or direct database access. Use an owner-controlled directory and a random secret token, not the test token. The token verifier is salted PBKDF2-HMAC-SHA256. No remote API, file scanning, arbitrary command execution, background service, or automatic startup. SHA-256 detects inconsistent state; a privileged attacker can alter both content and checksum or rewrite the database. SQLite triggers prevent ordinary journal update/delete but not privileged tampering. In-database checkpoints alone do not survive database loss. The optional portable backup module below addresses local database loss; offsite storage and disk-loss protection require separately managed media. Logical purge cannot guarantee removal from SQLite free pages, WAL, backups, or storage media. The journal retains app IDs and event metadata. Snapshot retention, aggregate storage quotas, multi-process stress testing, offsite backup, version migration, OS isolation, and adapter integration are future work.

## API workflow
`Perennial(path, owner_token)` opens or initializes a database. Use `register`, `write`, `checkpoint`, `checkpoints`, `status`, and `read`. `plan_restore` only proposes; `confirm_restore` requires the approval nonce and owner token. `cancel_restore` revokes a pending plan. `set_mode` permits active/dormant/stopped. `purge(..., confirm=True)` deletes the logical content. `journal` returns ordered event metadata. `close` releases the database. The caller supplies a path and manages permissions, token storage, and lifecycle.

## Portable backup and recovery (0.2.0)

Run `python backup_demo.py` for a complete simulated loss drill. `backup.py` uses SQLite's online backup API, verifies database and state integrity, removes pending approvals in the copy, and publishes a bounded portable JSON package with SHA-256 checksums and HMAC-SHA256 authentication. Supply a separately stored random 32-byte key (for example `secrets.token_bytes(32)`) and the owner token. Backups contain readable state and owner password verifier; **not encrypted**. Store in a restricted directory on independently managed storage. Do not reuse test secrets.

```python
from backup import create_backup, inspect_backup, recover_backup
# p is an open Perennial instance; token and key are owner-managed secrets.
create_backup(p, token, key, backup_path)
manifest = inspect_backup(backup_path, key)
# Review the manifest and historical-state implications before approving:
recover_backup(backup_path, new_database_path, token, key,
    expected_package_sha256=manifest['package_sha256'],
    acknowledge_historical_state=True)
```

Recovery requires the exact reviewed package digest and explicit acknowledgment. It refuses existing destinations or SQLite sidecars, clears all approvals, preserves stopped/dormant/deleted modes from the backup, sets historical active apps to stopped, and records recovery. It never launches software. Owner explicitly resumes each app if appropriate. Older backups can contain state deleted or stopped AFTER they were created; they cannot prove the latest owner intent. Review against separately retained owner decisions and remove obsolete backups under explicit owner control. No automatic retention or purge of backup files is implemented. Package cap is 46 MiB; database cap is 32 MiB (checked after taking a temporary snapshot). No aggregate storage quota or encryption yet. HMAC assumes secret key integrity; it does not prove freshness. Publication uses same-directory temporary file + fsync + hard link, and fails closed on unsupported filesystems. Requires a trusted local directory with exclusive control of the target and sidecar paths; not a hostile-directory sandbox. Directory fsync/power-loss durability and Windows compatibility have not been tested. Schema 1 only; unsupported versions are rejected, not migrated. No automatic recovery or deployment.

## Tests

`python -m unittest discover -s tests -v` — 43 passing tests (25 retained, 18 new). See test-results.txt and backup-demo-results.txt. Previous source and ledger history retained; this archive does not establish permanent repository storage.

## Next checkpoint

Design explicit backup inventory and retention with owner-controlled purge, encryption at rest with key management, and a simulated adapter handshake with Life Bringer. Test cross-process recovery and Windows compatibility before real application integration.

## v0.3.0: encrypted preservation and assisted diagnosis

Install the new dependency into an isolated Python environment: `python -m pip install -r requirements.txt`. Run all tests with `python -m unittest discover -s tests -v`. Tested with cryptography 46.0.4 on the local Linux sandbox.

- `encrypted_backup.py`: create/inspect/recover AES-256-GCM packages (`.penc`). Supply a distinct random 32-byte recovery key per installation and store it separately; losing it prevents recovery. Uses purpose-separated HMAC-derived keys and random 96-bit nonces. Recovery requires the owner token, exact encrypted-package hash and historical-state acknowledgment. Recovered apps stay stopped. Existing v1 plaintext/HMAC packages remain compatible through `backup.py`.
- `retention.py`: authenticated inventory and dry-run candidates based on file modification time (not a trusted creation timestamp). Explicit `delete_candidate(..., confirm=True)` for a single basename and exact hash; retains at least `keep` authenticated backups for the same key. Use a dedicated private directory with one installation/key and no concurrent writers or retention processes. Symlinks and hardlinked files are skipped. Deletion is not secure erasure. The request and completion events bracket the filesystem action; a crash can leave a request without a completion event. This is not an atomic database/filesystem transaction.
- `health.py`: read-only state/checkpoint integrity report, with an eligible restore suggestion. `propose_repair` returns a normal expiring restore plan; owner must separately invoke `confirm_restore`. Stopped apps are never proposed for repair. This repairs simulated JSON state, not executable code.
- `cooperation.py`: read-only simulated Life Bringer assistance message; no transport, delegated execution, or actual Life Bringer connection. Does not grant authorization.
- `tests/test_v3.py`: 22 tests including a separate Python process restoring an encrypted backup after primary DB deletion.

Limitations: live SQLite files and temporary SQLite backup/recovery copies remain plaintext; use encrypted local storage when appropriate. The encrypted portable package provides confidentiality, not protection against privileged local attackers. The trusted directory assumption means retention does not protect against concurrent hostile filesystem modification. Historical backups can retain deleted data; no offsite/physical storage, secure erasure, production isolation, live integrations, or Windows execution verified. No network access or external application modifications were performed. Source persistence is the versioned archive, not a permanent repository. Previous test/demo results refer to earlier checkpoint versions where noted.

## v0.4.0 — cooperative diagnostics and redundant recovery

This checkpoint extends v0.3.0. All operations remain opt-in and local; no
real applications, external services, or production systems were accessed.

- `dependencies.dependency_report(p, owner_token, graph)` accepts a caller-supplied
  dependency graph of up to 100 registered simulated components. It diagnoses
  all components in one database transaction, distinguishes a component's own
  integrity from dependency availability, and reports a topological review order.
  Cycles, missing/deleted components and duplicate dependencies are rejected.
  Stopped components are not repair candidates; dormant components are unavailable.
- `redundancy.replicate(p, owner_token, recovery_key, source, destination,
  expected_sha256, confirm=True)` copies the exact authenticated encrypted package
  without replacing files. `recover_from_replicas(paths, destination, owner_token,
  recovery_key, expected_sha256=..., acknowledge_historical_state=True)` chooses
  only an authenticated copy of that explicitly approved package, skipping missing
  or damaged copies; it does not silently fall back to an earlier revision.
  Restore still checks the owner and starts no apps. Use private, trusted directories
  and preferably distinct physical storage; the test uses one filesystem.
- `diagnostic_service.py` is a compatible extension of the bundled, unchanged
  Life Bringer v0.3.0 source (`life_bringer_v3/`). Its new `/diagnostic-review`
  endpoint accepts authenticated, bounded boolean integrity flags only. It returns
  a deterministic tally and a polite review recommendation, not a repair command.
  The existing `/hello` and other original API routes remain available.
- `live_cooperation.request_review(p, owner_token, graph, port=..., peer=...,
  credential=..., confirm=True)` explicitly authorizes a local diagnostic request.
  It sends no application state, component names, Perennial owner token, or recovery
  key; stopped components are omitted. It contacts no service when no eligible
  integrity failure exists. The HTTP client is fixed to 127.0.0.1 and does not
  follow redirects or use proxies. It never acts on a reply or grants restore rights.
  The original Life Bringer `/hello` route can sweep its own expired leases.

### Test and run

Install `requirements.txt` in an isolated environment, then:

```sh
python -m unittest discover -s tests -v
```

The `test_v4.V4.test_real_process_review` and `test_replica_fallback_after_multiple_losses`
tests are executable demonstrations. To run the diagnostic server manually, first
provision a dedicated simulated peer with
`python life_bringer_v3/local_api.py register --db /your/sandbox/lb.db --peer perennial`
(save the returned credential privately), provide a random 32+ ASCII-character
`LB_WORKER_TOKEN` via your local environment, and run
`python diagnostic_service.py --db /your/sandbox/lb.db --port 8765`.
Use a trusted local host only. The peer credentials are not TLS-protected;
localhost alone does not defend against a malicious local process. Do not reuse
production credentials. Stop the service explicitly when finished.

### Limitations / next checkpoint

The graph is supplied per call, not discovered or persisted. Health checks are
manual; scheduled monitoring, executable regeneration and real application
adapters are not implemented. The diagnostic endpoint does not run an AI model
or inspect software content. The replica operations assume trusted paths and no
hostile concurrent modification; copies have no independent key lifecycle or
physical durability guarantee. Live and temporary SQLite files remain plaintext.
No permanent repository or Windows verification has been established. See
`test-results.txt` and the append-only development ledger for test evidence.

## Persistent graphs, foreground monitoring and source reconstruction (0.5.0)

Run `python continuity_demo.py` for a reproducible two-component corruption
and reconstruction drill. Run `python -m unittest discover -s tests -v` for the
98-test regression suite. No external services are necessary.

```python
from dependencies import save_graph, stored_report
from regeneration import review_source, stage_source
# p and token are an authorized local Perennial instance and owner token.
p.register(token, 'core', {'kind': 'source-text', 'source': 'print("hello")\n'})
snapshot = p.checkpoint(token, 'core')
p.register(token, 'ui', {'ready': True})
save_graph(p, token, {'core': [], 'ui': ['core']}, expected_revision=0)
report = stored_report(p, token)
# After reviewing exact component/checkpoint/source hashes and revision:
review = review_source(p, token, 'core', snapshot)
stage_source(p, token, 'core', snapshot, '/trusted/sandbox/review.txt',
             approved_review=review, confirm=True)
```

Graph changes require owner authorization and expected graph revision (0 for
initial save). Saved graphs are hashed and survive restart and encrypted backup
recovery. Reads validate their structure and hash. A deleted referenced app
causes a fail-closed error until the owner updates the graph. No automatic
application discovery or repair. A hash alone is not privileged tamper protection.

For foreground health monitoring of an existing sandbox DB, supply the owner
credential in the local `PERENNIAL_OWNER_TOKEN` environment variable and run:

```sh
python monitor.py --db /trusted/sandbox/app.db --interval 1 --samples 60
```

The monitor emits JSON on changes only and exits after the selected sample count
or SIGINT/SIGTERM. The Python API also accepts a cooperative stop event. No
installation, daemon, auto-start, network transmission or repair takes place.
The health polling operation does not mutate application state or journal, but
opening the database uses the normal Perennial initialization (including SQLite
schema checks and WAL mode). Monitor output contains component IDs, revisions and
health metadata; protect output and credentials. Polling is bounded and fail-closed
on an invalid graph or authentication failure. It is not an OS-level sandbox.

Source reconstruction is deliberately limited to owner-registered source-text
snapshots, not arbitrary executable files. It verifies the source/checkpoint hash
and app revision, requires explicit confirmation and current owner credentials,
refuses stopped/deleted components and existing destinations, and writes only a
new `.txt` review file. It never executes, imports or deploys the source or changes
the original application. The caller chooses a trusted, exclusive destination;
this is not a defense against hostile directory changes or privileged local users.
The review is a reusable comparison record, not a single-use expiring restore
nonce. Staging creates a separate file, not a transactional live repair, and the
file publication is not recorded in the SQLite event journal. Retain the returned
receipt separately if needed. The sample source is trivial, not an actual rebuilt
application. Full executable repair, Spider integration and broader Life Bringer
work delegation remain pending. No automatic background task was installed.

See `test-results.txt`, `continuity-demo-results.txt`, and `evidence/` for actual
run logs; the ledger records checkpoint ancestry. No permanent repository or
Windows testing was performed in this cycle. All operations were local and used
simulated software only. Existing limitations on backup storage, key management,
plaintext live databases, and local HTTP remain in force.

## v0.6.0 — behavior-validated repair

`validated_repair.py` supports only simulated source-text components of the form `def transform(x): return x + 1`, with bounded integer arithmetic (+, -, *, unary minus). It interprets a small checked AST, never uses Python eval/exec, and does not install or execute arbitrary source. The owner must set the component dormant, supply 2–16 distinct input/output cases, review the exact checkpoint and current state hashes, then explicitly confirm. Repair revalidates within one SQLite transaction, invalidates older restore plans, preserves intact pre-repair state as a rollback checkpoint, and stays dormant. Rollback requires a fresh review and confirmation against that checkpoint. Corrupt prior bytes are not saved as a valid rollback. The review is an exact-state comparison rather than a time-limited or signed approval. This is not an OS sandbox, an arbitrary executable repair system, or a production authorization boundary. Older APIs remain available and do not require behavioral validation.

Run `python repair_demo.py` to reproduce the simulated repair and rollback. Run `python -m unittest discover -s tests -p test_v6.py -v` for the new tests. The combined regression run was interrupted after 79 successes, and the v4/v5 groups were rerun separately. All 111 distinct tests were observed passing across those runs; see `evidence/v0.6-*.txt`. No complete combined v0.6 run was obtained. No external software was modified.

## v0.7.0 — record validation and ecosystem health

Extends the recovered v0.6.0 source. `review_repair` / `apply_repair` accept
`validator='record-transform-v1'` for source-text containing a restricted JSON
format: `{"format":"record-transform-v1","operations":[{"op":"trim","field":"name"}]}`.
Supported operations are trim, rename, select and default, on bounded flat
records. Supply 2–16 distinct owner-selected input/expected-output cases. No
arbitrary code or OS operations are executed. The previous arithmetic validator
is still the default. Repair is transactional, requires dormant mode and an
exact review plus explicit confirmation, and never resumes the component.

`ecosystem.report` computes aggregate health from the saved dependency graph.
`export_health` requires explicit owner confirmation and a separately provisioned
32-byte key; it emits a short-lived HMAC-authenticated aggregate-only envelope.
`receive_health` is a simulated Spider-side decoder, not a live Spider connector.
It checks schema, routing, authenticity, age and a caller-owned in-memory replay
cache. It has no repair/command dispatch authority. Use a trusted local process
and private key; HMAC does not encrypt data, replay cache is not persistent and
there is no cross-process replay guarantee or clock synchronization mechanism.
No external software is accessed. No installed service or production security is claimed.

Run `python ecosystem_demo.py` for a simulated corruption, authenticated health
exchange, behavior-validated repair and explicit resume. Run
`python -m unittest discover -s tests -v` for the suite. See the current
`test-results.txt` and raw logs under `evidence/` for exact test outcomes.

## v0.8.0 — durable health inbox and independent emitter

`durable_receiver.py` provides an explicitly provisioned local SQLite inbox for v1 aggregate health messages. `health_agent.py` emits authenticated messages on changes and at a configurable heartbeat interval, with explicit sharing confirmation, bounded samples and signal-based stop. It does not scan, repair, or launch other software. Run `python durable_demo.py` for a temporary-database, separate-process demonstration using randomly generated credentials. The test rejects the exact same signed message after the receiving process restarts.

For a trusted local sandbox, provision a dedicated random 32-byte key through `PERENNIAL_HEALTH_KEY` (64 hex characters) and the existing owner token through `PERENNIAL_OWNER_TOKEN`. Keep secrets out of logs and shell history. Use `python durable_receiver.py init --db inbox.db` once, `python health_agent.py --db app.db --confirm-share --samples 1` to emit a single message, `python durable_receiver.py receive --db inbox.db` to accept a single JSON message via stdin, and `python durable_receiver.py status --db inbox.db` to inspect the aggregate. Use a trusted owner-controlled directory. The receiver will not silently create a missing inbox or replace an existing one. No network listener or service is installed.

The receiver validates HMAC, routing, counts, timestamp and nonce before atomic acceptance, stores the latest aggregate and accepted count, rejects replay across restart and concurrent connections, bounds the replay cache to 4096 entries, and rejects clock rollback relative to its last accepted message. Old messages expire after 60 seconds. Reports older than the latest accepted issuance time are rejected; reports issued within the same second are not strictly ordered. Replay guarantees depend on trusted storage, key and clock; restoring an old inbox or deleting/reinitializing it can erase replay history. No transport encryption, key rotation, cross-host trust, or actual Spider integration. HMAC authenticates shared-key holders, not a uniquely identified executable. The agent is a foreground process, not an installed service. The earlier Life Bringer adapter is unchanged.

Verification: 133 previous tests passed in 53.825 seconds; 18 new tests passed in 7.957 seconds, in separate completed runs. The previous suite emitted an unclosed SQLite connection ResourceWarning; no test failed. Full output is in `evidence/v0.8-baseline.txt` and `evidence/v0.8-new-tests.txt`. `durable-demo-results.txt` contains the actual independent-process demonstration. Permanent repository storage is not established.

## v0.9.0 — coordinated recovery and health history

`group_repair.review_group(p, token, requests)` accepts a mapping of 2–16 component IDs to objects with `checkpoint`, `vectors`, and `validator`. The existing saved dependency graph is required. Selected components must be dormant; their transitive dependents must be dormant or stopped. The review binds the graph version and hash, all registered graph members' modes, revisions and current state hashes, selected checkpoint hashes and owner-provided behavior tests. `group_repair.apply_group(p, token, requests, approved_review=review, confirm=True)` revalidates and commits in dependency order in one SQLite write transaction. If any step fails, all changes, including repair journal entries and rollback checkpoints, are reversed. Existing individual repair APIs continue to work. Successful repairs remain dormant; explicit owner action is required to resume. A later group rollback uses new reviews and valid prior checkpoints; corrupted prior bytes are not checkpointed, so complete post-commit rollback is not always available. This is simulated DB recovery, not an OS or application transaction. Validation tests are limited and do not establish semantic compatibility of cooperating components. No arbitrary source execution occurs.

`python group_demo.py` runs a failure-injected group repair followed by a successful retry and explicit owner resumption. Output is in `group-demo-results.txt`.

The authenticated local receiver now atomically records each newly accepted aggregate health report in `health_history` alongside nonce and latest-state changes. `python durable_receiver.py history --db inbox.db --after 0 --limit 100` reads pages of up to 500 entries using the existing receiver key. Upgrading an existing inbox preserves its accepted counter and latest report, but earlier reports not recorded by v0.8 are explicitly counted as unavailable rather than reconstructed. The history is not encrypted, tamper-proof, or subject to automated retention; it grows as messages are accepted. No new external communications, UI, or live Spider integration were added. The Life Bringer adapter remains unchanged. The previously observed test connection leak was fixed by explicitly closing the diagnostic test's SQLite connection.

Verification: all 151 previous tests and all 18 new tests passed in two separate completed runs (66.163s and 13.946s). No ResourceWarning was observed in the regression run. See `test-results.txt` and `evidence/v0.9-*.txt`. The next checkpoint should prioritize health history retention, a local read-only control panel and Life Bringer adapter compatibility. No permanent repository storage or external deployment has been established.

## v0.10.0 — Bootstrap inventory and continuity handoff

Run `python bootstrap.py path/to/project.zip --output handoff.json` in this directory. Optionally supply `--expected-sha256` from a separately trusted source. This read-only importer inventories a bounded ZIP archive, records file digests, classifies common source/test/dependency files and preserves recognized UTF-8 handoff/history documents (e.g. START-HERE.md, REJOIN.md, AGENTS.md, README.md). It generates a structured JSON handoff with missing-category indicators and explicit non-execution flags. It does not extract, execute, install or send archive contents. It does not interpret instructions semantically, verify their authority, verify that a test actually ran, recover absent files or reconstruct a runtime. Keep the original archive with the report; the report is not a complete backup. Hash comparison verifies identity only relative to the supplied digest, not publisher authenticity. Reports may contain sensitive text; keep them private. Use a trusted output directory. ZIP only; 64 MiB archive, 128 MiB total expanded, 16 MiB per file, 4096 entries, 256 KiB per note, 2 MiB cumulative note text. Non-UTF-8 and oversized recognized notes are listed as gaps. This bounded implementation is not a general hostile-input sandbox. No real application or external service was modified.

Tests: `python -m unittest discover -s tests -p test_v10.py -v`. The previous 169 tests and 17 new tests passed separately. See evidence/v0.10-baseline.txt and evidence/v0.10-new-tests.txt. A real Life Bringer v0.4.0 source archive was inspected locally; evidence/life-bringer-bootstrap.json preserves the generated report. No imported instructions or code executed.

## v0.11.0 — project memory and comparative handoffs

`project_memory.py` imports bounded ZIP reports into a local SQLite observation ledger. Project and checkpoint labels are operator supplied, unique within a project, and ordered by ingestion, not independently verified project chronology. Ordinary SQL updates/deletes are blocked by triggers; a trusted database administrator can bypass them. Stored report hashes detect accidental changes, not an attacker who can change both report and hash. Original ZIPs must be retained separately. Reports and database contain potentially sensitive project text and are not encrypted.

Example (explicitly selected local archives, no external access):

```sh
python project_memory.py --database memory.db --project "Life Bringer" ingest old ../life-bringer-0.3.0.zip
python project_memory.py --database memory.db --project "Life Bringer" ingest new ../life-bringer-0.4.0.zip
python project_memory.py --database memory.db --project "Life Bringer" timeline
python project_memory.py --database memory.db --project "Life Bringer" handoff old new --strip-root --output comparison.json
```

Use `--expected-sha256` on ingest when an independently trusted archive digest is available. `--strip-root` is an explicit choice for archives with a single enclosing directory; without it, exact archived paths are compared. Added, absent, changed and unchanged files are determined by path and SHA-256, not semantic code analysis. An absent file is not proof of deletion or loss. New handoff files refuse overwrite.

The candidate extractor identifies Markdown checkboxes, selected section bullets, inline `Next:` statements, simple imperative/negative directive pairs and structured JSONL version records. Each candidate retains archive digest, path, original line number and text; legacy `LEDGER.txt` is now also preserved as history. Candidate conflicts (including changed task status) require owner review and may be ordinary historical progress rather than contradictions. The parser is not exhaustive, does not interpret arbitrary prose or resolve instruction precedence, and does not execute anything from imported documents. All material remains untrusted data. Candidate limits and archive text omissions are explicitly reported. No semantic model, source-level merge, environment reconstruction, secure erasure, or real application repair is claimed.

Evidence: 186 previous tests completed successfully (86.427s), 20 new tests completed successfully (4.938s), and the 17 bootstrap regression tests passed again after adding legacy ledger classification (2.420s). 206 distinct tests passed across these runs. `evidence/life-bringer-comparison.json` compares actual v0.3.0 and v0.4.0 archives: 3 added, 3 changed, 8 unchanged, 0 absent, 0 heuristic conflict groups. The latest README next step is extracted verbatim in its source line. No external systems modified. Permanent repository storage is unverified.

## v0.12.0 — review-only continuity packages

Run `python continuity_package.py plan --spec spec.json --output plan.json` with a JSON spec containing `base: [path, trusted_sha256]`, `donors: [[path, trusted_sha256]]`, `selections: {relative_path: donor_index}`, and optional `strip_root: true`. Review candidates and exact file provenance. Update selections and generate a new plan if necessary. Run `python continuity_package.py build --spec spec.json --approved-plan-sha256 HASH --output recovery.zip` using the reviewed plan hash. Verify with `python continuity_package.py verify --package recovery.zip --approved-plan-sha256 HASH`. The package has a project directory and a provenance manifest; it does not embed original archive bytes or execute anything. Existing files cannot be replaced. Original archives should still be retained. Trusted digests must be recorded independently; they do not authenticate an unknown archive by themselves. Use on copies of authorized projects only. Packages are not encrypted.

Release readiness requires Windows installation, environment reconstruction, real-project application testing, a usable interface, secure storage, documented security review, and rollback. No production readiness claim.

## v0.13.0 — verified staging and executable recovery drill

`recovery_stage.py` verifies a continuity package against separately reviewed plan and package SHA-256 digests, snapshots the exact package bytes, and stages regular files into a new directory. Existing destinations are refused. Failed staging removes the newly created directory. The stage check reports missing, altered, unexpected regular files and symbolic links. It does not run imported code, install dependencies, preserve executable permissions, or modify an existing project. Use a trusted exclusive parent directory; this is not protection against concurrent hostile filesystem mutations, nor is publication atomic across machine crashes. The package and staged files are unencrypted.

```sh
python recovery_stage.py recovery.zip --plan-sha256 PLAN --package-sha256 PACKAGE --destination fresh-project
```

`verified_recovery_demo.py` is a deliberately narrow reproducible drill for the known Life Bringer 0.4.0 archive (SHA-256 pinned in source, matching prior v0.12 evidence). It removes three source modules from a temporary copy, recovers them using the original archive, stages all 14 files, compares every original byte, creates a fresh Python virtual environment without pip, and explicitly runs the known project's unittest suite with a minimal environment inside a Linux user/network namespace containing only loopback. The original archive is not modified. The demo fails closed if namespace tooling is absent or fails; no generic archive execution or imported command execution is supported. The namespace does not isolate the filesystem, and this must not be used to run untrusted code. Use only on an authorized copy in a disposable environment. The demo requires Linux `unshare` and `ip`, Python venv support, the exact historical source archive, and explicit consent:

```sh
mkdir drill-evidence
python verified_recovery_demo.py ../life-bringer-0.4.0.zip --evidence drill-evidence --confirm-known-source-tests
```

Actual evidence: 67 focused Perennial tests passed (55 previous bootstrap tests plus 12 new staging tests; 236 tests in total suite, not all rerun). All 54 recovered Life Bringer tests passed in the fresh Python 3.13.5 environment, including loopback service and worker tests. The 14 staged files remained byte-identical after testing. See evidence/v0.13-bootstrap-regression.txt, evidence/v0.13-life-bringer-tests.txt and evidence/v0.13-recovery-drill.json. The original Life Bringer source is a standard-library-only prototype, so this is not proof of dependency installation or arbitrary environment reconstruction. Windows, management UI, filesystem sandboxing, dependency locking, production security, and permanent repository storage remain unverified. No external systems accessed or modified.

## v0.14.0 — offline Python dependency reconstruction

`offline_dependencies.py` stages a reviewed set of locally supplied, SHA-256-pinned universal `py3-none-any` wheel files. It refuses URLs, traversal, source distributions, platform-specific wheels, duplicates, missing files, changed hashes, unapproved plans and existing destinations. It writes a local hash-locked requirements file; it does not inspect dependency metadata, resolve dependencies, install, or execute packages. File hashes establish identity relative to trusted input, not safety. Only use a trusted exclusive source and destination directory.

Example lock (replace the illustrative digest with an independently trusted SHA-256):

```json
{"schema":"perennial.wheel_lock.v1","wheels":[{"filename":"demo-1.0-py3-none-any.whl","sha256":"0000000000000000000000000000000000000000000000000000000000000000"}]}
```

```sh
python offline_dependencies.py wheels.json source-wheelhouse
python offline_dependencies.py wheels.json source-wheelhouse --approved-plan-sha256 REVIEWED_HASH --destination staged-wheelhouse
```

`offline_recovery_demo.py` is a separate opt-in drill for four exact, locally provisioned wheels (latexminted, latex2pydata, latexrestricted, Pygments). It creates a disposable venv under a Linux user/network namespace with only loopback, installs the root alone using pip with no index and no dependency fetching, verifies that pip check detects all three missing requirements, then installs the complete hash-pinned set and verifies pip check, exact installed versions, imports and syntax highlighting. The original wheel bytes remain unchanged. The venv is removed at the end. No archive-provided command is executed. Requires local exact wheels (not distributed in this source archive), Python venv with pip, Linux unshare and ip, and explicit consent. The wheel set hashes are pinned in the drill. This is not filesystem isolation; do not run untrusted packages.

```sh
mkdir offline-evidence
python offline_recovery_demo.py /path/to/known/wheels --evidence offline-evidence --confirm-known-wheel-execution
```

Evidence: 15 new tests and 82 focused bootstrap/dependency tests passed; 251 tests are present across the full suite, not all rerun. The separate known-package drill detected three absent dependencies, restored four distributions, passed pip check and a functional smoke test. See evidence/v0.14-*. No network downloads, external application modifications or production deployment. General dependency resolution, native wheels, JavaScript, full application testing of dependency-heavy projects, Windows, filesystem sandboxing, durable repository and release readiness remain pending.

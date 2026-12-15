# Perennial v0.16.0 — Python environment reconstruction
Private development checkpoint, not a practical release. Extends v0.15.0 without changing any previous file contents. Python 3.10+ with pip/venv support. This is a narrow adapter for trusted local Python virtual environments, not an arbitrary dependency resolver or installer.

## Capture and restore a disposable environment
Use a trusted, quiescent dedicated venv without editable packages, a trusted private wheel directory and a separate private output directory. Do not point this at an active workspace, arbitrary imported executable or untrusted wheel. Running a Python interpreter and installing wheels can execute code; the adapter is not a sandbox. No live project changes, admin privileges or external service access are required. Only local, explicitly hash-pinned `py3-none-any` wheels are supported. The supplied wheel lock must match every installed distribution except pip; pip is supplied by the matching interpreter's venv seed. A pip-only venv may use an empty lock. The wheel artifacts must be acquired and reviewed separately. Never infer authenticity from a digest alone.

Wheel lock schema (example, substitute real reviewed filenames and SHA-256 values):

```json
{"schema":"perennial.wheel_lock.v1","wheels":[{"filename":"demo-1.0-py3-none-any.whl","sha256":"REPLACE_WITH_ACTUAL_64_HEX_SHA256"}]}
```

From extracted source, illustrative Windows commands (not tested on Windows):

```cmd
py -3 python_environment.py capture C:\private\original-venv\Scripts\python.exe C:\private\wheel-lock.json C:\private\wheels C:\private\environment.json --confirm-trusted-python
py -3 python_environment.py rebuild C:\private\environment.json C:\private\wheels C:\path\to\matching\python.exe C:\private\recovered-environment --approve REVIEWED_MANIFEST_SHA256 --confirm-trusted-execution
```

Read environment.json and compare its wheel digests with separately trusted records before supplying the manifest digest printed by capture. The matching base interpreter is an absolute path, not a command name. Use a separately retained manifest and wheelhouse; do not destroy your original venv. Capture records interpreter version/build, platform, architecture, ABI, base executable hash, installed distribution versions and wheel plan digest; runs pip check; checks the observed inventory again. Rebuild refuses stale approvals, missing/extra/wrong-version packages, wrong artifact hashes, incompatible interpreter identity or an existing destination. It creates a new venv and installs only the reviewed local hash-pinned wheel set (`--no-index --no-deps --require-hashes`). The final inventory must match exactly and pip check must pass. Check `receipt.json` and absence of `INCOMPLETE`; run separately reviewed project-specific validation before use. A failed/interrupted operation may leave a partial directory; retain evidence, do not retry into that directory, and do not use a partial venv. Rollback is keeping the original and discarding the new directory only after review. Do not move venv directories.

## Actual evidence
- `evidence/v0.16-environment-tests.txt`: 7 focused tests; `evidence/v0.16-regression.txt`: 99 targeted v0.10–v0.16 tests passed. Not the full historical suite.
- `evidence/v0.16-environment-drill.json`: installed four real, previously pinned upstream wheels in a disposable baseline environment, captured its environment manifest, removed only the temporary baseline environment, rebuilt a new environment, confirmed exact package versions including pip, ran pip check, and matched pre/post functional smoke output (imports and syntax highlighting). Source wheel hashes unchanged. Actual Linux user/network namespace with loopback only; not filesystem isolation. The generic adapter uses pip's no-index option but does not establish OS network isolation on its own. The drill uses locally provisioned TeX Live wheels, which are not bundled here. Repeat only with the exact known hashes recorded in offline_recovery_demo.py, an appropriate trusted Linux interpreter and network namespace support:

```sh
unshare -Urn sh -ec 'ip link set lo up; test "$(ip -o link show | wc -l)" -eq 1; exec "$@"' sh /usr/bin/python3 -B environment_recovery_drill.py /path/to/known-wheels /private/new-evidence.json --confirm-known-wheel-execution
```

- First runtime attempt was rejected because the interpreter version/build identity differed despite equal major/minor/patch; the matching system Python passed. First targeted regression run exposed a mock exhaustion on a repeat destination; code now rejects existing destinations before probing the interpreter, rerun passed. Earlier records retained.

## Boundaries
The lock describes observed versions and chosen wheel bytes, not proof that every installed baseline package file originated from those wheels. It does not capture native wheels, platform SDKs, shared libraries, OS configuration, full package dependency graphs, environment variables, compilers, JavaScript, databases, game engines, external services, original interpreter installer or credentials. No publisher signatures, native Windows execution, complete project functional recovery, integrated vault/UI or independent security review. The wheel source and all output must be trusted private paths with no concurrent writers. The code executes only selected trusted interpreters; no arbitrary commands from manifests. Subprocesses are not filesystem-sandboxed. Environments and manifests are not encrypted. The adapter's receipt deliberately sets `project_functionality_verified` to false even on success. This is not permission to deploy or change a live project. Next: bind source and environment manifests in a single recovery plan, add native/runtime and JS lock adapters, encrypt preservation artifacts and test a real recovered project with its functional scenarios.

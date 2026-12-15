# Perennial

Software preservation and recovery under owner control. A Caveman Focus project by David Arthur Smith II.

**v0.17.0 — experimental development snapshot, not a production release.**

Perennial captures project source, compares preserved checkpoints, restores selected missing files without replacing changed files, records recovery evidence, and reconstructs supported Python environments from pinned local artifacts. The older state-recovery engine includes owner approval, backup and encrypted database backup features.

## Try locally

Python 3.10+ is required. Use an isolated working directory and disposable test data. Install reviewed dependencies for the optional encrypted state backup functionality. No Windows installer is supplied or validated.

```sh
python -m venv .venv
# Activate the virtual environment using the appropriate command for your OS.
python -m pip install -r requirements.txt
python demo.py
python -m unittest discover -s tests -v
```

See [v0.17 workflow](START-v0.17.0.md), [Python environment reconstruction](START-v0.16.0.md), [folder preservation](START-v0.15.0.md) and [historical documentation](HISTORY.md). The bundled Life Bringer v3 module is retained for existing integration functionality. The preserved real-project drill scripts need separately obtained trusted input archives or wheel files; those inputs are not included. Historical documentation may refer to private evidence files intentionally excluded from this public snapshot.

## Evidence from the original development checkpoint

- A Linux recovery drill restored all 123 original files in a disposable real project copy after three missing modules were introduced; 33 selected application tests passed before and after. The original archive remained unchanged.
- A separate Linux drill restored four pinned external Python dependencies from locally preserved wheel artifacts and reproduced a functional smoke result.
- The recorded targeted regression suite passed 110 checks. Counts alone do not establish release readiness. These are historical recorded results, not independent certification of this publication package.

## Limits and safety

The unified project bootstrap is plaintext, not a complete encrypted vault. Use only trusted local inputs and owner-controlled paths. Do not store credentials or controlled data. Recovery stages a new copy, does not automatically execute recovered project code, and requires explicit review/approval. Environment reconstruction executes a trusted interpreter and installs reviewed wheels; it is not a sandbox. No verified Windows installer, full development environment portability, finished management interface or independent security review. Keep original archives and independent backups; discard only the staged copy after review for rollback. Do not deploy onto a live project.

## Public snapshot scope

Original application and test source retained; historical raw logs, project inventories, private recovery evidence, and development ledger omitted. No donor archives, recovered workspaces, account data, dependency wheels or credentials included intentionally. Public availability does not grant an open-source license; no license has been selected by the owner. See [publication notes](PUBLICATION.md).

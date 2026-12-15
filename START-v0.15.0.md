# Perennial v0.15.0 — folder checkpoint development candidate
Private source checkpoint, December 12, 2026. Not a practical release. Exact v0.14.0 original archive SHA-256: 4c2c01de347c2060077d906e76fb851c69ebc8a47d09650189301a4bddb7a179. All original files retained unchanged. New module connects folder input to existing bootstrap, comparison, recovery package and staging interfaces. No external deployment or installed system change.

## Try on an isolated copy
Python 3.10+ with a private local directory. Stop all writers; do not point it at an active workspace, system directory or sensitive data. Extract this source archive separately. From the extracted directory:

```
python -B folder_checkpoint.py "C:\private\project-copy" "C:\private\baseline.zip" --confirm-quiescent-private-source
python -B bootstrap.py "C:\private\baseline.zip" --output "C:\private\baseline-report.json"
python -B -m unittest discover -s tests -p test_v15.py -v
```

Use the existing project_memory.py, continuity_package.py and recovery_stage.py workflows for comparison, review and staging. A checkpoint archive contains plaintext source; its inventory and digest do not authenticate origin. The archive is bounded by existing 64 MiB compressed, 128 MiB file total, 16 MiB per file and 4096 entry limits including directories. No silent omissions. Reject symlinks, junctions/reparse points, hard-linked files, special files, cross-device entries, path collisions, unsafe Windows filenames and detected source mutations. No administrator privileges needed. Windows instructions are untested on Windows. Output must be outside source and new, in a trusted private parent. Normal failures clean incomplete output; a crash can leave an incomplete archive: verify against a separately retained successful receipt before reuse. Never remove an original source or replace a working installation.

## New evidence
`evidence/v0.15-folder-tests.txt`: 10 targeted tests. `evidence/v0.15-bootstrap-regression.txt`: 92 tests including the new tests and v0.10–v0.14 suites, Linux only. `evidence/v0.15-folder-recovery-drill.json`: real Merge 001 source archive (20 files), two removed source files restored; one changed and one extra file preserved; 21 staged file hashes verified. Input archives unchanged. Repeat with `python -B folder_recovery_drill.py PATH_TO_MERGE_001_ZIP --expected-sha256 7a142a95303c91c9b7deb186f8e7b90fb931012342d0c470882250c9e009fd97`. It creates and removes disposable copies and does not run recovered code. Rollback of this copy-only operation requires no live changes: retain the originals, discard generated copies only after review.

## Limitations and next work
This is not an atomic filesystem snapshot, a hostile-writer defense, a complete Windows filesystem backup, or a secure vault. No ACLs, alternate streams, exact file metadata, mount semantics or restored empty directories; directory names are stored in the ZIP but the old recovery stage restores files only. No native Windows execution, full environment reconstruction, functional recovered project execution, new GUI, production key management or documented independent security review. No readiness gate is closed solely by the tests. Next: environment lock capture and reconstruction, encrypted project storage, target Windows acceptance and functional drills. Existing integration source is not altered; validate interface compatibility before incorporating this standalone candidate into it.

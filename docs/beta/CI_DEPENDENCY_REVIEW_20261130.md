# CI dependency review — 30 November 2026

Status: local review preparation only; no push, hosted workflow, image execution,
deployment or commercial approval.

Current workflow inspection contradicted historical pinning assurances: several
validation steps used mutable action tags, PostgreSQL used `postgres:18`, and the
Dockerfile used `python:3.12-slim`. Historical records remain intact; they do not
verify the current source.

The four existing action major tags were resolved through the official action
repositories' GitHub APIs. Each commit was verified against its canonical repository
URL and GitHub reported a valid signature. These hashes match the already pinned
actions where those actions were pinned. All15 action references across the three
workflows now use those reviewed commits. No action major version was changed.

| Action | Existing major | Verified commit |
| --- | --- | --- |
| actions/checkout | v4 | 11d5960a326750d5838078e36cf38b85af677262 |
| actions/setup-python | v5 | a26af69be951a213d495a4c3e4e4022e16d87065 |
| actions/setup-node | v4 | 49933ea5288caeca8642d1e84afbd3f7d6820020 |
| actions/upload-artifact | v4 | ea165f8d65b6e75b540449e92b4886f43607fa02 |

Checkout steps set `persist-credentials: false`. Workflow parsing and normalized
before/after comparison found only the reviewed dependency and credential-persistence
changes. No trigger, permission grant, job dependency, test, artifact path or release
guard was removed. Hosted execution still needs verification.

Official Docker Hub manifest response digests were checked against SHA256 of the
actual response bytes. Linux AMD64 child manifests and configuration blobs were
also fetched and hashed. The multi-platform index digests are pinned:

* PostgreSQL18: `sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328`.
  The AMD64 configuration reports18.7-1.pgdg13+5.
* Python3.12-slim: `sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016`.
  The AMD64 configuration reports Python3.12.16.

Reviewable provenance copies are committed under docs/beta/evidence/ci-dependencies-20261130 as
iteration30-action-provenance.json, iteration30-postgres-image-provenance.json,
iteration30-python-image-provenance.json and iteration30-workflow-validation.json.
This does not establish image vulnerability clearance or full reproducibility:
runner/tool patch selection, transitive Python dependencies, update ownership,
workflow dependency lockfiles and actual hosting enforcement remain separate work.

Backend runtime f1b4f4c passed866SQLite/867PostgreSQL tests locally on Windows with
Python3.12.10; the PostgreSQL server was18.7. A separate local synthetic dump/restore
rehearsal also passed credential/password/session/revocation/unknown-publication,
AI-consent and missing-media checks. These results are not a run of the newly pinned
Linux Python3.12.16 hosting image. Mandatory Linux application/image/security checks
remain outstanding; the GitHub CLI is signed out and Docker is unavailable locally.

The release-scope manifest must be deliberately refreshed for these exact files;
the guard and all79 inherited findings remain unchanged. Do not deploy or claim
commercial readiness from this preparation.

The exact-scope guard and its three drift-rejection cases passed locally (4tests,
1.85s). An initial invocation from the parent folder failed during import before
any test ran; that transcript is retained separately. The corrected invocation
used the repository working directory. No guard logic was altered.

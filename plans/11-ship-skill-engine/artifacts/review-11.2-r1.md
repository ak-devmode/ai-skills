# /review — wellmed/wellmed-infrastructure @ `9c3271a41d719336e69f1cffc2d1aec495444156..7e3e4b0a36d53e6cc3a7b710c425be2904bf3d5c` (2 commits)

**Review:** `11.2-r1` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain ✓ (wellmed) · lenses ✓
**mode: full (flag)**
**Findings:** 1 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **11.2-r1-01** `operations/production-deploy.sh:932` (domain 3.7) — Digest deployments write the wrong image identity into DEPLOY_STATE_COMPLETE. resolve_image_ref sets IMAGE_STATE_VALUE to bare sha256:…, whereas the supplied judge_proof contract requires @sha256:…. Reproduced with the shipped functions: a successful digest deploy produces a completion record the proof rejects. This affects every service deployed by digest. → Prefix digest identities with @ when serializing this completion record; preserve the existing local-state format. Extend the completion-record tests, including the digest whole-script case, to assert the contract's exact tag value.

## SHOULD FIX (0)


## NOTE (0)


## Checked and clear

3.1 — added logs contain deployment metadata, without credentials or PHI., 3.8 — reviewed regression tests and documentation against the implementation., Generic checklist — concurrency, shell quoting, gate integrity, timestamp types, and approval classes., Lenses 1–7 — read all changed files and relevant callees; checked failure handling, simplification, comments, and behavioral claims., Sync parser — exercised the actual backbone summary format for converged, deferred, and failed outcomes; missing and unreadable logs remain non-converged., bash -n and git diff --check passed.

## Not applicable

3.2 — no SATU SEHAT or FHIR changes., 3.3–3.4 — no table ownership or clinical record placement changes., 3.5 — no shared-table queries or tenant isolation changes., 3.6 — no Go, ORM, SQL, application status, or timezone changes., Generic checklist — no LLM, frontend, database repair, package publication, or asynchronous application code.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Could not inspect or execute judge_proof: the named ai-skills/scripts/ship_lib.py is absent locally. Used the supplied contract.
- Live AWS, Docker, nginx, and SSM readback integration was not exercised in this read-only review.

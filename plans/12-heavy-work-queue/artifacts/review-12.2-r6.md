# /review — ai-skills @ `19e8f872a7e1034fbdb7704fe4a44888762f3c47..30acd45a45820a775702dd7d2bf3bbc506d63f98` (1 commits)

**Review:** `12.2-r6` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (env)**
**Findings:** 1 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 12.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (0)


## SHOULD FIX (1)

- **12.2-r6-01** `scripts/heavy.py:266` (engine Race Conditions & Concurrency) — Concurrent jobs can share processors despite the promised exclusive allocation. With six CPUs, two slots and cores=4, cpus() produces 0,1,2,3 and 4,5,0,1. Even without oversubscription, changing cores from 4 to 2 while place 0 remains occupied assigns place 1 CPUs 2,3, overlapping the running job. config() accepts both cases, and take_turn() reserves only place numbers. The added test covers only equal allocations with sufficient capacity. → Remove modulo wrapping, reject configurations whose slots × cores exceeds runner capacity, and defer admission with a changed cores value until existing slot holders drain. Apply these constraints across config(), take_turn(), and cpus(); add regression coverage for oversubscription and overlapping configuration generations.

## NOTE (0)


## Checked and clear

PR type: application, Exact requested revision range and required adjacent files read, Gate Integrity: added test hunks introduce no relaxation, Shell Injection: CPU property passed through argument arrays, Enum & Value Completeness: cores propagated through runner limits and systemd preparation, Lenses §2–3: new systemd property failure propagates as queue failure, Lenses §4–5: no unnecessary abstraction or workaround comment found, Lenses §8: existing outcome tests cover the queue path without cores, Changed Python files parse successfully, git diff --check passed

## Not applicable

Build: repository explicitly declares no build, SQL & Data Safety; ORM column names; database repairs, LLM Output Trust Boundary; LLM prompt changes, Async/Sync Mixing, Version/changelog consistency, Time Window Safety; timing-bound changes; keyboard-count loops, Cross-language type coercion; frontend rendering, Distribution & CI/CD changes, Skill frontmatter and skill-body formatting

**Verdict:** SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Full unittest suite could not complete: sandbox write restrictions caused fixture errors; interrupted after subsequent tests stalled.
- Focused heavy suite could not execute test bodies: 36 setup errors from denied /tmp directory creation; 14 service tests skipped.
- Real Docker verification: docker info fails because access to the Docker socket is denied.
- Real systemd CPU-affinity verification: this macOS environment has no systemctl.
- Python lint: neither ruff nor pylint is installed; no project lint configuration was found.
- Approval-class check failed with APPROVAL_SOURCE_UNAVAILABLE because the checker incorrectly resolves the supplied commit as origin/<SHA>.

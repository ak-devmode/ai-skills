# /review — wellmed/wellmed-infrastructure @ `8df635a25896b76692a9e362589d5843837371fb..362f10894698241cc7e9af3a45238e3ed5d09e57` (2 commits)

**Review:** `11.3-r16` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain ✓ (wellmed) · lenses ✓
**mode: full (env)**
**Findings:** 4 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.3 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (2)

- **11.3-r16-01** `.github/workflows/_reusable-nightly-backmerge.yml:161` (fail-open lenses §2–§3) — A failed hotfix inventory becomes proof that no hotfix is missing. Both `for c in $(git rev-list ...)` loops discard enumeration failures. With the non-merge enumeration returning 128, the merge enumeration empty, and `-X ours` returning the base tree, the extracted gate exits 0 with `s2d_changed=false` and claims every hotfix is present. This suppresses the backmerge without having checked its hotfixes. → Capture and check both commit inventories before iterating, and propagate failures from the helper's Git reads. An unreadable inventory must produce changed=true/conflict=unknown for either edge. Add fault cases for both enumeration loops.
- **11.3-r16-02** `templates/manifest.tsv:46` (domain 3.7) — Removing the promotion entry and its reusable callee leaves existing callers unresolved. Local origin/develop, origin/staging and origin/main still contain `_reusable-promote.yml@main` callers in assistant, backbone, bpjs, cashier, catalog, consultation, finance, gateway-go, lab, pharmacy, radiology, satu-sehat and supply-chain. The updater only writes selected manifest rows; it cannot remove those stubs. Once this deletion reaches infrastructure main, their develop/staging pushes fail workflow resolution. The commit's ordering warning provides no completed consumer migration. → Complete and verify caller removal on every affected branch before deleting the callee. If this range must land first, retain an interface-compatible no-op reusable workflow until those consumer deletions are confirmed.

## SHOULD FIX (2)

- **11.3-r16-03** `operations/test-backmerge-guard.sh:344` (domain 3.8 · scaffolding) — The concurrent fixture runner ignores child exit statuses. Bare `wait` returns 0 even when a child exits 42, and the reducer accepts any fixture containing at least one PASS and no FAIL. A fixture that crashes after its first successful assertion therefore passes while its remaining assertions never execute. → Record each fixture's PID and count a nonzero `wait` result as a fixture failure before aggregating assertions. Apply this completion check to every background fixture.
- **11.3-r16-04** `operations/RUNBOOK-shared-workflow-recovery.md:130` (doc-claim lenses §6–§7 · scaffolding) — The recovery command does not release the legacy whole-repo lock described immediately above it. `ship.py unlock --force <repo>/<level>` selects only that level; when refs/ship/lock exists, the implementation leaves it held and exits 1. Following this procedure leaves subsequent nightlies skipped. → Distinguish the two recovery commands: use `<repo>/<level>` for a stale level lock and `<repo>` for a stale refs/ship/lock.

## NOTE (0)


## Checked and clear

Domain §3.1: added logging statements introduce no credential or PHI values., Lenses §1: changed files and relevant called helpers inspected., Lenses §4–§5: no additional local-maxima or dirty-comment findings., Changed YAML parses; edited Bash scripts and workflow run blocks pass syntax checks; range passes git diff --check.

## Not applicable

Domain §3.2: no SATU SEHAT or FHIR changes., Domain §3.3–§3.4: no table writes, migrations or clinical-record placement changes., Domain §3.5: no tenant or workspace data access., Domain §3.6: no changed Go, ORM, enum, timezone or SQL behavior.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Read the generic checklist: the supplied /Users/alexknecht/.claude/skills/gstack/review/checklist.md is missing; the local Projects/gstack/review/checklist.md is also absent.
- Run operations/test-backmerge-guard.sh with real fixture repositories: its temporary directories, clones and Git object writes require filesystem write access.
- Verify current GitHub consumer migration status: network access is restricted; caller evidence uses existing local origin/* refs.
- Exercise the workflow on GitHub against live promotion locks and PR creation: authenticated remote execution is unavailable.

# /review — wellmed/wellmed-infrastructure @ `2d7c83a3ea0e4a1f1664e2b5fba5d093ed7425b9..5dab7111dfc57c55115acbeb4a3925d2c8e43556` (1 commits)

**Review:** `11.4-r2` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain ✓ (wellmed) · lenses ✓
**mode: full (env)**
**Findings:** 2 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.4 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **11.4-r2-01** `operations/ci/go-test-split.sh:22` (fail-open 2 · reopens 11.4-r1-02) — read consumes only the first line of COUNT1_PKGS. A multiline Actions variable with a leading newline silently ignores every requested package. Reproduced with TEST_PKGS='./a ./b' and COUNT1_PKGS=$'\n./b': both packages ran without -count=1 and the script exited 0. An unmatched entry after the newline also passed, so the fix still permits silently cache-eligible tests. → Reject embedded newlines before parsing this space-separated input, and add a regression case requiring rejection before any tests run.

## SHOULD FIX (0)


## NOTE (1)

- **11.4-r2-02** `templates/workflows/ci.yml:66` (doc-claim 6) — The comment says staging/main pushes still run a cheap backstop with caching disabled. The new Unit Test condition skips those pushes entirely when go_test_cache is false. → State that staging/main push jobs run only when caching is enabled.

## Checked and clear

Shell injection: count1_pkgs now reaches shell code through the environment; literal command substitution was rejected without execution (11.4-r1-01)., Committed partition, merge and rejection tests now exist and are wired into ops-guards (11.4-r1-03)., The obsolete develop-only comments identified by 11.4-r1-04 were removed or corrected., Domain 3.1: modified output statements contain no credentials or PHI., Adjacent-code, silent-failure, local-maxima and dirty-comment checks completed., Both new shell scripts pass bash syntax checks; all touched YAML files parse; git diff --check passes., Runner failures stem from the unconfigured shellcheck shim, not this range.

## Not applicable

Domain 3.2–3.7: no clinical integrations, database ownership, canonical records, tenancy queries, application stack changes or schema contracts., SQL/data safety, application concurrency, LLM boundaries, enum expansion, frontend rendering and time-window checks have no surface., No approval-class declarations exist at the exact range base.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Run operations/test-go-test-split.sh unchanged: it requires filesystem writes prohibited by the read-only sandbox.
- Run actionlint: its mise shim has no configured version.
- Exercise GitHub Actions cache restoration and saving across branches in a live workflow.
- Complete the automated approval-class scanner: it requires origin/<branch> and cannot resolve the supplied SHA as its policy base; the exact base tree was inspected directly.

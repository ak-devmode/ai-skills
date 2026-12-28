# /review — ai-skills @ `595369d3090e2f360a21f543911af77907253bf8..f395ce7cf9ac3c024abcd1eb57818beb7b4978f9` (1 commits)

**Review:** `12.2-r8` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (env)**
**Findings:** 1 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 12.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (0)


## SHOULD FIX (1)

- **12.2-r8-01** `scripts/heavy.py:1005` (engine Step 3 · reopens 12.2-r7-01) — The credentials-directory case from the earlier finding remains unresolved. With credentials/ ignored and credentials/token.json present, recursive listing returns the file, but is_secret('credentials/token.json') is false: only secrets/ is recognized as a secret directory. left_behind() still returns no warning for this case. → Also classify directory components by applying is_secret() to each parent path without its trailing slash. Add credentials/token.json to the regression test.

## NOTE (0)


## Checked and clear

Adjacent code: both changed files and directly called snapshot helpers inspected, Fail-open verification: Git listing failures raise, Local maxima: no broader redesign warranted, Dirty comments: no workaround introduced, Changed behavior checked with in-memory reproduction, Python syntax compilation and git diff --check passed

## Not applicable

Domain-specific rules: generic repository, Lenses §8: no new branch into a shared runtime path, Build: repository declares no build, Skill frontmatter and skill-body lint: no SKILL.md changed

**Verdict:** DO NOT SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Unit suite attempted but could not execute: read-only sandbox prevents the test helpers from creating temporary directories.
- Python lint unavailable: no configured lint command found and neither ruff nor pylint is installed.
- Filesystem-backed Git regression reproduction requires temporary-directory write access; classification was reproduced in memory instead.

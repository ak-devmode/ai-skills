# /review — ai-skills @ `a78b9541f13209b00315c91c7cfa28c4282a6e28..291ccd55c91bf6ac639c4c08f879d8ab8c437dd5` (1 commits)

**Review:** `12.4-r3` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 2 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 12.4 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **12.4-r3-01** `scripts/verify-run.py:217` (fail-open) — The reuse guard checks `git status --porcelain`, which excludes ignored files. A row that creates dist/ or modifies node_modules/ leaves this guard clean, so the next row consumes those changes while recording dirty=false and the reviewed SHA. This violates §4.3a's new isolation guarantee and can produce passing verification from an earlier row's artifacts. An in-memory probe confirmed that clean porcelain reuses the worktree without provisioning another. → Give each local command row a fresh worktree instead of conditionally reusing one. Add a regression covering ignored build output and modified installed dependencies.

## SHOULD FIX (1)

- **12.4-r3-02** `scripts/verify-run.py:352` (engine · reopens 12.4-r2-01) — The setup-failure fix only recognizes preparation that returns exit 126 with a sentinel. If dependency installation times out, is cancelled, or exhausts memory, heavy has already set started, but the shell never reaches the sentinel or the row command. machine and ran_at therefore still claim the check executed, contrary to §4.3. An in-memory timeout probe returned machine=box and a populated ran_at while output contained only installer progress. Ordinary nonzero install exits are addressed; interrupted preparation remains unresolved. → Record an explicit command-start marker after preparation succeeds and derive execution context from that marker rather than heavy's wrapper-start timestamp.

## NOTE (0)


## Checked and clear

Exact requested revision range and HEAD identity, Lenses §1: touched files and directly affected callers/guards, Lenses §3: changed lines introduce no additional suppressed-error path, Lenses §5: no independent dirty-comment defect, Lenses §7: finding targets and severity caps, Lenses §8: existing success-path outcome tests remain present, Python syntax compilation for both changed Python files, git diff --check

## Not applicable

Build: CLAUDE.md declares no build, Skill frontmatter, versioning, and skill-body lint: no SKILL.md changes, Database, deployment, and product owner-boundary changes

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Runner tests: unittest discovery failed during import because the read-only sandbox provides no writable temporary directory; the full suite requires the same facility.
- Python lint: no configured Python lint command was found.
- Live queue integration: restricted network access and filesystem writes prevent exercising a real remote job.

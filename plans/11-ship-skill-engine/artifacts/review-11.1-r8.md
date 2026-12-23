# /review — ai-skills @ `0095b401943dc80343d4667513555a405db0709e..7d8634d9bf31acee8791280067b32ab765d6bde7` (4 commits)

**Review:** `11.1-r8` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 1 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.1 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (0)


## SHOULD FIX (1)

- **11.1-r8-01** `promote/SKILL.md:107` (silent-failure · reopens 11.1-r6-02) — <primary> is defined as the raw ship.toml path, but init writes paths relative to the docs directory and load_config applies machine overrides. Using that value directly can make checkout discovery fail from another cwd. Even when discovery succeeds, packet.py resolves a relative PACKET_OUTBOX inside the selected checkout, sending packets and merged events outside the intended persistent outbox. For path=".", temporary-worktree cleanup deletes them. Read-only probes confirmed both resolutions. → Resolve <primary> through ship.load_config(<config>) and use its effective absolute repository path for both git -C and PACKET_OUTBOX.

## NOTE (0)


## Checked and clear

11.1-r7-01: both restored regression tests and mocked CLI redaction probes pass., 11.1-r7-02: checkout selection now explicitly matches the PR head., Changed Python files compile; promote skill lint and range diff whitespace checks pass., Gate integrity: restored tests add coverage without relaxing assertions., Shell injection, production launch boundary, dirty comments, and local-maxima checks on the reviewed changes.

## Not applicable

Build: repository declares no build., Healthcare domain rules., SQL/ORM, async endpoints, frontend rendering, time windows, browser keyboard loops, and release pipelines.

**Verdict:** DO NOT SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Full unittest verification: attempted discovery, but filesystem fixtures fail because the read-only sandbox has no writable temporary directory.
- Approval-class scan: attempted command cannot resolve origin/0095b401943dc80343d4667513555a405db0709e.
- Live promotion and skill invocation: require writable worktrees, herdr interaction, and external services.
- Parallel specialist reviews: sub-agent delegation was restricted in this session.

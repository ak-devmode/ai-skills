# /review — dev-workbench @ `8d72d00c42fd72f62ae477b9981d0059f72a82e0..d0a3c1bbd5c1373468caefce3fede621990a983a` (5 commits)

**Review:** `12.3-r2` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 2 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 12.3 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **12.3-r2-01** `config/claude-code/settings.json:238` (fail-open lenses §2) — The consent hook succeeds when its implementation is missing. heavy-vm-gate.py is absent from the referenced ai-skills checkout, and executing this exact hook returned 0 without evaluating a command or requesting consent. The installed setting therefore provides no gate in the current environment. → Make the hook implementation an explicit installation prerequisite and block relevant VM commands when it is unavailable. Remove the missing-file success branch; audit sibling consent hooks for the same bypass.

## SHOULD FIX (1)

- **12.3-r2-02** `config/heavy/heavy.toml:21` (silent-failure lenses §§4,6) — The available consumer silently ignores the new AWS configuration. heavy_vm.py is absent, and heavy.py only selects entries under runner. Loading this file through its actual config() and runners() functions produced ['homelab2026', None], so AWS is never selected and none of its limits are applied. The Kalpa file has the same missing consumer dependency. → Land and identify the compatible ai-skills consumer before activating these settings, or defer both AWS tables until that dependency is available. Verify runner selection against that consumer.

## NOTE (0)


## Checked and clear

Read all three changed files and available directly affected consumer and installation code., JSON and both TOML files parse successfully, including with the consumer's TOML parser., Shell syntax checks and ShellCheck at error severity passed for the adjacent installer and installer test., Generic rubric: no changed shared-state mutations, ordering defects, or loosened tests., Lenses §4: no unnecessary abstraction or duplicate implementation., Lenses §5: no workaround-excusing comments.

## Not applicable

Domain rules and accepted ADR conformance: no domain rules or ADRs supplied by this repository., Lenses §7 scaffolding: no scaffolding changed., Lenses §8: no branch added inside an existing shared execution path., Runtime LLM heuristic review: this range adds no runtime model logic.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Read root CLAUDE.md: absent; read config/claude-code/CLAUDE.md instead.
- Read ARCHITECTURE.md: absent.
- Inspect heavy_vm.py and heavy-vm-gate.py implementations: absent from the referenced checkout.
- Run a project build: make -n found no Makefile or targets.
- Run config/install-test.sh: its temporary checkout and home require writes prohibited by the read-only sandbox.
- Verify AWS resource identifiers, routing, IAM, quotas, pricing, or VM lifecycle behavior against AWS.
- Exercise consent behavior in a live Claude Code session.

# /review — wellmed/wellmed-infrastructure @ `8df635a25896b76692a9e362589d5843837371fb..11c95145b282e0b5ab90ab86d747f0db43274b92` (3 commits)

**Review:** `11.2-r11` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain ✓ (wellmed) · lenses ✓
**mode: full (env)**
**Findings:** 1 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (0)


## SHOULD FIX (1)

- **11.2-r11-01** `operations/dev-local-env.sh:59` (fail-open) — The adjacent gateway-go branch reads /wellmed/develop/gateway, the retired namespace explicitly prohibited by ADR-024 and docs/agent/ssm-secrets.md §5.3.2. The manifest declares gateway-go paths. A stubbed SSM run reproduced exit 0 with every gateway-specific setting omitted, while the helper reports success. → Delete the gateway-go special case so the default branch uses gateway-go for both the repository suffix and SSM namespace.

## NOTE (0)


## Checked and clear

11.2-r9-01: restrictive renderer permissions, atomic replacement and deploy-user ownership reviewed., 11.2-r9-02: strict-mode probes confirmed lookup failure continues with its diagnostic; empty and multiple-container results checked., 11.2-r9-03: seven-minute timeout restored in both workflow paths; splitter invocation probes passed., Domain §3.1: modified diagnostics do not print credential values or PHI., Domain §3.8: renderer and lookup regression coverage inspected., Lenses §3–§6: modified failure handling, simplicity, comments and locally verifiable claims checked., All eight touched shell files passed bash -n; range passed git diff --check.

## Not applicable

Domain §3.2: no SATU SEHAT or FHIR changes., Domain §3.3–§3.4: no table writes, migrations or clinical-record placement changes., Domain §3.5: no tenant or workspace query changes., Domain §3.6: no applicable stack-footgun changes., Domain §3.7: no schema, proto, OpenAPI or event-contract changes., Lenses §8: no clinical or application shared-path changes.

**Verdict:** SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Read the generic checklist: /Users/alexknecht/.claude/skills/gstack/review/checklist.md does not exist.
- Run operations/test-render-env-files.sh: its temporary-file writes require write access.
- Run operations/test-deploy-swap.sh: its temporary-file writes require write access.
- Run operations/test-go-test-split.sh: its temporary-file writes require write access; in-memory invocation probes were performed instead.
- Verify actual Ubuntu sudo, ownership and Docker reads on a fleet host: no running host was available.
- Independently corroborate the new GitHub run-duration statistics and backbone #1184 deployment claims: external evidence was unavailable.

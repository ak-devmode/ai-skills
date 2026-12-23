# /review — ai-skills @ `b59c59547b062be4805546dcda7e2d6051cfec41..0c132c0827b9185ec80c7f24cfa63f3a18a22aa6` (11 commits)

**Review:** `11.1-r3` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 9 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.1 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (6)

- **11.1-r3-01** `scripts/rules_lib.py:18` (fail-open · reopens 11.1-r2-06) — first_err still truncates raw gh stderr before Stop can redact it. A validate() probe exposed 183 synthetic password characters after truncation removed the URL's closing @. driver-merge.py has the same early slice; ship.py:1096 also prints ValueError messages without redaction. → Redact complete errors before clipping in both readers, and route ValueError STOP messages through the same sanitizer.
- **11.1-r3-02** `scripts/ship_lib.py:694` (fail-open · reopens 11.1-r2-04) — SYNC remains outside the host flock, and separate mutable TAG/SYNC parameters do not establish which deploy completed. During overlapping deployments, B can write TAG=B before A finishes and writes SYNC=converged. The resulting pair passes judge_proof for B although B's migration is unproven. One get-parameters call does not prevent this interleaving. Scope D58 remains unmet. → Publish completion status and its deploy tag in one value, and collect that evidence with the serving observation under the shared flock. Reject unbound completion evidence.
- **11.1-r3-03** `scripts/ship_lib.py:568` (fail-open) — ports_of silently skips valid compact nginx syntax such as 'upstream grpc { server 127.0.0.1:9001; }'. With a multiline HTTP config beside that compact gRPC config, the host reader reported only HTTP and judge_proof returned success while gRPC served the wrong image. Multiple server directives on one line are likewise only partly read, violating D58's every-upstream requirement. → Require a complete supported parse of every selected upstream file; STOP on unparsed server directives or an empty active-port inventory.
- **11.1-r3-04** `scripts/ship.py:503` (fail-open) — The D40/D56 combination still has a base-freshness race: strict_ok=True authorizes --admin, which bypasses GitHub's strict freshness requirement. The base can advance during baseline() after the last PR read, and --match-head-commit protects only the head. A probe reached the admin merge with a base absent from the judged head. D56's claimed protection therefore does not hold. → Refuse --admin for strict protection, as driver-merge already does, unless freshness remains enforced server-side during the merge.
- **11.1-r3-05** `scripts/ship.py:509` (fail-open) — The fresh protection read discards every unbound required context. If a required check is added after startup validation, ci() still judges the old configured list and admin_ok returns True without verifying the new check. A probe with an additional missing unbound requirement authorized --admin, bypassing that requirement. → Compare every freshly required context against the checks actually gated before granting --admin; STOP and require revalidation when the floor has grown.
- **11.1-r3-06** `scripts/ship.py:312` (engine) — Remote ownership is not rechecked before source-PR merges. After a forced takeover, develop_merges can continue merging while another run owns the repo. Build/heal pushes and drive's first update_branch path also precede an ownership check; the final merge check occurs before the potentially lengthy host baseline. A probe performed a source merge without calling a failing check_locks at all. → Recheck ownership immediately before each external mutation, including source merges, pushes, branch updates and the final merge after the host read.

## SHOULD FIX (3)

- **11.1-r3-07** `scripts/ship_lib.py:823` (engine) — Pending feature-to-develop PRs cannot merge through the documented launch path. /promote starts the engine in an unregistered helper pane, while driver-merge checks packet.driver_identity and refuses such panes even with --driver. The adapter preserves that helper identity, so D43's source-merge path always stops in this case. → Use the existing driver registration and lifecycle for the promotion pane before invoking source merges; preserve refusal for unregistered panes.
- **11.1-r3-08** `scripts/ship_lib.py:629` (engine) — One repo-wide health setting is applied to every upstream port. A gateway with separate HTTP and gRPC listeners, explicitly required by D58, has no working configuration: health='grpc' probes HTTP with grpc_health_probe, while an HTTP health path probes gRPC with urllib. Healthy mixed-protocol deployments therefore time out. → Declare the health probe per upstream so the same observation can verify both HTTP and gRPC listeners.
- **11.1-r3-09** `scripts/README.md:326` (doc-claim) — The config contract places upstream_conf and health under deploy, but Host.serving reads both exclusively from repos.<name>. Following the documented layout silently uses an empty config glob and the default HTTP probe, causing deploy proof to time out. → Document upstream_conf and health under repos.<name>; keep hosts, nginx_pid and flock under deploy.

## NOTE (0)


## Checked and clear

Exact 11-commit range and HEAD confirmed; all 15 touched files and relevant adjacent gate functions read., Original fixes checked: fallback shell quoting, bound-app check identity, indentationless events, upstream I/O refusal, fractional boot epoch, absent-level queries and empty-file deletion tracking., Round-2 note fixes inspected: empty-pick PR avoidance, heal cleanup, criss-cross refusal, persisted deadlines and added negative-path tests., Gate integrity: modified test hunks manually inspected; no unjustified relaxation identified., Skill frontmatter, version bump, tool declarations and references; promote skill lint passed., Seven changed Python files compiled in memory; 13 filesystem-independent tests passed; git diff --check passed.

## Not applicable

Project-specific domain rules: generic repository., SQL, ORM, database repairs and schema migrations., Async endpoints, frontend rendering, keyboard navigation and cross-language value coercion., New distribution formats, release packaging and version-tag pipelines.

**Verdict:** DO NOT SHIP

## Reframe

Reframe D40 around a promotion identity whose bypass permission covers only the review exception. Keep required checks and strict freshness enforced by GitHub, then use ordinary merges instead of reconstructing those protections before an unrestricted admin merge.

Deletes: Engine.admin_ok, ship's duplicate check-run authorization logic, and the --admin path in GitHub.merge. · removes: 11.1-r3-04, 11.1-r3-05, 11.1-r2-02

## What this review did not cover

- Build: CLAUDE.md declares no build target or command.
- Full unittest verification: attempted, but read-only temporary-directory access prevented git-backed fixtures from running.
- Automated gate inventory: gstack-gate-diff failed because temporary-index and ~/.gstack artifact writes were denied.
- Approval-class helper: its forced origin/<base-SHA> reference could not resolve; manual inspection found no declaration at the exact base.
- Live GitHub protection, checks, merge and CD interoperability: only local and mocked probes were possible.
- Live SSM/nginx/Docker and migration-producer verification: no deployment host was exercised.
- Interactive herdr-pane production confirmation: the complete flow could not run in this read-only environment.
- Independent specialist subreviews: session instructions prohibit delegation.

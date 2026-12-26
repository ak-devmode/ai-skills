# HANDBACK 11.2-proof — the deploy proof fits the Kalpa fleet

1 host-by-role fixed 33ab6df
2 tag-match fixed 9650a16
3 commit-from-health fixed ebddcf5
4 outer-include fixed f87000d
5 init-check-deploy-drift fixed 1199251
6 migrates-sync-self fixed e7473db

Notes:
- 1: `[deploy.hosts.<env>]` is a role → instance table. The engine default lock `/var/lock/nginx-edit.lock` is gone: there is no default host, lock or pidfile. `Engine.deploy_configured()` runs before the develop merges, so a missing key STOPs naming it before anything moves. The lock resolves as repo/level `flock`, then the role's. Docker ports match on any published host port.
- 2: a tag proves the merge only as `sha-<hex>` with at least 7 hex that prefix the merge sha. backbone's 8-char tag passes. A 6-char tag, a non-prefix tag or a suffixed tag (`-rc`) does not. `superseded()` uses the same rule.
- 3: `version_from = "health"` takes the commit from the health JSON (`version_field`, dotted paths allowed) for each port, with the same prefix rule. A full 40-char sha or a sha7 both pass. The `sha-` form is refused here, because it is image-tag syntax. `serve_port` means: no upstream file, no worker-start check, and no lock unless `[repos.X] flock` is set. Health mode plus `migrates` is refused, because the D65 record names the served image.
- 4: `upstreams` selects which upstreams are read and allows an include at server level. Without it, any include refuses, even when a health table is set. A named upstream that is absent aborts the read. A health table has to name exactly the listed upstreams.
- 5: init (in both modes) reports drift for levels past `develop`, which are the levels the engine proves. `cd_workflow = "none"` levels and `script` repos are skipped. This drift does not change ship.toml: `--check` prints `ship.toml unchanged` and still exits 1 until the keys are filled. Two older idempotence tests now expect that exit 1.
- 6: `migrates` set to `true` or `"sync"` needs `sync = converged`. `"self"` needs `sync = none` plus a record tag that matches the served image. Any other value is code `sync`: it waits until the deadline, then STOPs naming the value. An absent or malformed record still STOPs at once (`record`). The record format is unchanged. A migrating repo without `deploy_state` is now a pre-move STOP.
- Suite (test_ship, test_driver_merge, test_landed_lib_kept, test_landed): 218 passed, 356 subtests. Baseline was 181. No SKILL.md touched.

## ship.toml keys the driver must fill (kalpa-docs/ship.toml)

```toml
[envs]
staging = "staging"
main = "prod"

[deploy]
region = "<AWS region of the fleet>"          # the test fixture's value is a placeholder

[deploy.hosts.staging]
app = "i-0a52f9a2780aaf5fb"
fe = "i-05ec70f5ace28410a"

[deploy.hosts.prod]
app = "i-0f9b27db3e35d4c98"
fe = "i-0d9ed74d870f96048"
webhost = "i-0163828b80f03e8a5"

[deploy.roles.app]
flock = "/var/lock/wellmed-nginx-edit.lock"
nginx_pid = "/run/nginx.pid"                  # confirmed live on staging

[deploy.roles.fe]
flock = "/opt/wellmed/.host.lock"             # wellmed-fe's; gateway-go overrides it
nginx_pid = "<fe host nginx pidfile>"         # unconfirmed; /run/nginx.pid likely

[deploy.roles.webhost]
nginx_pid = "<webhost nginx pidfile>"         # only needed if a webhost repo uses upstream_conf

# each of the 12 Go services on the app host (backbone, consultation, cashier, pharmacy,
# supply-chain, catalog, lab, radiology, finance, ...):
[repos.<svc>]
host = "app"
upstream_conf = "/opt/wellmed/nginx/upstream-<svc>.conf"
health = "grpc"                               # or "/health" per service
migrates = "sync"                             # consultation, cashier, pharmacy, supply-chain, catalog, lab, radiology
deploy_state = "/wellmed/{env}/<svc>/DEPLOY_STATE"   # with migrates; production-deploy.sh's prefix

[repos.backbone]
migrates = "self"
deploy_state = "/wellmed/{env}/backbone/DEPLOY_STATE"

[repos.gateway-go]
host = "fe"
flock = "/var/lock/wellmed-nginx-edit.lock"
upstream_conf = "/etc/nginx/conf.d/gateway-go.conf"
upstreams = ["gateway_http", "gateway_grpc"]
[repos.gateway-go.health]                     # a sub-table: the TOML subset has no inline tables
gateway_http = "/health"
gateway_grpc = "grpc"

[repos.wellmed-fe]
host = "fe"
upstream_conf = "/opt/wellmed/nginx/upstream.conf"
health = "/api/health"
version_from = "health"
version_field = "version"

[repos.wellmed-hq]
host = "app"
serve_port = 8082
health = "/health"
version_from = "health"
version_field = "version"
[repos.wellmed-hq.levels.main]
host = "webhost"

[repos.wellmed-hq-fe]
host = "webhost"
health = "/api/health"
version_from = "health"
version_field = "version"
serve_port = 3002          # interim: its nginx site path is unknown; switch to upstream_conf
                           # once known (it skips the loaded-upstream check meanwhile)
```

- After filling the keys, `ship.py init --check` should print no `drift deploy proof unconfigured:` lines. It is the completeness check for these keys.
- The `deploy_state` paths are placeholders. Use the SSM prefix that production-deploy.sh writes (another lane is working on it).
- Not touched: pmg-integrations workflow-only proof, kalpa-docs, pmg-docs, progress/index files.

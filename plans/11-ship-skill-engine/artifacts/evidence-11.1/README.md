# Evidence — 11.1 init-configs-approved

Read-only bundle for /verify (judge cannot rely on the box's docs checkouts). Built 2026-12-20 by `~/cc/promote-evidence-11-1.sh` on the MBA.

- `kalpa-ship.toml@cc34bda0`, `pmg-ship.toml@914e0c3` — the ship.toml files Alex approved (decision 76), read with `git show <commit>:ship.toml`.
- `init-check-kalpa.txt`, `init-check-pmg.txt` — `ship.py init --check` against the 17 Kalpa and 3 PMG live repos: 0 drift each.
- `plan-245-staging.txt` — the real dry run (`ship.py plan --to staging 245`, PR block fe #494, fe #511, gateway-go #618). Intent hash cf0a5bbc7ad9 matches the approval entry; all three PRs read as landed because scope 245 shipped after the approval.

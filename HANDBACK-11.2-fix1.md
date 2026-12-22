# HANDBACK 11.2-fix1

1 locks-release-on-stop fixed 3f50cdf
2 transport-retries fixed f741b25
3 step-lines-flush fixed 636bbfb

## 1. Evidence

- Each item red first, then green. Final tree: test_ship 206, driver_merge 10, landed 25 passed. The tree at
  each earlier commit was tested on its own too (test_ship 190, 205).
- names-resolve: clean pass. Nothing was run against live GitHub or AWS.

## 2. Verification — not a recorded /verify run

- No `verify-11.2.jsonl` was written: the unit runner judges a committed range and 11.2's rows reach other repos
  and GitHub, which this lane may not touch. Instead codex (gpt-6.1-sol) judged the uncommitted diff three times
  from the brief's text. Six findings fixed with red tests; the last pass left the one in 3.1.

## 3. Residuals

3.1 Accepted: `Host.serving` still polls get-command-invocation every 3 s for up to 60 tries, whatever the error
    (medium finding). It predates this change and must tolerate AWS's 4xx InvocationDoesNotExist just after a send,
    but it also polls through AccessDenied. The send-command before it does follow the new retry policy.
3.2 `driver-merge.py` makes its own gh calls; they do not retry.
3.3 A SIGKILL or power loss still leaves locks held: `ship.py unlock` remains the way out.

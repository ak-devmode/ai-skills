# HANDBACK 11.1-dfix — dry-run gaps

1 chatwoot-script-contract fixed 098d6f8
2 init-account-preflight fixed 098d6f8
3 prblock-candidates-name-scope fixed 098d6f8

Notes: one commit (items touch the same ship.py/test file). Script leg runs `<script> --to <lv>` for staging/main only; develop returns done. Full run: 175 passed + the one stale-fixture test fixed (title now names the scope).

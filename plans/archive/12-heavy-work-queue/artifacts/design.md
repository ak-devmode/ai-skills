# Heavy work queue: engineering design

**Version:** 0.2  **Date:** 2026-12-25  **Status:** engineering review done
**Belongs to:** `scope.md`. Where the two differ, `scope.md` says what and this file says how.

## 1. What was tested first

| Question | Result on homelab, 2026-12-25 |
|---|---|
| Does a memory limit on a job hold? | Not alone: a job limited to 200 MB took 600 MB by swapping. With swap set to 0 it was stopped |
| Does that limit cover containers the job starts? | No. Docker runs them in its own group, outside the job |
| Do those containers end with the job? | No. One was still running after its job ended |
| Can one limit cover a job and its containers? | Yes, in one systemd slice: a job and its Postgres were stopped together at 300 MB, and both were gone after clean-up |
| Do background children end with the job? | Yes, when the job is a systemd unit, even after `setsid` and `nohup` |
| Can private Go modules be installed without a GitHub login? | Yes, from a copy of the module download cache served as files |
| What would a phone connection upload? | Files only: 32 MB (backbone), 2 MB (consultation), 60 MB (IRIS). With history: 284, 19, 111 MB |

## 2. Shape

`heavy.py` is one file with two halves: the caller's half, and the runner's half, run on the runner over SSH.
**The runner owns its queue and its jobs; callers hold no state.** The rejected second shape kept the queue
with the callers: a sleeping laptop would then hold slots, and homelab's own sessions would need a second
queue.

    caller                      runner (homelab, AWS machine, or this Mac)
    snapshot ----- git/ssh ---> bare repo cache, one per repo
    submit ------- ssh -------> job record --> waiting --> running --> done / failed / stopped / lost
    follow <------ ssh -------- output file, exit code, result record

- **Job identity:** repo, original commit, file-tree hash, command, folder, listed variables, database and
  history options. Submitting an identical job that is waiting or running joins it. A finished one runs again.
- **Resending is not rerunning:** each submission carries a token that outlives the job, so a lost
  acknowledgement returns the finished result instead of running it twice.
- **States only move right.** `lost` means the runner restarted or the record is incomplete.
- **Queue:** first come, first served, under one file lock on the runner. A waiting job is itself detached,
  so a caller that disappears keeps its place. A slot is freed only after checking that the job's real unit
  and containers are gone, never from the record alone.
- **On Linux** each job gets its own systemd slice under one parent. The job runs in it as Alex's user and its
  containers join it, so one limit covers both, with swap off. The parent slice caps all jobs together and
  leaves room for the machine's other work. These are system units, so nothing depends on a login session.
- **On the Mac** a job is a process group, one at a time, with no memory limit.

## 3. Stopping

- A caller that dies, sleeps or loses its connection **never** stops a job. Claude's own time limit kills
  callers, so "caller died" cannot mean "cancel".
- `heavy cancel <id>` stops it. So does the job's time limit, which the runner enforces and which starts
  when the job leaves the queue.
- Stopping ends the unit, then removes every container carrying the job's label. Docker may still create one
  it had already accepted, so the clean-up is remembered and repeated until none is left, and again before
  the next job starts.

## 4. Containers

A small `docker` wrapper, first on the job's PATH, adds the job's label and slice to `docker run` and
`docker create`, and passes everything else through. `wellmed-backbone` depends on testcontainers, which
talks to Docker directly and bypasses the wrapper; phase 2 checks which tests use it and gives them the
same label and slice in their settings, or marks them Mac-only.
Clean-up removes by that label only, so it cannot touch another job, a lane or home automation.
`--db` and `--mq` use the same path, on ports Docker picks.

## 5. Files and modules

- A snapshot is a commit made from the working tree, sent to a bare cache repo, never into a clone someone
  works in. By default only the files travel,
  not the history, so commands that read git history need `--history`. `/verify` always runs at the original
  reviewed commit, checked out clean, never at a snapshot.
- After unpacking, the runner's tree hash must equal the caller's, or the job does not start.
- Files left behind are listed: secret-looking ones always, ignored ones when a tracked file names them.
- Private Go modules: the caller resolves the module list for the repo or workspace, downloads what it lacks,
  and sends the private ones. The runner's Go is told explicitly to read private paths from files only and
  to fail if one is missing, so a private name is never looked up in public. No GitHub login on the AWS
  machine.

## 6. Results

- Exit code of the command, unchanged. A queue failure exits 75 and says so. A command could return 75
  too, so programs read the result record, not the code.
- `verify-run.py` treats any unknown code as a failed check today (`result_for`), so it must read the record.

## 7. AWS machine

Set up once by a script Alex runs: a role, an Auto Scaling group limited to one machine and normally at zero,
its launch settings, and one storage bucket. None of these costs anything while idle, beyond pennies for
stored results.

- **Ending is arranged before starting.** Reserve hours -> set the group's one-time "go to zero" at the maximum
  age -> confirm AWS holds it -> set the group to one. A crash at any point leaves either no machine or one
  that already has an end. A second "go to zero" follows 15 minutes later, and a daily one always exists, in case one is
  missed. The first design set a timer after launch, which a crash could skip.
- **One machine at a time** is the group's own limit, whatever the record says, across months too.
- **Idle:** after 30 minutes with nothing waiting or running, the machine sets its group to zero. If it only shut
  down, the group would replace it; even then the arranged end still holds.
- **Maximum age:** 4 hours by default, set in the private config. Longer needs a new yes.
- **Hours:** one record in the bucket, changed only if nobody changed it since it was read. It holds each
  reservation with its approval, across months. A reservation includes a 20-minute margin and is settled
  only once AWS reports the machine gone.
- **Results** are copied to the bucket as each job ends and kept 7 days, so they outlive the machine.
- **Reaching it:** through AWS Systems Manager, as for every other server: no open port and no new key. It needs a
  current AWS login; if that expires, jobs still finish and the machine still ends.
- **Set up at start by a script,** not a saved image. The live run measures how long that takes.
- **Files** come from homelab when it is reachable and logged in, so a phone connection sends only changes.
- **The yes** is checked in the start code itself: no recorded approval, no start, and an approval works once.
  In Claude, a hook asks Alex and records the answer. In a terminal, the command asks. Lanes are refused.
  This stops mistakes; it is not a defence against a session that sets out to forge an approval.

## 8. Failures and tests

| Failure | Handling | Test |
|---|---|---|
| Connection drops while sending, waiting, running, or returning | resend; keep place; reattach; `heavy result` | each point cut in turn |
| Acknowledgement lost, job finishes, caller resends | the finished result, not a second run | reply dropped after acceptance |
| Same job submitted twice at once | one job, both follow it | two callers released together |
| Cancel while waiting, while starting, while finishing | ends once, slot freed once | each order forced |
| Runner restarts mid-job | `lost`, exit 75, labelled containers removed | records left behind by a killed runner |
| Memory limit reached by the job and its database together | stopped, named as such, exit 75 | real limit on homelab |
| Private module missing | fails, never asks a public server | one module withheld |
| Runner's tree differs | job not started, exit 75 | one file altered in transit |
| Container left by a killed job, or created after clean-up | removed by label, repeated until none | kill a job holding a database; create one late |
| Record says dead, job still running | slot stays taken | kill the queue process only |
| Disk full or lock unwritable | exit 75, never local by surprise | unwritable state folder |
| Homelab unreachable | asks about AWS, or the Mac one at a time | unreachable host name |
| Crash at each step of an AWS start | no machine, or one with its end arranged | stopped after each step, on a stand-in AWS |
| "Go to zero" cannot be set or confirmed | nothing starts | refused by the stand-in |
| No approval, or one already used | refused | both, from a shell as well as Claude |
| Two starts at once; cap reached; record unreadable | second refused; refused; refused | stand-in with real conditional writes |
| AWS login expired | says which login; running machine and its timers unaffected | expired login |
| Machine frozen | the arranged end removes it | live run |
| Machine gone before results were fetched | read from the bucket | live run |

Existing behaviour to protect: `port-driver.py` (20 tests) and `verify-run.py` (its test file) must pass unchanged.

## 9. Review record

Reviewed 2026-12-25. Codex (`gpt-6.1-sol`, high effort) raised 10 findings on version 0.1. All were accepted
and are in the text above: timer set too late, month-boundary gap, approval only in a hook, memory limits
that add up, containers created after clean-up, slots freed from records, resend after a lost reply, commit
identity, module list and private lookups, and AWS shutdown defaults. The last is settled by the group:
ending is the group's act, not the machine's.

Not proven yet, and first in phase 3: that the group removes a frozen machine on time, and that the bucket
refuses the second of two simultaneous changes.

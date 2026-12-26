"""verdict-gate.py stays inside a memory and a time ceiling, and blocks when it is cut short.

Approach: a synthetic large scope — a trunk that rewrote one big file in every commit since the
fork, and a lane of fixes that never merged — is what makes the gate's squash search diff each
fix against each trunk commit. The gate runs as a subprocess and its peak memory is read from
the kernel (wait4), so what git children use counts too. Before #34/#35 every one of those diffs
stayed in memory: 1.5 GB on two archived WellMed scopes, 7.5 GB on homelab on 2026-10-06. The
repo is built with `git fast-import`, which keeps it under a second.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import unittest

import test_verdict_gate as tvg  # as a module: importing its classes would run their tests here
from _helpers import SCRIPTS, script

# Few git calls and long lines: a call costs up to 50 ms, and it is bytes held that must show.
FIXES, TRUNK, LINES, WIDTH = 4, 8, 2000, 1000
PEAK_MB = 150   # current code: about 75 MB; the code before #34: about 350 MB
SECONDS = 60    # current code: a few seconds, so a loaded machine still passes


def measured(cmd, env, seconds):
    """(exit code, stdout, peak MB) of cmd and the children it waited for. At `seconds` its
    whole process group is killed, so no git child outlives a test that fails."""
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         start_new_session=True)
    timer = threading.Timer(seconds, os.killpg, (p.pid, signal.SIGKILL))
    timer.start()
    try:
        out = p.stdout.read()
        _, status, usage = os.wait4(p.pid, 0)
    finally:
        timer.cancel()
        p.stdout.close()
    p.returncode = -(status & 0x7F) or status >> 8  # reaped here, so Popen must not wait again
    return p.returncode, out, usage.ru_maxrss / (1 << 20 if sys.platform == "darwin" else 1 << 10)


class TestLimits(tvg.TestLandedThroughSquash):
    test_landings = None  # the parent's table; this class borrows only its builders

    def large_scope(self):
        """Trunk: TRUNK commits, each replacing all LINES lines. Lane: FIXES fixes, never merged.
        Every fix adds two lines of its own that the trunk also adds, one in even commits and one
        in odd, so its search cannot skip any trunk commit; its other lines never reach the trunk."""
        out, mark = [], [0]

        def commit(ref, parent, text):
            mark[0] += 1
            out.append(f"commit refs/heads/{ref}\nmark :{mark[0]}\ncommitter t <t@t> {1700000000 + mark[0]} +0000\n"
                       f"data 1\nc\n" + (f"from :{parent}\n" if parent else "") +
                       f"M 100644 inline app.go\ndata {len(text)}\n{text}\n")
            return mark[0]

        base = "".join(f"\tbase value {i} ".ljust(WIDTH, "x") + "\n" for i in range(LINES))
        fork = tip = commit("big", None, base)
        for t in range(TRUNK):
            tip = commit("big", tip, "".join(
                f"\tshared line {f} {t % 2}\n" for f in range(FIXES)) + "".join(
                f"\ttrunk commit {t} value {i} ".ljust(WIDTH, "x") + "\n" for i in range(LINES)))
        lane, fixes = commit("lane", fork, base + "\tlane start\n"), []
        text = base + "\tlane start\n"
        for f in range(FIXES):
            text += "".join(f"\tfix {f} guard {i}\n" for i in range(8)) + f"\tshared line {f} 0\n\tshared line {f} 1\n"
            lane = commit("lane", lane, text)
            fixes.append(lane)
        marks = os.path.join(self.tmp.name, "marks")
        subprocess.run(["git", "-C", self.svc, "fast-import", "--quiet", f"--export-marks={marks}"],
                       input="".join(out), text=True, check=True, capture_output=True)
        with open(marks) as fh:
            sha = dict(line[1:].split() for line in fh)
        tvg.git(self.svc, "checkout", "-q", "big")
        b, head = sha[str(fork)], sha[str(fork + TRUNK + 1)]
        recs = [self.review("5.1-r1", b, head)]
        for n, m in enumerate(fixes, 1):
            recs += [self.finding("5.1-r1", n, b, head), self.fixed(f"5.1-r1-0{n}", sha[str(m)])]
        self.append(*recs)

    def gate_cmd(self):
        return [sys.executable, script("verdict-gate.py"), "--scope", self.scope, "--unit", "5.1", "--json",
                "--blocking"]

    def test_large_scope_stays_under_the_ceilings(self):
        self.large_scope()
        env = dict(self.env, VERIFY_LANDED_CACHE="0")
        code, out, peak = measured(self.gate_cmd(), env, SECONDS)
        self.assertEqual(code, 1, f"killed at {SECONDS} s, or not blocked: {out[-500:]}")
        ids = {b["id"] for b in json.loads(out)["blocks"]}
        self.assertLessEqual({f"unmerged:5.1-r1-0{n}" for n in range(1, FIXES + 1)}, ids)
        self.assertLess(peak, PEAK_MB, "peak memory in MB")

    def test_a_search_cut_short_blocks_a_fix_that_did_land(self):
        self.build("squash")
        env = dict(self.env, VERIFY_LANDED_CACHE="0")
        gate = self.gate_cmd()
        cut = [sys.executable, "-c", "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); import landed_lib; "
               "landed_lib.CALL_BUDGET = 1; sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')",
               SCRIPTS, *gate[1:]]
        for name, cmd, want in (("whole search", gate, 0), ("cut short", cut, 1)):
            with self.subTest(name):
                code, out, _ = measured(cmd, env, SECONDS)
                doc = json.loads(out)
                self.assertEqual(code, want, doc["messages"])
                self.assertEqual("unmerged:5.1-r1-01" in [b["id"] for b in doc["blocks"]], bool(want))
                self.assertEqual("capped or skipped by its budget" in out, bool(want))


if __name__ == "__main__":
    unittest.main()

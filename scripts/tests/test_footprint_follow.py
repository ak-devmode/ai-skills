"""footprint-follow.sh: the exact services dispatched, and a failed deploy is never exit 0."""
import os
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "footprint-follow.sh")
GH = """#!/bin/sh
echo "$@" >> "$LOG"
case "$1 $2" in
  "workflow run") printf '%s\n' "$URL" ;;
  "run list") echo 999 ;;
  "run view")
    [ "$3" = 77 ] || { echo "completed success"; exit 0; }
    n=$(grep -c "^run view" "$LOG"); [ "$n" -gt "$LOST" ] || exit 1
    echo "$RESULT" ;;
esac
"""
URL = "https://github.com/o/r/actions/runs/77"


class FootprintFollow(unittest.TestCase):
    def go(self, *args, result="completed success", url=URL, lost=0):
        with tempfile.TemporaryDirectory() as d:
            gh, log = os.path.join(d, "gh"), os.path.join(d, "log")
            with open(gh, "w") as fh:
                fh.write(GH)
            os.chmod(gh, 0o755)
            open(log, "w").close()
            env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"], LOG=log, RESULT=result,
                       URL=url, LOST=str(lost), FOLLOW_SLEEP="0")
            p = subprocess.run(["bash", SCRIPT, *args], capture_output=True, text=True, env=env, check=False)
            with open(log) as fh:
                return p, fh.read()

    def test_dispatches_exactly_the_moved_services(self):
        p, log = self.go("--footprint", "padma", "--skip", "wellmed-hq", "wellmed-finance", "wellmed-hq", "wellmed-fe")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("-f footprint=padma -f env=production -f services=finance,fe", log)

    def test_nothing_to_deploy_dispatches_nothing(self):
        p, log = self.go("--footprint", "padma", "--skip", "wellmed-hq", "wellmed-hq")
        self.assertEqual((p.returncode, log), (0, ""))

    def test_only_its_own_run_decides(self):  # every other run in the fake succeeded
        p, log = self.go("--footprint", "padma", "wellmed-finance", result="completed failure")
        self.assertEqual(p.returncode, 1)
        self.assertIn("run 77: failure", p.stderr)
        self.assertNotIn("run list", log)

    def test_no_single_run_id_is_a_failure(self):
        for url in ("", "queued", URL + "\n" + URL.replace("77", "78")):
            p, log = self.go("--footprint", "padma", "wellmed-finance", url=url)
            self.assertEqual(p.returncode, 1, url)
            self.assertNotIn("run view", log)

    def test_a_dropped_read_is_retried_but_not_forever(self):
        self.assertEqual(self.go("--footprint", "padma", "wellmed-finance", lost=3)[0].returncode, 0)
        self.assertEqual(self.go("--footprint", "padma", "wellmed-finance", lost=99)[0].returncode, 1)

    def test_no_footprint_or_no_repo_is_usage(self):
        self.assertEqual(self.go("wellmed-finance")[0].returncode, 2)
        self.assertEqual(self.go("--footprint", "padma")[0].returncode, 2)


if __name__ == "__main__":
    unittest.main()

"""footprint-follow.sh: the exact services dispatched, and a failed deploy is never exit 0."""
import os
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "footprint-follow.sh")
GH = """#!/bin/sh
echo "$@" >> "$LOG"
case "$1 $2" in
  "api user") echo me ;;
  "run list") echo "$RUN_ID" ;;
  "run view") echo "$CONCLUSION" ;;
esac
"""


class FootprintFollow(unittest.TestCase):
    def go(self, *args, conclusion="success", run_id="77"):
        with tempfile.TemporaryDirectory() as d:
            gh, log = os.path.join(d, "gh"), os.path.join(d, "log")
            with open(gh, "w") as fh:
                fh.write(GH)
            os.chmod(gh, 0o755)
            open(log, "w").close()
            env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"], LOG=log, CONCLUSION=conclusion,
                       RUN_ID=run_id, FOLLOW_TRIES="2", FOLLOW_SLEEP="0")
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

    def test_a_failed_or_missing_run_is_a_failure(self):
        self.assertEqual(self.go("--footprint", "padma", "wellmed-finance", conclusion="failure")[0].returncode, 1)
        self.assertEqual(self.go("--footprint", "padma", "wellmed-finance", conclusion="")[0].returncode, 1)
        self.assertEqual(self.go("--footprint", "padma", "wellmed-finance", run_id="")[0].returncode, 1)

    def test_no_footprint_or_no_repo_is_usage(self):
        self.assertEqual(self.go("wellmed-finance")[0].returncode, 2)
        self.assertEqual(self.go("--footprint", "padma")[0].returncode, 2)


if __name__ == "__main__":
    unittest.main()

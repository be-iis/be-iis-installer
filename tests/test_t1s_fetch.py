"""Reproduce source failures without network access or kernel headers."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

COMMON = Path(__file__).resolve().parents[1] / "tools/kernel/t1s_source_common.sh"


class FetchTest(unittest.TestCase):
    def fetch(self, scenario, count, success):
        with tempfile.TemporaryDirectory() as work:
            dest = Path(work) / "driver.c"
            dest.write_text("existing")
            proc = subprocess.run(["bash", "-c", r'''
set -eu
source "$1"
sleep() { echo "$1" >> waits; }
wget() {
    echo attempt >> calls
    while [[ $1 != -O ]]; do shift; done
    echo incomplete > "$2"
    case "$SCENARIO" in
        missing) echo 'ERROR 404: Not Found.' >&2; return 8 ;;
        empty) : > "$2"; return 0 ;;
        retry) if [[ $(wc -l < calls) == 3 ]]; then echo complete > "$2"; return 0; fi ;;
    esac
    echo "ERROR 503: Service Unavailable." >&2
    return 8
}
t1s_fetch https://example.invalid/driver.c driver.c
''', "test", COMMON], cwd=work, text=True, capture_output=True,
                                  env=dict(os.environ, SCENARIO=scenario))
            self.assertEqual(proc.returncode == 0, success, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertIn("https://example.invalid/driver.c", proc.stderr)
            self.assertEqual(len((dest.parent / "calls").read_text().splitlines()), count)
            self.assertEqual(dest.read_text().strip(), "complete" if success else "existing")
            self.assertFalse(list(dest.parent.glob("driver.c.tmp.*")))
            if count > 1:
                self.assertEqual((dest.parent / "waits").read_text().splitlines(),
                                 ["1", "2", "4"][:count-1])

    def test_retry(self):
        self.fetch("retry", 3, True)

    def test_missing(self):
        self.fetch("missing", 1, False)

    def test_empty(self):
        self.fetch("empty", 4, False)

    def test_unavailable(self):
        self.fetch("unavailable", 4, False)

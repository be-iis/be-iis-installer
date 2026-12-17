import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import install_tasks as planner


class CanRevisionTest(unittest.TestCase):
    def test_shared_targets(self):
        owner = "BE-IIS-HPP-CAN-FD-SIC-REVB"
        revision = "BE-IIS-HPP-CAN-FD-SIC-REVC"
        self.assertNotIn(revision, planner.TASKS)
        for key in ("can", "can-revc", revision):
            self.assertEqual(planner.ALIASES[key], owner)
        self.assertEqual(planner.PRODUCT_MODULES[owner][0], "mcp251xfd")
        self.assertCountEqual([label for label, _ in planner.TASKS[owner][1]],
                              [f"Overlay BE-IIS-HPP-CAN-SIC-{i}.dtbo" for i in ("I", "II", "III")])

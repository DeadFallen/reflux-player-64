"""Exercise disk admission and cancel a synthetic process group."""
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from e050_disk import DiskBudgetError
from e050_watch_disk import run


class WatchTest(unittest.TestCase):
    def test_refuses_to_launch_when_below_floor(self):
        guard = Mock()
        guard.check.side_effect = DiskBudgetError("inodes")
        with patch("e050_watch_disk.subprocess.Popen") as popen:
            with self.assertRaisesRegex(DiskBudgetError, "inodes"):
                run([sys.executable, "-c", "raise SystemExit(2)"], [guard])
            popen.assert_not_called()

    def test_terminates_running_group_on_budget_drop(self):
        guard = Mock()
        guard.check.side_effect = [None, DiskBudgetError("blocks")]
        with patch("e050_watch_disk.subprocess.Popen", wraps=subprocess.Popen) as popen:
            with self.assertRaisesRegex(DiskBudgetError, "blocks"):
                run([sys.executable, "-c", "import time; time.sleep(60)"], [guard], interval=.05)
            self.assertTrue(popen.call_args.kwargs["start_new_session"])
        self.assertEqual(guard.check.call_count, 2)

    def test_preserves_command_exit_status(self):
        self.assertEqual(run([sys.executable, "-c", "raise SystemExit(7)"], [Mock()]), 7)


if __name__ == "__main__":
    unittest.main()

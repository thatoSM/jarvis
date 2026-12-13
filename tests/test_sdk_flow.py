"""Runs tests/sdk_flow_check.py in its own process: it needs the real google-genai SDK,
while test_commands.py swaps that SDK for a fake inside the main test process."""
import os
import subprocess
import sys
import unittest

CHECK = os.path.join(os.path.dirname(__file__), "sdk_flow_check.py")


class RealSdkFlowTest(unittest.TestCase):
    def test_tools_work_through_the_real_sdk(self):
        result = subprocess.run([sys.executable, CHECK], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("sdk flow ok", result.stdout)


if __name__ == "__main__":
    unittest.main()

import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class WrongWayToRunTests(unittest.TestCase):
    """Running a package file directly used to end in a confusing 'relative import' error."""

    def run_file(self, name):
        return subprocess.run([sys.executable, str(ROOT / "leave_assistant" / name)], cwd=ROOT / "leave_assistant",
                              capture_output=True, text=True, timeout=60)

    def test_running_a_file_directly_explains_how_to_run_it(self):
        for name, module in (("web.py", "web"), ("server.py", "server"), ("cli.py", "cli")):
            r = self.run_file(name)
            self.assertNotEqual(r.returncode, 0, name)
            self.assertIn(f"python -m leave_assistant.{module}", r.stderr, name)
            self.assertNotIn("relative import", r.stderr, name)


if __name__ == "__main__":
    unittest.main()

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "jobfinder.py"


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), *map(str, args)], capture_output=True, text=True, check=False)

    def test_merge_and_validate_from_files(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "jobs.json"
            fixture = ROOT / "examples" / "demo-jobs.json"
            result = self.run_cli("merge", "--inputs", fixture, fixture, "--out", output)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(len(data["jobs"]), 3)
            self.assertEqual(sum(row["shortlist"] for row in data["jobs"]), 2)
            result = self.run_cli("validate", "--input", output)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_location_survives_profile_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            profile, output = Path(directory) / "profile.json", Path(directory) / "plan.json"
            profile.write_text(json.dumps({"target_roles": ["Data analyst"]}), encoding="utf-8")
            result = self.run_cli("plan", "--profile", profile, "--out", output)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(data["clarifications"])
            self.assertEqual(data["queries"], [])

    def test_invalid_json_is_a_clear_cli_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.json"
            path.write_text("{broken", encoding="utf-8")
            result = self.run_cli("validate", "--input", path)
            self.assertEqual(result.returncode, 2)
            self.assertTrue(result.stderr.startswith("Error:"))
            self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()

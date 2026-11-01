import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_release import private_filename, scan_text


class ReleaseTests(unittest.TestCase):
    def test_secret_matches_report_locations_without_values(self):
        sample = ("ghp_" + "x" * 36).encode()
        findings = scan_text(sample, "sample.py")
        self.assertEqual(findings[0]["rule"], "GitHub token")
        self.assertNotIn(sample.decode(), str(findings))

    def test_private_outputs_are_not_release_examples(self):
        for name in (".env", "my-resume.docx", "profile.json", "runs/report.csv", "examples/personal-profile.json"):
            self.assertTrue(private_filename(name), name)
        for name in ("README.md", "scripts/jobfinder.py", "examples/profile.json", "examples/demo-tracker.xlsx"):
            self.assertFalse(private_filename(name), name)

    def test_ignore_rules_cover_personal_data_and_credentials(self):
        root = Path(__file__).resolve().parents[1]
        try:
            checkout = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=root, stderr=subprocess.DEVNULL).decode().strip()
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("Ignore rules are checked in a Git checkout")
        if Path(checkout).resolve() != root:
            self.skipTest("This download is not a Git checkout")
        names = [".env", ".env.local", "candidate.json", "results.jsonl", "resume.txt", "resume.pdf", "resume.docx", "tracker.xlsx", "notes.csv", "secret.pem", "runs/a.md", "private/a.md", ".aws/credentials", "output/test.zip"]
        result = subprocess.run(["git", "check-ignore", "--no-index", "--stdin", "-z"], input=("\0".join(names) + "\0").encode(), capture_output=True, check=False)
        self.assertEqual(set(filter(None, result.stdout.decode().split("\0"))), set(names))
        allowed = ["SKILL.md", "scripts/jobfinder.py", "examples/profile.json", "examples/demo-tracker.xlsx", "assets/resume-templates/technical.md"]
        result = subprocess.run(["git", "check-ignore", "--no-index", "--stdin", "-z"], input=("\0".join(allowed) + "\0").encode(), capture_output=True, check=False)
        self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()

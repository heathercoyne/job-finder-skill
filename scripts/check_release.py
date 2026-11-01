from __future__ import annotations

import argparse
import io
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

SAFE_EXAMPLES = {"examples/demo-jobs.json", "examples/profile.json", "examples/sources.json", "examples/demo-tracker.xlsx"}
PRIVATE_SUFFIXES = {".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".txt", ".xlsx", ".xls", ".xlsm", ".pdf", ".doc", ".docx", ".odt", ".rtf", ".zip", ".pem", ".key", ".p12", ".pfx", ".log"}
PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "OpenAI-style key": re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,})"),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    "Slack token": re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{16,}"),
    "credential assignment": re.compile(r'''(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)\s*[:=]\s*["'][A-Za-z0-9_+/=-]{12,}["']'''),
    "personal machine path": re.compile(r"(?:[A-Za-z]:\\Users\\[^\\\s]+|/(?:Users|home)/[^/\s]+)"),
}


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.PIPE)


def scan_text(content, label):
    text = content.decode("utf-8", errors="replace")
    return [{"path": label, "rule": name, "line": text.count("\n", 0, match.start()) + 1}
            for name, pattern in PATTERNS.items() for match in pattern.finditer(text)]


def scan_blob(content, label):
    findings = scan_text(content, label)
    if label.endswith(".xlsx"):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                for name in archive.namelist():
                    if name.endswith((".xml", ".rels")):
                        findings.extend(scan_text(archive.read(name), label + ":" + name))
        except zipfile.BadZipFile:
            findings.append({"path": label, "rule": "invalid workbook archive"})
    return findings


def private_filename(name):
    path = Path(name)
    if name in SAFE_EXAMPLES or name == "requirements.txt":
        return False
    return (path.suffix.casefold() in PRIVATE_SUFFIXES or path.name.startswith(".env")
            or path.name in {".netrc", ".npmrc", ".pypirc"}
            or any(part in {"private", "runs", "output", "resumes", ".ssh", ".aws"} for part in path.parts))


def scan_history():
    objects = git("rev-list", "--objects", "--all").decode().splitlines()
    findings, count = [], 0
    for revision in git("rev-list", "--all").decode().splitlines():
        for name in filter(None, git("ls-tree", "-r", "--name-only", "-z", revision).decode().split("\0")):
            if private_filename(name):
                findings.append({"path": f"history:{revision[:12]}:{name}", "rule": "private/generated file in history"})
    with subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        for item in objects:
            oid, _, label = item.partition(" ")
            process.stdin.write((oid + "\n").encode())
            process.stdin.flush()
            header = process.stdout.readline().decode().split()
            if len(header) != 3:
                raise ValueError("Could not inspect a Git object")
            _, kind, length = header
            content = process.stdout.read(int(length))
            process.stdout.read(1)
            if kind == "blob":
                count += 1
                context = f"history:{oid[:12]}:{label}"
                findings.extend(scan_blob(content, context))
            elif kind == "commit":
                findings.extend(scan_text(content, f"commit:{oid[:12]}"))
        process.stdin.close()
        process.wait()
    return findings, count


def main():
    parser = argparse.ArgumentParser(description="Check release files and optional Git history without printing secret values.")
    parser.add_argument("--history", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    try:
        root = Path(git("rev-parse", "--show-toplevel").decode().strip())
        if root.resolve() != Path(__file__).resolve().parents[1]:
            raise ValueError("Run this check in the skill's Git checkout; ZIP downloads do not include Git history")
        names = git("ls-files", "--full-name", "--cached", "--others", "--exclude-standard", "-z").decode().split("\0")
        findings, checked = [], 0
        for name in sorted(set(filter(None, names))):
            path = root / name
            if not path.is_file():
                continue
            checked += 1
            if private_filename(name):
                findings.append({"path": name, "rule": "private/generated file in release"})
            findings.extend(scan_blob(path.read_bytes(), name))
        history_findings, objects = scan_history() if args.history else ([], 0)
        result = {"files_checked": checked, "historical_blobs_checked": objects,
                  "findings": findings + history_findings}
        encoded = json.dumps(result, indent=2) + "\n"
        if args.out:
            target = Path(args.out)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 1 if result["findings"] else 0
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        detail = str(error) if isinstance(error, ValueError) else type(error).__name__
        print(f"Release check failed: {detail}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

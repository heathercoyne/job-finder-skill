from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from jobdata import protect_inputs, write_json

VAGUE = re.compile(r"\b(results[- ]driven|dynamic professional|proven track record|synerg\w*|passionate professional|go-getter|thought leader)\b", re.I)
PLACEHOLDER = re.compile(r"\[[^\]\n]+\]|\b(?:TBD|TODO|INSERT METRIC|XX%)\b", re.I)
NUMBER = re.compile(r"(?<!\w)\d+(?:[.,]\d+)*(?:%|[kKmM])?(?!\w)")


def audit(source, draft):
    original_numbers = set(NUMBER.findall(source))
    findings = []
    for index, line in enumerate(draft.splitlines(), 1):
        visible = re.sub(r"!?\[([^\]\n]+)\]\([^\s)]+\)", r"\1", line)
        if PLACEHOLDER.search(visible):
            findings.append({"line": index, "kind": "placeholder", "detail": "Resolve the placeholder before delivering the final resume."})
        if VAGUE.search(line):
            findings.append({"line": index, "kind": "wording", "detail": "Check whether a concrete contribution would say more than this phrase."})
        if re.match(r"^\s*[-*•]\s+", line) and len(line.split()) > 45:
            findings.append({"line": index, "kind": "long_bullet", "detail": "Review for a shorter, easier-to-scan bullet."})
        for number in sorted(set(NUMBER.findall(line)) - original_numbers):
            findings.append({"line": index, "kind": "new_number", "value": number, "detail": "Check against supplied facts or user confirmation; new does not necessarily mean incorrect."})
    return {"findings": findings, "word_count": len(draft.split()),
            "note": "Mechanical review prompts only. This is not fact verification, a layout check or an ATS/hiring score."}


def main():
    parser = argparse.ArgumentParser(description="Review extracted resume text without changing it or sending it anywhere.")
    parser.add_argument("--source", required=True)
    parser.add_argument("--draft", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        protect_inputs(args.out, [args.source, args.draft])
        source = Path(args.source).read_text(encoding="utf-8-sig")
        draft = Path(args.draft).read_text(encoding="utf-8-sig")
        result = audit(source, draft)
        write_json(args.out, result)
        print(f"Saved {args.out}: {len(result['findings'])} review prompts")
        return 0
    except (ValueError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

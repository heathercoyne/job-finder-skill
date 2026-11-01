from __future__ import annotations

import argparse
import sys

from jobdata import make_plan, merge_jobs, normalize, protect_inputs, read_json, write_json


def main():
    parser = argparse.ArgumentParser(description="Plan, collect and merge job research for an Excel tracker.")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="Generate search queries and missing-input questions")
    plan.add_argument("--profile", required=True)
    plan.add_argument("--out", required=True)
    collect = commands.add_parser("collect", help="Read public ATS feeds and JobPosting JSON-LD pages")
    collect.add_argument("--sources", required=True)
    collect.add_argument("--out", required=True)
    collect.add_argument("--cache", default=".cache/job-finder")
    collect.add_argument("--workers", type=int, default=4)
    collect.add_argument("--delay", type=float, default=1.0)
    collect.add_argument("--max-requests", type=int, default=100)
    collect.add_argument("--max-seconds", type=float, default=300)
    collect.add_argument("--max-records", type=int, default=500)
    collect.add_argument("--refresh", action="store_true")
    collect.add_argument("--title", action="append", default=[])
    collect.add_argument("--location", action="append", default=[])
    merge = commands.add_parser("merge", help="Deduplicate agent and collector envelopes")
    merge.add_argument("--inputs", nargs="+", required=True)
    merge.add_argument("--out", required=True)
    validate = commands.add_parser("validate", help="Validate identity, links, types and shortlist evidence")
    validate.add_argument("--input", required=True)
    args = parser.parse_args()
    try:
        if args.command != "validate":
            paths = {"plan": [getattr(args, "profile", "")], "collect": [getattr(args, "sources", "")], "merge": getattr(args, "inputs", [])}
            protect_inputs(args.out, paths[args.command])
        if args.command == "plan":
            result = make_plan(read_json(args.profile))
        elif args.command == "collect":
            from collector import collect_sources
            result = collect_sources(read_json(args.sources), args)
        elif args.command == "merge":
            jobs, coverage = [], []
            for path in args.inputs:
                value = read_json(path)
                jobs.extend(value["jobs"])
                coverage.extend(value.get("coverage", []))
            result = {"schema_version": 1, "jobs": merge_jobs(jobs), "coverage": coverage}
        else:
            value = read_json(args.input)
            jobs = [normalize(j) for j in value["jobs"]]
            if len({j["id"] for j in jobs}) != len(jobs):
                raise ValueError("Duplicate job IDs; run merge first")
            keys = [key for job in jobs for key in job["identity_keys"]]
            if len(keys) != len(set(keys)):
                raise ValueError("Duplicate job links/identities; run merge first")
            print(f"Valid: {len(jobs)} jobs, {sum(j['shortlist'] for j in jobs)} shortlisted")
            return 0
        write_json(args.out, result)
        print(f"Saved {args.out}")
        return 0
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

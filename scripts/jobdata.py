from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

UNKNOWN = {"", "Not listed", "Unassessed", "Needs review", "Unavailable", "Not rechecked"}
ENUMS = {
    "match_type": {"Exact", "Adjacent", "Resume-based", "Unassessed"},
    "fit": {"Strong", "Possible", "Needs review"},
    "work_mode": {"Remote", "Hybrid", "On-site", "Not listed"},
    "listing_status": {"Open", "Closed", "Expired", "Unavailable", "Not rechecked", "Example"},
}
TRACKING = {"gh_src", "lever-source", "lever-origin", "gclid", "fbclid"}
USER_FIELDS = {"status", "priority", "applied_on", "interview_on", "follow_up_on", "outcome", "notes"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(target)


def canonical_url(value):
    if not isinstance(value, str) or not value:
        return ""
    parts = urlsplit(value.strip())
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.port not in (None, 443):
        raise ValueError("Expected an HTTPS URL on port 443 without embedded credentials")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in TRACKING]
    return urlunsplit(("https", parts.hostname.lower(), parts.path.rstrip("/") or "/", urlencode(sorted(query)), ""))


def identity_keys(job):
    keys = set(job.get("identity_keys") or [])
    provider, board, source_id = (str(job.get(k) or "") for k in ("provider", "board", "source_id"))
    if provider in {"greenhouse", "lever", "ashby"} and board and source_id:
        keys.add(f"ats:{provider}:{board.casefold()}:{source_id}")
    for field in ("posting_url", "apply_url"):
        url = canonical_url(job.get(field))
        if url:
            keys.add("url:" + url)
    return sorted(keys)


def normalize(job):
    result = {k: v for k, v in job.items() if k not in USER_FIELDS}
    for field in ("company", "title", "posting_url"):
        if not isinstance(result.get(field), str) or not result[field].strip():
            raise ValueError(f"Missing {field}")
        result[field] = result[field].strip()
    result["posting_url"] = canonical_url(result["posting_url"])
    if result.get("apply_url"):
        result["apply_url"] = canonical_url(result["apply_url"])
    for field, default in (("match_type", "Unassessed"), ("fit", "Needs review"),
                           ("work_mode", "Not listed"), ("listing_status", "Unavailable")):
        result.setdefault(field, default)
        if result[field] not in ENUMS[field]:
            raise ValueError(f"Invalid {field}: {result[field]}")
    for field in ("salary_min", "salary_max"):
        val = result.get(field)
        if val is not None and (isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val)):
            raise ValueError(f"{field} must be a finite number or null")
    if result.get("salary_min") is not None and result.get("salary_max") is not None:
        if result["salary_min"] > result["salary_max"]:
            raise ValueError("salary_min exceeds salary_max")
    for field in ("date_posted", "deadline", "verified_at", "first_found"):
        if result.get(field):
            datetime.fromisoformat(str(result[field]).replace("Z", "+00:00"))
    if not isinstance(result.get("shortlist", False), bool):
        raise ValueError("shortlist must be boolean")
    result.setdefault("shortlist", False)
    if result["shortlist"] and result["listing_status"] != "Example":
        if not result.get("verified_at") or not result.get("evidence"):
            raise ValueError("Shortlisted jobs require verified_at and source evidence")
        if result["listing_status"] != "Open" or result["match_type"] == "Unassessed":
            raise ValueError("Shortlisted jobs must be open and assessed")
    evidence = result.setdefault("evidence", [])
    if not isinstance(evidence, list):
        raise ValueError("evidence must be an array")
    for entry in evidence:
        if not isinstance(entry, dict) or not entry.get("field") or not entry.get("text") or not entry.get("fetched_at"):
            raise ValueError("Evidence requires field, text, url and fetched_at")
        if not canonical_url(entry.get("url")):
            raise ValueError("Missing evidence URL")
        datetime.fromisoformat(entry["fetched_at"].replace("Z", "+00:00"))
    result["identity_keys"] = identity_keys(result)
    primary = next((x for x in result["identity_keys"] if x.startswith("ats:")), "url:" + result["posting_url"])
    result["id"] = "job-" + hashlib.sha256(primary.encode()).hexdigest()[:20]
    if not result.get("first_found"):
        result["first_found"] = result.get("verified_at") or now()
    return result


def merge_jobs(jobs):
    groups, lookup = {}, {}
    for raw in jobs:
        job = normalize(raw)
        matches = {lookup[k] for k in job["identity_keys"] if k in lookup}
        if len(matches) > 1:
            raise ValueError("Ambiguous identity bridge; review conflicting requisition URLs")
        group_id = next(iter(matches), job["id"])
        if group_id in groups:
            old = groups[group_id]
            old_ats = {k for k in old["identity_keys"] if k.startswith("ats:")}
            new_ats = {k for k in job["identity_keys"] if k.startswith("ats:")}
            if old_ats and new_ats and not old_ats.intersection(new_ats):
                raise ValueError("Different requisitions share a URL; review before merging")
            def timestamp(value):
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if value else datetime.min
                return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)

            older, newer = sorted((old, job), key=lambda x: timestamp(x.get("verified_at")))
            combined = dict(older)
            for key, value in newer.items():
                if key in {"evidence", "identity_keys", "id", "first_found", "shortlist"}:
                    continue
                if value is not None and value != [] and not (isinstance(value, str) and value in UNKNOWN):
                    combined[key] = value
            combined["shortlist"] = old.get("shortlist", False) or job.get("shortlist", False)
            if combined.get("listing_status") in {"Closed", "Expired"}:
                combined["shortlist"] = False
            combined["identity_keys"] = sorted(set(old["identity_keys"] + job["identity_keys"]))
            combined["first_found"] = min((old["first_found"], job["first_found"]), key=timestamp)
            unique = {json.dumps(e, sort_keys=True): e for e in old["evidence"] + job["evidence"]}
            combined["evidence"] = list(unique.values())
            job = normalize(combined)
        groups[group_id] = job
        for key in job["identity_keys"]:
            lookup[key] = group_id
    return sorted(groups.values(), key=lambda x: (x["company"].casefold(), x["title"].casefold(), x["id"]))


def make_plan(profile):
    roles = profile.get("target_roles") or []
    questions = []
    if not roles:
        questions.append("Provide a target role or extract suitable role families from the resume.")
    if not profile.get("location_confirmed") or not profile.get("work_modes"):
        questions.append("Confirm work arrangement and acceptable work/commuting locations.")
    if "Remote" in profile.get("work_modes", []) and not profile.get("remote_regions"):
        questions.append("Which country will you work remotely from, and what regions/time zones are acceptable?")
    if any(x in profile.get("work_modes", []) for x in ("Hybrid", "On-site")) and not profile.get("locations"):
        questions.append("Which cities or commuting areas are acceptable for hybrid/on-site jobs?")
    lanes = {"Exact": roles}
    if not profile.get("exact_only"):
        lanes["Adjacent"] = profile.get("adjacent_roles") or []
    regions = list(dict.fromkeys((profile.get("locations") or []) + (profile.get("remote_regions") or [])))
    queries = []
    if not questions:
        for lane, titles in lanes.items():
            for title in titles:
                for region in regions:
                    for suffix in ("careers jobs", "site:boards.greenhouse.io OR site:job-boards.greenhouse.io", "site:jobs.lever.co OR site:jobs.ashbyhq.com"):
                        queries.append({"lane": lane, "query": f'"{title}" "{region}" {suffix}'})
                    if "Remote" in profile.get("work_modes", []):
                        queries.append({"lane": lane, "query": f'"{title}" remote "{region}" careers'})
    return {"clarifications": list(dict.fromkeys(questions)), "queries": queries,
            "target_count": profile.get("target_count", 50),
            "lanes": lanes, "note": "Use host web search; these queries do not execute a search."}

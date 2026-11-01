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
SENSITIVE_QUERY = {"api_key", "apikey", "access_token", "auth_token", "authorization", "client_secret", "password", "token"}
JOB_FIELDS = {
    "id", "identity_keys", "company", "title", "posting_url", "apply_url", "provider", "board", "source_id",
    "location", "work_mode", "remote_eligibility", "employment_type", "salary_text", "salary_min", "salary_max",
    "salary_currency", "salary_period", "date_posted", "deadline", "deadline_text", "requirements",
    "application_materials", "description", "match_type", "fit", "fit_reasons", "gaps", "listing_status",
    "shortlist", "exclusion_reason", "verified_at", "first_found", "evidence", "observed_at", "assessment",
}
ASSESSMENT = {"shortlist", "match_type", "fit"}
ASSESSMENT_TEXT = {"fit_reasons", "gaps", "exclusion_reason"}
SALARY = {"salary_text", "salary_min", "salary_max", "salary_currency", "salary_period"}
FACTS = JOB_FIELDS - ASSESSMENT - {"id", "identity_keys", "first_found", "verified_at", "evidence", "observed_at", "assessment"}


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


def protect_inputs(output, inputs):
    target = Path(output)
    for source in map(Path, inputs):
        if target.resolve() == source.resolve() or target.exists() and source.exists() and target.samefile(source):
            raise ValueError("Output must differ from all input files")


def canonical_url(value):
    if not isinstance(value, str) or not value:
        return ""
    parts = urlsplit(value.strip())
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.port not in (None, 443):
        raise ValueError("Expected an HTTPS URL on port 443 without embedded credentials")
    if any(k.casefold() in SENSITIVE_QUERY for k, _ in parse_qsl(parts.query)):
        raise ValueError("Credential-like URL parameters are not supported; use the public posting URL")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in TRACKING]
    return urlunsplit(("https", parts.hostname.lower(), parts.path.rstrip("/") or "/", urlencode(sorted(query)), ""))


def specific_apply_url(job):
    posting, apply = canonical_url(job.get("posting_url")), canonical_url(job.get("apply_url"))
    if not apply or apply == posting:
        return apply
    p, a = urlsplit(posting), urlsplit(apply)
    if p.netloc == a.netloc and p.path != "/" and a.path.startswith(p.path + "/") and set(parse_qsl(p.query)).issubset(parse_qsl(a.query)):
        return apply
    identifiers = [str(job.get("source_id") or "")] + [key.rsplit(":", 1)[-1] for key in job.get("identity_keys", []) if isinstance(key, str) and key.startswith("ats:")]
    values = a.path.split("/") + [value for _, value in parse_qsl(a.query)]
    return apply if any(len(value) >= 4 and value in values for value in identifiers) else ""


def identity_keys(job):
    supplied = job.get("identity_keys") or []
    if not isinstance(supplied, list) or any(not isinstance(key, str) or not key.startswith(("ats:", "url:")) for key in supplied):
        raise ValueError("identity_keys must be an array of ATS or URL keys")
    keys = {"url:" + canonical_url(key[4:]) if key.startswith("url:") else key for key in supplied}
    provider, board, source_id = (str(job.get(k) or "") for k in ("provider", "board", "source_id"))
    if provider in {"greenhouse", "lever", "ashby"} and board and source_id:
        keys.add(f"ats:{provider}:{board.casefold()}:{source_id}")
    apply = canonical_url(job.get("apply_url"))
    specific = specific_apply_url(job)
    if apply and not specific:
        keys.discard("url:" + apply)
    for url in (canonical_url(job.get("posting_url")), specific):
        if url:
            keys.add("url:" + url)
    return sorted(keys)


def time_key(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if value else datetime.min
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def known(field, value):
    return value is not None and value != [] and (field in ASSESSMENT_TEXT or not isinstance(value, str) or value not in UNKNOWN)


def normalize(job):
    if not isinstance(job, dict):
        raise ValueError("Each job must be an object")
    result = {k: v for k, v in job.items() if k in JOB_FIELDS}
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
    if result["match_type"] != "Unassessed":
        choice = result.get("assessment") or {key: result[key] for key in ASSESSMENT}
        if (not isinstance(choice, dict) or set(choice) != ASSESSMENT or not isinstance(choice.get("shortlist"), bool)
                or choice.get("match_type") not in ENUMS["match_type"] - {"Unassessed"} or choice.get("fit") not in ENUMS["fit"]):
            raise ValueError("Invalid assessment metadata")
        for key in ASSESSMENT:
            if result[key] != choice[key] and not (key == "shortlist" and not result[key] and result["listing_status"] in {"Closed", "Expired"}):
                raise ValueError("Assessment metadata disagrees with the decision; remove metadata when reassessing")
        result["assessment"] = choice
    if result["shortlist"] and result["listing_status"] != "Example":
        if not result.get("verified_at") or not result.get("evidence"):
            raise ValueError("Shortlisted jobs require verified_at and source evidence")
        if result["listing_status"] != "Open" or result["match_type"] == "Unassessed":
            raise ValueError("Shortlisted jobs must be open and assessed")
    evidence = result.setdefault("evidence", [])
    if not isinstance(evidence, list):
        raise ValueError("evidence must be an array")
    for entry in evidence:
        if not isinstance(entry, dict) or any(not isinstance(entry.get(key), str) or not entry[key].strip() for key in ("field", "text", "url", "fetched_at")):
            raise ValueError("Evidence requires field, text, url and fetched_at")
        if not canonical_url(entry.get("url")):
            raise ValueError("Missing evidence URL")
        datetime.fromisoformat(entry["fetched_at"].replace("Z", "+00:00"))
    result["evidence"] = [{key: entry[key] for key in ("field", "url", "text", "fetched_at")} for entry in evidence]
    result["identity_keys"] = identity_keys(result)
    primary = next((x for x in result["identity_keys"] if x.startswith("ats:")), "url:" + result["posting_url"])
    result["id"] = "job-" + hashlib.sha256(primary.encode()).hexdigest()[:20]
    if not result.get("first_found"):
        result["first_found"] = result.get("verified_at") or now()
    stamps = result.get("observed_at") or {}
    if not isinstance(stamps, dict) or any(key not in FACTS | {"_assessment", "_compensation"} or value is not None and not isinstance(value, str) for key, value in stamps.items()):
        raise ValueError("observed_at must map known fields to ISO timestamps or null")
    for value in stamps.values():
        time_key(value)
    stamps = dict(stamps)
    observed = result.get("verified_at")
    assessed = observed or result["first_found"]
    for key in FACTS:
        if key in result and known(key, result[key]):
            stamps.setdefault(key, assessed if key in ASSESSMENT_TEXT and result["match_type"] != "Unassessed" else observed)
    if result["match_type"] != "Unassessed":
        stamps.setdefault("_assessment", assessed)
    if any(key in result and known(key, result[key]) for key in SALARY):
        stamps.setdefault("_compensation", max((stamps[key] for key in SALARY if key in stamps), key=time_key))
    result["observed_at"] = stamps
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
            records = (old, job)
            combined, stamps = {}, {}
            for key in FACTS - SALARY:
                candidates = [record for record in records if key in record and known(key, record[key])]
                if candidates:
                    winner = max(candidates, key=lambda record: (time_key(record["observed_at"][key]), len(str(record[key])), json.dumps(record[key], sort_keys=True)))
                    combined[key], stamps[key] = winner[key], winner["observed_at"][key]
            compensation = [record for record in records if "_compensation" in record["observed_at"]]
            if compensation:
                winner = max(compensation, key=lambda record: (time_key(record["observed_at"]["_compensation"]), json.dumps({key: record.get(key) for key in sorted(SALARY)}, sort_keys=True)))
                for key in SALARY:
                    if key in winner:
                        combined[key] = winner[key]
                        if key in winner["observed_at"]:
                            stamps[key] = winner["observed_at"][key]
                stamps["_compensation"] = winner["observed_at"]["_compensation"]
            assessments = [record for record in records if record["match_type"] != "Unassessed"]
            if assessments:
                winner = max(assessments, key=lambda record: (time_key(record["observed_at"]["_assessment"]), not record["assessment"]["shortlist"], json.dumps(record["assessment"], sort_keys=True)))
                combined["assessment"] = winner["assessment"]
                combined.update(winner["assessment"])
                stamps["_assessment"] = winner["observed_at"]["_assessment"]
            if combined.get("listing_status") in {"Closed", "Expired"}:
                combined["shortlist"] = False
            combined["observed_at"] = stamps
            verified = [record["verified_at"] for record in records if record.get("verified_at")]
            if verified:
                combined["verified_at"] = max(verified, key=time_key)
            combined["identity_keys"] = sorted(set(old["identity_keys"] + job["identity_keys"]))
            combined["first_found"] = min((old["first_found"], job["first_found"]), key=time_key)
            unique = {json.dumps(e, sort_keys=True): e for e in old["evidence"] + job["evidence"]}
            combined["evidence"] = list(unique.values())
            job = normalize(combined)
        groups[group_id] = job
        for key in job["identity_keys"]:
            lookup[key] = group_id
    return sorted(groups.values(), key=lambda x: (x["company"].casefold(), x["title"].casefold(), x["id"]))


def make_plan(profile):
    if not isinstance(profile, dict):
        raise ValueError("Profile must be an object")
    array_fields = ("target_roles", "adjacent_roles", "locations", "work_modes", "remote_regions", "employment_types", "skills", "exclusions")
    for field in array_fields:
        value = profile.get(field, [])
        if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
            raise ValueError(f"{field} must be an array of nonblank strings")
    if any(mode not in {"Remote", "Hybrid", "On-site"} for mode in profile.get("work_modes", [])):
        raise ValueError("work_modes must use Remote, Hybrid or On-site")
    if "seniority" in profile and not isinstance(profile["seniority"], str):
        raise ValueError("seniority must be a string")
    for field in ("exact_only", "location_confirmed"):
        if field in profile and not isinstance(profile[field], bool):
            raise ValueError(f"{field} must be boolean")
    if isinstance(profile.get("target_count", 50), bool) or not isinstance(profile.get("target_count", 50), int) or profile.get("target_count", 50) < 1:
        raise ValueError("target_count must be a positive integer")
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
    constraints = {field: profile[field] for field in (*array_fields, "seniority", "exact_only", "location_confirmed") if field in profile}
    areas = [(mode, region) for mode in profile.get("work_modes", [])
             for region in (profile.get("remote_regions", []) if mode == "Remote" else profile.get("locations", []))]
    queries = []
    if not questions:
        for lane, titles in lanes.items():
            for title in titles:
                for mode, region in areas:
                    base = f'"{title}" "{region.split(",")[0].strip()}" {mode.lower()}'
                    seniority = profile.get("seniority", "").strip()
                    qualifiers = " ".join(filter(None, [seniority, " ".join(profile.get("employment_types", []))]))
                    for index, suffix in enumerate(("careers jobs", "(site:boards.greenhouse.io OR site:job-boards.greenhouse.io)", "(site:jobs.lever.co OR site:jobs.eu.lever.co OR site:jobs.ashbyhq.com)")):
                        query = " ".join(filter(None, [base, qualifiers if index == 0 else "", suffix]))
                        queries.append({"lane": lane, "work_mode": mode, "region": region, "query": query})
    tasks = [{"lane": lane, "roles": titles, "constraints": constraints,
              "query_indices": [i for i, query in enumerate(queries) if query["lane"] == lane],
              "deliverable": "Candidate jobs and coverage JSON; assess all constraints, including exclusions, before shortlisting."}
             for lane, titles in lanes.items() if titles and not questions]
    return {"clarifications": list(dict.fromkeys(questions)), "queries": queries,
            "target_count": profile.get("target_count", 50),
            "lanes": lanes, "constraints": constraints, "tasks": tasks,
            "note": "Use web search to run these queries. Apply the constraints to each result; queries alone cannot enforce eligibility."}

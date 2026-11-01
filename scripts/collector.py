from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import math
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from jobdata import canonical_url, merge_jobs, normalize, now, read_json, write_json

USER_AGENT = "JobFinderSkill/1.0"
MAX_BYTES = 5_000_000


def public_posting_api(url):
    parts = urlsplit(url)
    patterns = {
        "api.ashbyhq.com": r"/posting-api/job-board/[A-Za-z0-9_-]+",
        "boards-api.greenhouse.io": r"/v1/boards/[A-Za-z0-9_-]+/jobs",
        "api.lever.co": r"/v0/postings/[A-Za-z0-9_-]+",
        "api.eu.lever.co": r"/v0/postings/[A-Za-z0-9_-]+",
    }
    return parts.hostname in patterns and re.fullmatch(patterns[parts.hostname], parts.path) is not None


class CollectionError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def public_url(url):
    canonical_url(url)
    host = urlsplit(url).hostname
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as error:
        raise CollectionError(f"DNS unavailable: {host}") from error
    if not addresses or any(not ipaddress.ip_address(x[4][0]).is_global for x in addresses):
        raise CollectionError("Non-public network destination rejected")
    return url


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif tag in {"p", "div", "li", "br", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(value):
    if not value:
        return ""
    if isinstance(value, list):
        return "; ".join(filter(None, (plain(x) for x in value)))
    if isinstance(value, dict):
        return plain(value.get("name") or value.get("value") or value.get("description") or "")
    parser = TextParser()
    parser.feed(html.unescape(str(value)))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", "".join(parser.parts))).strip()


class Client:
    def __init__(self, cache, *, workers=4, delay=1.0, max_requests=100, max_seconds=300, refresh=False):
        self.cache = Path(cache)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.delay, self.limit = max(0.2, delay), max_requests
        self.end = time.monotonic() + max_seconds
        self.refresh, self.requests = refresh, 0
        self.lock = threading.RLock()
        self.origin_locks, self.last, self.robots, self.robot_delays = {}, {}, {}, {}

    def origin_lock(self, origin):
        with self.lock:
            return self.origin_locks.setdefault(origin, threading.RLock())

    def wait(self, seconds):
        if time.monotonic() + seconds >= self.end:
            raise CollectionError("Time budget reached")
        time.sleep(max(0, seconds))

    def network(self, url, check_robots=True):
        for _ in range(6):
            public_url(url)
            parts = urlsplit(url)
            origin = f"{parts.scheme}://{parts.netloc}"
            if check_robots:
                self.check_robots(origin, url)
            with self.origin_lock(origin):
                interval = max(self.delay, self.robot_delays.get(origin, 0))
                self.wait(max(0, self.last.get(origin, 0) + interval - time.monotonic()))
                with self.lock:
                    if self.requests >= self.limit or time.monotonic() >= self.end:
                        raise CollectionError("Request/time budget reached")
                    self.requests += 1
                request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json,text/html,text/plain;q=0.9"})
                try:
                    opener = build_opener(ProxyHandler({}), NoRedirect())
                    try:
                        response = opener.open(request, timeout=min(12, max(0.2, self.end - time.monotonic())))
                    except HTTPError as error:
                        response = error
                    with response:
                        code, headers = response.code, response.headers
                        data = response.read(MAX_BYTES + 1)
                    if len(data) > MAX_BYTES:
                        raise CollectionError("Response exceeds 5 MB cap")
                except (OSError, HTTPException) as error:
                    raise CollectionError(f"Request failed: {type(error).__name__}") from error
                finally:
                    self.last[origin] = time.monotonic()
            if code in {301, 302, 303, 307, 308}:
                if not headers.get("Location"):
                    raise CollectionError("Redirect without Location")
                url = urljoin(url, headers["Location"])
                continue
            encoding = headers.get_content_charset() or "utf-8"
            try:
                body = data.decode(encoding, errors="replace")
            except LookupError:
                body = data.decode("utf-8", errors="replace")
            return code, headers, body, url
        raise CollectionError("Redirect limit reached")

    def check_robots(self, origin, url):
        with self.origin_lock(origin):
            if origin not in self.robots:
                try:
                    code, _, text, _ = self.network(origin + "/robots.txt", check_robots=False)
                    if code in {404, 410}:
                        self.robots[origin] = True
                    elif code == 401:
                        self.robots[origin] = "public-api-only"
                    elif code == 200:
                        parser = RobotFileParser()
                        parser.parse(text.splitlines())
                        self.robots[origin] = parser
                        delay = parser.crawl_delay(USER_AGENT) or parser.crawl_delay("*") or 0
                        rate = parser.request_rate(USER_AGENT) or parser.request_rate("*")
                        self.robot_delays[origin] = max(delay, rate.seconds / rate.requests if rate and rate.requests else 0)
                    else:
                        self.robots[origin] = False
                except (CollectionError, ValueError):
                    self.robots[origin] = False
            rule = self.robots[origin]
            allowed = rule is True or rule == "public-api-only" and public_posting_api(url)
            if isinstance(rule, RobotFileParser):
                allowed = rule.can_fetch(USER_AGENT, url)
            if not allowed:
                raise CollectionError("Robots disallow or robots unavailable")

    def get(self, url):
        if not canonical_url(url):
            raise ValueError("Source URL must be a nonblank HTTPS URL")
        path = self.cache / (hashlib.sha256(url.encode()).hexdigest() + ".json")
        if path.exists() and not self.refresh:
            try:
                saved = read_json(path)
                stamp = datetime.fromisoformat(saved["fetched_at"])
                if saved["url"] == url and 0 <= (datetime.now(timezone.utc) - stamp).total_seconds() < 21600:
                    return saved
            except (ValueError, OSError, KeyError, TypeError):
                pass
        for attempt in range(2):
            code, headers, body, final = self.network(url)
            if code in {429, 503} and attempt == 0:
                retry = headers.get("Retry-After", "2")
                try:
                    delay = float(retry)
                except ValueError:
                    try:
                        delay = (parsedate_to_datetime(retry) - datetime.now(timezone.utc)).total_seconds()
                    except (ValueError, TypeError):
                        delay = 2
                if delay > 20:
                    raise CollectionError(f"HTTP {code}; Retry-After exceeds retry budget")
                self.wait(max(1, delay))
                continue
            if code != 200:
                raise CollectionError(f"HTTP {code}; availability not established")
            result = {"url": url, "final_url": final, "body": body, "fetched_at": now()}
            write_json(path, result)
            return result
        raise CollectionError("Retry budget reached")


def base(source, item, fetched, url, description):
    return {
        "provider": source["provider"], "board": source.get("board", ""),
        "source_id": str(item.get("id") or ""), "company": source.get("company") or source.get("board") or "Unknown employer",
        "title": item.get("title") or item.get("text") or "", "posting_url": url,
        "description": plain(description), "requirements": "Not listed", "application_materials": "Not listed",
        "verified_at": fetched["fetched_at"], "first_found": fetched["fetched_at"],
        "listing_status": "Open", "shortlist": False,
        "evidence": [{"field": "posting", "url": fetched["final_url"],
                      "text": (plain(description) or plain(item.get("title") or item.get("text")))[:1000],
                      "fetched_at": fetched["fetched_at"]}],
    }


def parse_greenhouse(source, payload, fetched):
    jobs = []
    for item in payload["jobs"]:
        job = base(source, item, fetched, item["absolute_url"], item.get("content", ""))
        job["location"] = plain(item.get("location"))
        job["apply_url"] = item["absolute_url"]
        jobs.append(normalize(job))
    return jobs


def parse_lever(source, payload, fetched):
    jobs = []
    for item in payload:
        desc = "\n".join([item.get("descriptionPlain") or item.get("description", "")] +
                         [plain(x.get("text")) + "\n" + plain(x.get("content")) for x in item.get("lists", [])] +
                         [plain(item.get("additionalPlain") or item.get("additional"))])
        job = base(source, item, fetched, item["hostedUrl"], desc)
        category = item.get("categories") or {}
        job.update(location=category.get("location", ""), employment_type=category.get("commitment", ""),
                   apply_url=item.get("applyUrl"), work_mode={"remote": "Remote", "hybrid": "Hybrid", "on-site": "On-site"}.get(item.get("workplaceType"), "Not listed"))
        salary = item.get("salaryRange") or {}
        if salary:
            job.update(salary_min=salary.get("min"), salary_max=salary.get("max"), salary_currency=salary.get("currency"),
                       salary_period=salary.get("interval"), salary_text=json.dumps(salary, ensure_ascii=False))
        if item.get("createdAt"):
            job["date_posted"] = datetime.fromtimestamp(item["createdAt"] / 1000, timezone.utc).isoformat()
        jobs.append(normalize(job))
    return jobs


def parse_ashby(source, payload, fetched):
    jobs = []
    for item in payload["jobs"]:
        if item.get("isListed") is False:
            continue
        job = base(source, item, fetched, item["jobUrl"], item.get("descriptionPlain") or item.get("descriptionHtml", ""))
        job.update(location="; ".join(filter(None, [item.get("location", "")] + [x.get("location", "") for x in item.get("secondaryLocations", [])])),
                   apply_url=item.get("applyUrl"), date_posted=item.get("publishedAt"), employment_type=item.get("employmentType", ""),
                   work_mode={"Remote": "Remote", "Hybrid": "Hybrid", "OnSite": "On-site", "On-site": "On-site"}.get(item.get("workplaceType"), "Remote" if item.get("isRemote") else "Not listed"))
        compensation = item.get("compensation") or {}
        if compensation:
            job["salary_text"] = compensation.get("scrapeableCompensationSalarySummary") or compensation.get("compensationTierSummary") or json.dumps(compensation, ensure_ascii=False)
        jobs.append(normalize(job))
    return jobs


class JsonLdParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active, self.current, self.blocks = False, [], []

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("type", "").split(";", 1)[0].strip().lower() == "application/ld+json":
            self.active, self.current = True, []

    def handle_data(self, data):
        if self.active:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.active:
            self.blocks.append("".join(self.current))
            self.active = False


def walk_json(value, errors=None):
    if isinstance(value, list):
        for child in value:
            yield from walk_json(child, errors)
    elif isinstance(value, dict):
        types = value.get("@type", [])
        if not isinstance(types, (str, list)):
            if errors is not None:
                errors.append("Malformed JSON-LD type ignored")
            types = []
        if "JobPosting" in ([types] if isinstance(types, str) else types):
            yield value
        for child in value.values():
            if isinstance(child, (list, dict)):
                yield from walk_json(child, errors)


def location_text(value):
    if isinstance(value, list):
        return "; ".join(location_text(x) for x in value)
    if isinstance(value, dict):
        address = value.get("address") or value
        if not isinstance(address, dict):
            return plain(address)
        return ", ".join(filter(None, [plain(address.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry")])) or plain(value.get("name"))
    return plain(value)


def parse_jsonld(source, fetched):
    parser = JsonLdParser()
    parser.feed(fetched["body"])
    jobs, errors = [], []
    for block in parser.blocks:
        try:
            payload = json.loads(block)
        except (ValueError, RecursionError):
            errors.append("Malformed JSON-LD block")
            continue
        for item in walk_json(payload, errors):
            try:
                url = urljoin(fetched["final_url"], item.get("url") or fetched["final_url"])
                job = base(source, item, fetched, url, item.get("description", ""))
                identifier = item.get("identifier")
                job.update(company=plain(item.get("hiringOrganization")) or source.get("company") or "Unknown employer",
                           source_id=plain(identifier), location=location_text(item.get("jobLocation")),
                           remote_eligibility=location_text(item.get("applicantLocationRequirements")) or "Not listed",
                           work_mode="Remote" if "TELECOMMUTE" in str(item.get("jobLocationType", "")) else "Not listed",
                           employment_type=plain(item.get("employmentType")), date_posted=item.get("datePosted"),
                           deadline=item.get("validThrough"), deadline_text=item.get("validThrough") or "Not listed",
                           requirements="\n".join(f"{key}: {plain(item[key])}" for key in ("qualifications", "skills", "educationRequirements", "experienceRequirements", "eligibilityToWorkRequirement") if item.get(key)) or "Not listed")
                salary = item.get("baseSalary")
                if salary is not None:
                    job["salary_text"] = json.dumps(salary, ensure_ascii=False)
                    if isinstance(salary, (int, float)) and not isinstance(salary, bool):
                        job.update(salary_min=salary, salary_max=salary, salary_currency=item.get("salaryCurrency"))
                    elif isinstance(salary, dict):
                        value = salary.get("value")
                        job["salary_currency"] = salary.get("currency")
                        if isinstance(value, dict):
                            job.update(salary_min=value.get("minValue", value.get("value")), salary_max=value.get("maxValue", value.get("value")), salary_period=value.get("unitText"))
                        elif isinstance(value, (int, float)):
                            job.update(salary_min=value, salary_max=value)
                if job.get("deadline"):
                    deadline = datetime.fromisoformat(job["deadline"].replace("Z", "+00:00"))
                    if deadline.tzinfo and deadline < datetime.now(timezone.utc) or not deadline.tzinfo and deadline.date() < datetime.now(timezone.utc).date():
                        job.update(listing_status="Expired", exclusion_reason="Published validity date has passed")
                jobs.append(normalize(job))
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
                errors.append(f"Invalid JobPosting: {error}")
    return jobs, errors


def collect_one(source, client, args):
    jobs, warnings = [], []
    provider = source.get("provider")
    if provider not in {"greenhouse", "lever", "ashby", "jsonld"}:
        raise CollectionError(f"Unsupported provider: {provider}")
    board = source.get("board", "")
    if provider != "jsonld" and not re.fullmatch(r"[A-Za-z0-9_-]+", board):
        raise CollectionError("Invalid board token")
    if provider == "greenhouse":
        url = f"https://boards-api.greenhouse.io/v1/boards/{quote(board)}/jobs?content=true"
    elif provider == "ashby":
        url = f"https://api.ashbyhq.com/posting-api/job-board/{quote(board)}?includeCompensation=true"
    elif provider == "lever":
        if source.get("region", "global") not in {"global", "eu"}:
            raise CollectionError("Lever region must be global or eu")
        host = "api.eu.lever.co" if source.get("region") == "eu" else "api.lever.co"
        url = f"https://{host}/v0/postings/{quote(board)}?mode=json&limit=100&skip=0"
    else:
        url = source["url"]
    for page in range(50 if provider == "lever" else 1):
        try:
            fetched = client.get(url)
            if provider != "jsonld":
                payload = json.loads(fetched["body"])
                items = payload if provider == "lever" else payload["jobs"]
                if not isinstance(items, list):
                    raise ValueError("Feed jobs must be an array")
        except (CollectionError, ValueError, KeyError, TypeError) as error:
            if not jobs:
                raise
            warnings.append(f"Pagination stopped with partial results: {error}")
            break
        if provider == "jsonld":
            parsed, warnings = parse_jsonld(source, fetched)
            jobs.extend(parsed)
            if not parsed:
                warnings.append("No usable JobPosting JSON-LD; use browser/manual extraction")
        else:
            parser = {"greenhouse": parse_greenhouse, "lever": parse_lever, "ashby": parse_ashby}[provider]
            for item in items:
                try:
                    if not isinstance(item, dict):
                        raise ValueError("Job record is not an object")
                    title = item.get("title") or item.get("text") or ""
                    if not isinstance(title, str):
                        raise ValueError("Job title is not text")
                    if args.title and not any(t.casefold() in title.casefold() for t in args.title):
                        continue
                    parsed = parser(source, [item] if provider == "lever" else {"jobs": [item]}, fetched)
                    if args.location:
                        parsed = [j for j in parsed if any(t.casefold() in j.get("location", "").casefold() for t in args.location)]
                    jobs.extend(parsed)
                    if len(jobs) >= args.max_records:
                        warnings.append("Per-source record cap reached")
                        break
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
                    warnings.append(f"Invalid record skipped: {str(error)[:150]}")
            if provider == "lever" and len(payload) == 100:
                if page == 49:
                    warnings.append("Lever page cap reached")
                elif len(jobs) < args.max_records:
                    url = re.sub(r"skip=\d+", f"skip={(page + 1) * 100}", url)
                    continue
                else:
                    warnings.append("Per-source record cap reached")
        break
    if args.title:
        jobs = [j for j in jobs if any(t.casefold() in j["title"].casefold() for t in args.title)]
    if args.location:
        jobs = [j for j in jobs if any(t.casefold() in j.get("location", "").casefold() for t in args.location)]
    if len(jobs) > args.max_records:
        jobs = jobs[:args.max_records]
        warnings.append("Per-source record cap reached")
    return jobs, {"source": url, "status": "partial" if warnings else "ok", "count": len(jobs),
                  "checked_at": fetched["fetched_at"], "detail": "; ".join(warnings) or "Structured source retrieved; fit still requires assessment"}


def collect_sources(manifest, args):
    if not 1 <= args.workers <= 8 or args.max_requests < 1 or not math.isfinite(args.max_seconds) or args.max_seconds <= 0 or args.max_records < 1 or not math.isfinite(args.delay) or args.delay < 0:
        raise ValueError("Workers must be 1–8 and budgets must be positive")
    if not isinstance(manifest, dict):
        raise ValueError("Source manifest must be an object")
    sources = manifest["sources"]
    if not isinstance(sources, list) or any(not isinstance(source, dict) for source in sources):
        raise ValueError("sources must be an array of objects")
    unique = {json.dumps(s, sort_keys=True): s for s in sources}
    client = Client(args.cache, workers=args.workers, delay=args.delay, max_requests=args.max_requests,
                    max_seconds=args.max_seconds, refresh=args.refresh)
    collected, coverage = [], []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(collect_one, source, client, args): source for source in unique.values()}
        for future in as_completed(futures):
            source = futures[future]
            try:
                jobs, log = future.result()
                collected.extend(jobs)
                coverage.append(log)
            except (CollectionError, ValueError, OSError, KeyError, TypeError, AttributeError, OverflowError, HTTPException, RecursionError) as error:
                label = f"{source.get('provider')}:{source.get('board')}"
                if source.get("url"):
                    try:
                        label = canonical_url(source["url"]) or "Invalid source URL (redacted)"
                    except ValueError:
                        label = "Invalid source URL (redacted)"
                coverage.append({"source": label,
                                 "status": "unavailable", "count": 0, "checked_at": now(), "detail": str(error)[:500]})
    merged = merge_jobs(collected)
    merged.sort(key=lambda j: j["id"])
    if len(merged) > args.max_records:
        coverage.append({"source": "collector", "status": "partial", "count": args.max_records,
                         "checked_at": now(), "detail": f"Global record cap: retained {args.max_records} of {len(merged)} records; narrow sources/filters"})
        merged = merged[:args.max_records]
    coverage.sort(key=lambda c: c["source"])
    return {"schema_version": 1, "jobs": merged, "coverage": coverage, "http_requests": client.requests}

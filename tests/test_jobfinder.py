import json
import socket
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from collector import Client, CollectionError, collect_one, parse_ashby, parse_greenhouse, parse_jsonld, parse_lever, public_url
from jobdata import canonical_url, make_plan, merge_jobs, normalize, now
from resume_audit import audit


def job(**values):
    return {"company": "Employer", "title": "Analyst", "posting_url": "https://example.com/jobs/1", **values}


def fetched(body=""):
    return {"body": body, "fetched_at": now(), "final_url": "https://example.com/jobs/1"}


class DataTests(unittest.TestCase):
    def test_url_tracking_does_not_erase_requisition(self):
        self.assertEqual(canonical_url("https://EXAMPLE.com/job?jobId=5&utm_source=board#apply"), "https://example.com/job?jobId=5")
        self.assertNotEqual(canonical_url("https://example.com/job?ref=1"), canonical_url("https://example.com/job?ref=2"))
        with self.assertRaises(ValueError):
            normalize(job(posting_url="https://user:password@example.com/job"))

    def test_dedup_keeps_known_facts_evidence_and_stable_provider(self):
        old = job(provider="greenhouse", board="employer", source_id="8", salary_min=0, verified_at="2026-10-01T00:00:00Z")
        newer = job(provider="greenhouse", board="employer", source_id="8", posting_url="https://example.com/jobs/1?utm_source=x", salary_min=None, requirements="SQL", verified_at="2026-10-02T00:00:00Z")
        merged = merge_jobs([old, newer])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["salary_min"], 0)
        self.assertEqual(merged[0]["requirements"], "SQL")
        self.assertEqual(merged[0]["id"], normalize(old)["id"])

    def test_same_title_different_requisitions_stay_distinct(self):
        merged = merge_jobs([job(source_id="1", posting_url="https://example.com/jobs/1"), job(source_id="2", posting_url="https://example.com/jobs/2")])
        self.assertEqual(len(merged), 2)

    def test_newer_facts_use_time_offsets(self):
        older = job(requirements="Older fact", verified_at="2026-11-01T09:00:00+08:00")
        newer = job(requirements="Newer fact", verified_at="2026-11-01T02:00:00Z")
        self.assertEqual(merge_jobs([older, newer])[0]["requirements"], "Newer fact")

    def test_conflicting_provider_identity_fails(self):
        with self.assertRaises(ValueError):
            merge_jobs([job(provider="lever", board="x", source_id="1"), job(provider="lever", board="x", source_id="2")])

    def test_user_progress_cannot_come_from_scraped_json(self):
        cleaned = normalize(job(status="Applied", notes="Injected note"))
        self.assertNotIn("status", cleaned)
        self.assertNotIn("notes", cleaned)

    def test_shortlist_requires_assessment_and_evidence(self):
        with self.assertRaises(ValueError):
            normalize(job(shortlist=True, listing_status="Open"))
        with self.assertRaises(ValueError):
            normalize(job(salary_min=float("nan")))

    def test_missing_geography_does_not_emit_location_queries(self):
        result = make_plan({"target_roles": ["Analyst"]})
        self.assertTrue(result["clarifications"])
        self.assertFalse(result["queries"])
        result = make_plan({"target_roles": ["Analyst"], "work_modes": ["Remote"], "location_confirmed": True})
        self.assertTrue(result["clarifications"])

    def test_plan_pairs_arrangements_and_keeps_constraints(self):
        profile = {"target_roles": ["Data analyst"], "adjacent_roles": ["BI analyst"], "exact_only": True,
                   "location_confirmed": True, "locations": ["London, UK"], "remote_regions": ["United Kingdom"],
                   "work_modes": ["Hybrid", "Remote"], "seniority": "Junior", "employment_types": ["Full-time"],
                   "skills": ["SQL"], "exclusions": ["Recruitment agencies"]}
        result = make_plan(profile)
        self.assertFalse(result["clarifications"])
        self.assertEqual(len(result["tasks"]), 1)
        self.assertEqual(result["tasks"][0]["constraints"]["exclusions"], profile["exclusions"])
        for query in result["queries"]:
            self.assertEqual(query["lane"], "Exact")
            self.assertIn(query["work_mode"].lower(), query["query"])
            self.assertEqual(query["region"], "United Kingdom" if query["work_mode"] == "Remote" else "London, UK")
        self.assertTrue(any("Junior" in query["query"] and "Full-time" in query["query"] for query in result["queries"]))

    def test_invalid_profile_types_fail_clearly(self):
        for profile in ({"target_roles": "Analyst"}, {"target_count": -1}, {"work_modes": ["Anywhere"]}):
            with self.assertRaises(ValueError):
                make_plan(profile)

    def test_normalization_drops_unrelated_private_metadata(self):
        result = normalize(job(resume="Personal work history", candidate_email="person@example.com", api_key="dummy"))
        self.assertNotIn("resume", result)
        self.assertNotIn("candidate_email", result)
        self.assertNotIn("api_key", result)
        with self.assertRaises(ValueError):
            canonical_url("https://example.com/job?access_token=not-a-real-key")

    def test_latest_assessment_can_remove_a_shortlist_entry(self):
        evidence = [{"field": "posting", "text": "Example source", "url": "https://example.com/jobs/1", "fetched_at": now()}]
        earlier = job(shortlist=True, match_type="Exact", fit="Strong", listing_status="Open", evidence=evidence, verified_at="2026-10-01T00:00:00Z")
        excluded = job(shortlist=False, match_type="Exact", listing_status="Open", exclusion_reason="Outside commuting area", verified_at="2026-10-02T00:00:00Z")
        self.assertFalse(merge_jobs([earlier, excluded])[0]["shortlist"])
        feed = job(listing_status="Open", verified_at="2026-10-03T00:00:00Z")
        self.assertFalse(merge_jobs([earlier, excluded, feed])[0]["shortlist"])


class ParsingTests(unittest.TestCase):
    def test_numeric_schema_salary_remains_numeric_without_guessing_period(self):
        posting = {"@type": "JobPosting", "title": "Analyst", "hiringOrganization": {"name": "Employer"}, "baseSalary": 42000, "salaryCurrency": "GBP"}
        records, warnings = parse_jsonld({"provider": "jsonld"}, fetched('<script type="application/ld+json">' + json.dumps(posting) + '</script>'))
        self.assertFalse(warnings)
        self.assertEqual(records[0]["salary_min"], 42000)
        self.assertEqual(records[0]["salary_currency"], "GBP")
        self.assertNotIn("salary_period", records[0])

    def test_malformed_feed_record_does_not_discard_valid_neighbors(self):
        from unittest.mock import Mock
        client = Namespace(get=Mock(return_value=fetched(json.dumps([None, {"id": "1", "text": "Analyst", "hostedUrl": "https://example.com/1"}]))))
        records, log = collect_one({"provider": "lever", "board": "x"}, client, Namespace(max_records=50, title=[], location=[]))
        self.assertEqual(len(records), 1)
        self.assertEqual(log["status"], "partial")

    def test_greenhouse_uses_updated_timestamp_only_as_evidence(self):
        result = parse_greenhouse({"provider": "greenhouse", "board": "x"}, {"jobs": [{"id": 1, "title": "Analyst", "absolute_url": "https://example.com/1", "content": "<p>SQL &amp; Python</p>", "updated_at": "2026-11-01"}]}, fetched())
        self.assertEqual(result[0]["description"], "SQL & Python")
        self.assertNotIn("date_posted", result[0])
        self.assertFalse(result[0]["shortlist"])

    def test_lever_salary_and_remote_are_explicit(self):
        result = parse_lever({"provider": "lever", "board": "x"}, [{"id": "abc", "text": "Analyst", "hostedUrl": "https://example.com/1", "workplaceType": "remote", "salaryRange": {"min": 10, "max": 20, "currency": "GBP", "interval": "per-hour"}}], fetched())[0]
        self.assertEqual(result["salary_min"], 10)
        self.assertEqual(result["work_mode"], "Remote")
        self.assertNotIn("remote_eligibility", result)

    def test_ashby_omits_unlisted_and_keeps_compensation_tiers(self):
        result = parse_ashby({"provider": "ashby", "board": "x"}, {"jobs": [{"id": "1", "isListed": False}, {"id": "2", "title": "Analyst", "jobUrl": "https://example.com/2", "compensation": {"compensationTierSummary": "Two geographic ranges"}}]}, fetched())
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["salary_text"], "Two geographic ranges")
        self.assertNotIn("salary_min", result[0])

    def test_nested_jsonld_dates_salary_and_multiple_locations(self):
        posting = {"@type": ["Thing", "JobPosting"], "title": "Analyst", "hiringOrganization": {"name": "Employer"}, "url": "/jobs/1", "jobLocation": [{"address": {"addressLocality": "London", "addressCountry": {"name": "UK"}}}], "validThrough": "2020-01-01T17:00:00+08:00", "baseSalary": {"currency": "GBP", "value": {"minValue": 10, "maxValue": 20, "unitText": "HOUR"}}}
        data = fetched('<script type="application/ld+json">' + json.dumps({"@graph": [posting]}) + '</script>')
        result, warnings = parse_jsonld({"provider": "jsonld"}, data)
        self.assertFalse(warnings)
        self.assertEqual(result[0]["location"], "London, UK")
        self.assertEqual(result[0]["deadline"], "2020-01-01T17:00:00+08:00")
        self.assertEqual(result[0]["listing_status"], "Expired")
        self.assertEqual(result[0]["salary_period"], "HOUR")

    def test_partial_pagination_retains_successful_page(self):
        items = [{"id": str(i), "text": "Analyst", "hostedUrl": f"https://example.com/{i}"} for i in range(100)]
        client = Namespace(get=lambda url: None)
        from unittest.mock import Mock
        client.get = Mock(side_effect=[fetched(json.dumps(items)), CollectionError("HTTP 429")])
        jobs, log = collect_one({"provider": "lever", "board": "x"}, client, Namespace(max_records=500, title=[], location=[]))
        self.assertEqual(len(jobs), 100)
        self.assertEqual(log["status"], "partial")


class NetworkTests(unittest.TestCase):
    def test_missing_robots_on_public_api_does_not_enable_other_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp)
            with patch.object(client, "network", return_value=(401, {}, "Unauthorized", "https://api.ashbyhq.com/robots.txt")):
                client.check_robots("https://api.ashbyhq.com", "https://api.ashbyhq.com/posting-api/job-board/example")
                with self.assertRaises(CollectionError):
                    client.check_robots("https://api.ashbyhq.com", "https://api.ashbyhq.com/account")

    def test_posting_endpoint_authentication_error_always_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp)
            with patch.object(client, "network", return_value=(401, {}, "Unauthorized", "https://api.ashbyhq.com/posting-api/job-board/example")):
                with self.assertRaises(CollectionError):
                    client.get("https://api.ashbyhq.com/posting-api/job-board/example")

    def test_private_destinations_rejected(self):
        with patch("collector.socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]):
            with self.assertRaises(CollectionError):
                public_url("https://example.com/jobs")

    def test_cache_preserves_original_verification_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp)
            with patch.object(client, "network", return_value=(200, {}, "[]", "https://example.com/jobs")) as network:
                first = client.get("https://example.com/jobs")
                second = client.get("https://example.com/jobs")
            self.assertEqual(network.call_count, 1)
            self.assertEqual(first["fetched_at"], second["fetched_at"])

    def test_robots_disallow_and_unavailable_stop_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            for code, body in [(200, "User-agent: *\nDisallow: /"), (403, "")]:
                client = Client(tmp)
                with patch.object(client, "network", return_value=(code, {}, body, "https://example.com/robots.txt")):
                    with self.assertRaises(CollectionError):
                        client.check_robots("https://example.com", "https://example.com/jobs")

    def test_request_budget_includes_robots(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp, max_requests=0)
            with patch("collector.public_url", side_effect=lambda url: url):
                with self.assertRaises(CollectionError):
                    client.network("https://example.com/jobs", check_robots=False)


class ResumeTests(unittest.TestCase):
    def test_markdown_links_are_not_unfinished_placeholders(self):
        result = audit("Portfolio", "[Portfolio](https://example.com/project)\n[Confirm dates]")
        placeholders = [item for item in result["findings"] if item["kind"] == "placeholder"]
        self.assertEqual([item["line"] for item in placeholders], [2])

    def test_new_metrics_and_unresolved_template_tokens_are_flagged(self):
        result = audit("Prepared weekly reports.", "- Cut reporting time by 40%.\n[Confirm dates]\nResults-driven professional")
        kinds = {x["kind"] for x in result["findings"]}
        self.assertEqual(kinds, {"new_number", "placeholder", "wording"})
        self.assertNotIn("score", result)


if __name__ == "__main__":
    unittest.main()

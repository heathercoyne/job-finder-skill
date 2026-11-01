import io
import itertools
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from argparse import Namespace
from http.client import BadStatusLine
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_release import private_filename, scan_blob, scan_index, scan_text
from collector import Client, CollectionError, collect_one, parse_jsonld
from jobdata import merge_jobs, now


def job(**values):
    return {"company": "Example employer", "title": "Analyst", "posting_url": "https://example.com/jobs/1", **values}


def fetched(body):
    return {"body": body, "fetched_at": now(), "final_url": "https://example.com/jobs/1"}


class MergeEdgeTests(unittest.TestCase):
    def records(self):
        evidence = [{"field": "posting", "url": "https://example.com/jobs/1", "text": "Synthetic evidence", "fetched_at": now()}]
        return [job(match_type="Exact", fit="Strong", shortlist=True, listing_status="Open", evidence=evidence, verified_at="2026-10-01T00:00:00Z", salary_min=100, salary_currency="USD", requirements="Old requirement"),
                job(match_type="Exact", fit="Possible", shortlist=False, listing_status="Open", exclusion_reason="Outside location", verified_at="2026-10-02T00:00:00Z", salary_min=200, salary_currency="GBP", requirements="New requirement"),
                job(listing_status="Open", verified_at="2026-10-03T00:00:00Z", salary_min=None, requirements="Not listed")]

    def test_permutations_and_serialized_merges_preserve_observation_dates(self):
        for order in itertools.permutations(self.records()):
            for staged in (False, True):
                inputs = list(order)
                if staged:
                    inputs = json.loads(json.dumps(merge_jobs(inputs[:2]))) + inputs[2:]
                result = merge_jobs(inputs)[0]
                self.assertFalse(result["shortlist"])
                self.assertEqual(result["salary_min"], 200)
                self.assertEqual(result["salary_currency"], "GBP")
                self.assertEqual(result["requirements"], "New requirement")

    def test_availability_mask_does_not_erase_assessment(self):
        included = self.records()[0]
        closed = job(listing_status="Closed", verified_at="2026-10-02T00:00:00Z")
        reopened = job(listing_status="Open", verified_at="2026-10-03T00:00:00Z")
        for order in itertools.permutations([included, closed, reopened]):
            prior = json.loads(json.dumps(merge_jobs(order[:2])))
            result = merge_jobs(prior + list(order[2:]))[0]
            self.assertTrue(result["shortlist"])
            self.assertEqual(result["listing_status"], "Open")

    def test_salary_ranges_do_not_mix_currencies_or_old_bounds(self):
        old, new = self.records()[:2]
        old["salary_max"] = 150
        result = merge_jobs([old, new])[0]
        self.assertEqual(result["salary_min"], 200)
        self.assertIsNone(result.get("salary_max"))

    def test_unverified_lead_cannot_replace_verified_facts(self):
        verified = self.records()[0]
        lead = job(salary_min=900, requirements="Unverified claim", match_type="Exact", shortlist=False, exclusion_reason="User excluded this role")
        for order in itertools.permutations([verified, lead]):
            result = json.loads(json.dumps(merge_jobs(order)))[0]
            self.assertEqual(result["salary_min"], 100)
            self.assertEqual(result["requirements"], "Old requirement")
            self.assertFalse(result["shortlist"])
            self.assertEqual(result["exclusion_reason"], "User excluded this role")

    def test_generic_apply_page_does_not_collapse_requisitions(self):
        records = [job(source_id=str(i), posting_url=f"https://example.com/jobs/{i}", apply_url="https://example.com/apply") for i in (1, 2)]
        self.assertEqual(len(merge_jobs(records)), 2)


class CollectionEdgeTests(unittest.TestCase):
    def test_malformed_field_shapes_keep_valid_neighbors(self):
        good = {"id": "1", "text": "Analyst", "hostedUrl": "https://example.com/jobs/1"}
        for changed in ({"categories": "bad"}, {"text": 42}, {"createdAt": 10**100}):
            client = Namespace(get=Mock(return_value=fetched(json.dumps([{**good, **changed}, good]))))
            jobs, log = collect_one({"provider": "lever", "board": "example"}, client, Namespace(max_records=10, title=["Analyst"], location=[]))
            self.assertEqual(len(jobs), 1)
            self.assertEqual(log["status"], "partial")

    def test_jsonld_filter_is_applied_before_cap(self):
        postings = [{"@type": "JobPosting", "title": title, "url": f"https://example.com/jobs/{i}", "hiringOrganization": {"name": "Example"}} for i, title in enumerate(["Engineer", "Analyst"])]
        client = Namespace(get=Mock(return_value=fetched('<script type="application/ld+json">' + json.dumps(postings) + '</script>')))
        jobs, log = collect_one({"provider": "jsonld", "url": "https://example.com/jobs"}, client, Namespace(max_records=1, title=["Analyst"], location=[]))
        self.assertEqual([row["title"] for row in jobs], ["Analyst"])
        self.assertEqual(log["status"], "ok")

    def test_malformed_graph_node_is_not_a_page_failure(self):
        payload = {"@graph": [{"@type": None}, {"@type": "JobPosting", "title": "Analyst", "hiringOrganization": {"name": "Example"}}]}
        records, warnings = parse_jsonld({"provider": "jsonld"}, fetched('<script type="application/ld+json">' + json.dumps(payload) + '</script>'))
        self.assertEqual(len(records), 1)
        self.assertTrue(warnings)

    def test_bad_http_status_is_a_collection_error(self):
        with tempfile.TemporaryDirectory() as directory:
            client = Client(directory)
            client.robots["https://example.com"] = True
            with patch("collector.public_url", side_effect=lambda value: value), patch("collector.build_opener", return_value=Namespace(open=Mock(side_effect=BadStatusLine("synthetic")))):
                with self.assertRaises(CollectionError):
                    client.network("https://example.com/jobs")


class PrivacyEdgeTests(unittest.TestCase):
    def test_assignment_syntax_and_auth_urls(self):
        canary = "fixture" * 4
        forms = [f'{{"api_key": "{canary}"}}', f'API_KEY={canary}', f'client_secret: {canary}', f'https://fixture:{canary}@service.invalid']
        for text in forms:
            findings = scan_text(text.encode(), "fixture.md")
            self.assertTrue(findings)
            self.assertNotIn(canary, str(findings))

    def test_xml_encodings_entities_and_renamed_workbooks(self):
        canary = "ghp_" + "a" * 36
        variants = [('<root>' + canary + '</root>').encode("utf-16"), ('<root>' + ''.join(f'&#{ord(c)};' for c in canary) + '</root>').encode()]
        for xml in variants:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("xl/sharedStrings.xml", xml)
            findings = scan_blob(buffer.getvalue(), "renamed.bin")
            self.assertTrue(any(row["rule"] == "GitHub token" for row in findings))

    def test_index_scan_reads_index_bytes(self):
        staged = ("ghp_" + "b" * 36).encode()
        listing = ("100644 " + "a" * 40 + " 0\tREADME.md\0").encode()
        with patch("check_release.git", side_effect=[listing, staged]):
            findings, count = scan_index()
        self.assertEqual(count, 1)
        self.assertTrue(any(row["path"] == "index:README.md" for row in findings))

    def test_private_types_match_ignore_scope(self):
        for name in (".azure/credentials", "applications/candidate.md", "searches/notes.md", "personal.ods", "backup.7z"):
            self.assertTrue(private_filename(name), name)


class InputProtectionTests(unittest.TestCase):
    def test_json_cli_cannot_overwrite_source(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "profile.json"
            original = json.dumps({"target_roles": ["Analyst"]})
            source.write_text(original, encoding="utf-8")
            result = subprocess.run([sys.executable, str(ROOT / "scripts/jobfinder.py"), "plan", "--profile", str(source), "--out", str(source)], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(source.read_text(encoding="utf-8"), original)

    def test_resume_audit_cannot_overwrite_draft(self):
        with tempfile.TemporaryDirectory() as directory:
            source, draft = Path(directory) / "original.txt", Path(directory) / "draft.txt"
            source.write_text("Prepared reports", encoding="utf-8")
            draft.write_text("Prepared weekly reports", encoding="utf-8")
            result = subprocess.run([sys.executable, str(ROOT / "scripts/resume_audit.py"), "--source", str(source), "--draft", str(draft), "--out", str(draft)], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(draft.read_text(encoding="utf-8"), "Prepared weekly reports")


if __name__ == "__main__":
    unittest.main()

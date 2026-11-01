# Local data contract

All files use UTF-8 JSON. Run files may contain personal information and belong outside the repository. Examples use fictional data.

## Profile

```json
{
  "target_roles": ["Data analyst"],
  "adjacent_roles": ["Business intelligence analyst"],
  "locations": ["London, UK"],
  "work_modes": ["Hybrid", "Remote"],
  "remote_regions": ["United Kingdom"],
  "location_confirmed": true,
  "seniority": "Early career",
  "employment_types": ["Full-time"],
  "skills": ["SQL", "Python"],
  "exclusions": [],
  "exact_only": false,
  "target_count": 50
}
```

Create the profile from the user's brief and resume; the plan command is not a resume parser. A resume-only search first needs plausible role families selected from the person's experience. Missing geography is returned as `clarifications`, not silently filled. `location_confirmed` must reflect user evidence or an explicit delegated assumption. The plan keeps seniority, employment types, skills and exclusions in its task constraints; each result still needs a suitability review.

## Job envelope

```json
{
  "schema_version": 1,
  "jobs": [{
    "company": "Example employer",
    "title": "Data analyst",
    "posting_url": "https://example.com/jobs/123",
    "apply_url": "https://example.com/jobs/123/apply",
    "provider": "manual",
    "board": "",
    "source_id": "123",
    "location": "London, UK",
    "work_mode": "Hybrid",
    "remote_eligibility": "United Kingdom; two office days each week",
    "employment_type": "Full-time",
    "salary_text": "GBP 40,000–50,000 per year",
    "salary_min": 40000,
    "salary_max": 50000,
    "salary_currency": "GBP",
    "salary_period": "YEAR",
    "date_posted": "2026-11-01",
    "deadline": "2026-11-30",
    "deadline_text": "30 November 2026; time zone not listed",
    "requirements": "Required: SQL; preferred: Python",
    "application_materials": "Resume required; portfolio optional",
    "description": "Full source text, when useful",
    "match_type": "Exact",
    "fit": "Strong",
    "fit_reasons": "SQL requirement supported by two resume projects",
    "gaps": "Work authorization not confirmed",
    "listing_status": "Open",
    "shortlist": true,
    "exclusion_reason": "",
    "verified_at": "2026-11-01T09:00:00+08:00",
    "first_found": "2026-11-01T09:00:00+08:00",
    "evidence": [{
      "field": "requirements",
      "url": "https://example.com/jobs/123",
      "text": "SQL required; Python preferred",
      "fetched_at": "2026-11-01T09:00:00+08:00"
    }]
  }],
  "coverage": [{
    "source": "https://example.com/jobs/123",
    "status": "ok",
    "count": 1,
    "checked_at": "2026-11-01T09:00:00+08:00",
    "detail": "Employer posting checked"
  }]
}
```

Required per job: nonblank `company`, `title`, HTTPS `posting_url`. The collector may use the board token as a provisional company name; resolve it before shortlisting. Only set `verified_at` when source evidence was actually retrieved. Search snippets alone do not qualify.

`id` is generated from the stable ATS provider/board/source ID where available, otherwise the canonical posting URL. `identity_keys` include provider identity and canonical posting/application URLs so cross-source duplicates and workbook refreshes can match. Tracking parameters/fragments are removed; meaningful query parameters such as job IDs remain. Different requisition IDs remain distinct even with the same company/title/location. Uncertain title-only duplicates require model review.

Enums:

- `match_type`: `Exact`, `Adjacent`, `Resume-based`, `Unassessed`
- `fit`: `Strong`, `Possible`, `Needs review`
- `work_mode`: `Remote`, `Hybrid`, `On-site`, `Not listed`
- `listing_status`: `Open`, `Closed`, `Expired`, `Unavailable`, `Not rechecked`, `Example`
- Application `status`: `Not started`, `Saved`, `Preparing`, `Applied`, `Screening`, `Interview`, `Assessment`, `Offer`, `Accepted`, `Rejected`, `Withdrawn`, `On hold`
- `priority`: `High`, `Medium`, `Low`

The collector sets unassessed records to `shortlist: false`. The agent sets `shortlist: true` after checking fit, constraints and evidence. Closed/expired records cannot enter a new active shortlist. A new unverified lead belongs in Details, not Jobs. Previously tracked rows remain in Jobs regardless of subsequent availability.

Application fields are user-owned: `status`, `priority`, `applied_on`, `interview_on`, `follow_up_on`, `outcome`, `notes`. The workbook also retains unknown user-added columns on refresh. Do not populate those fields from scraped content or agent guesses. JSON strings beginning with formula triggers are exported as literal text.

Job normalization keeps only the documented job fields and drops unrelated input metadata. Do not put resumes, candidate contact details or credentials in job records. Use public URLs without passwords or token/key query parameters. On duplicates, the latest assessed record controls shortlist inclusion, including explicit exclusions; an unassessed feed refresh does not override that decision.

`merge` adds `observed_at`, a map of field names to source timestamps (`null` for unverified facts), and an `assessment` snapshot containing `shortlist`, `match_type` and `fit`. Keep these generated fields when saving and merging results: they prevent a later feed read from making older facts or decisions appear new. A general application page is not a job identity. Salary wording, bounds, currency and period come from one observation so different ranges cannot be mixed.

For a new assessment, use a fresh record or replace the `assessment` snapshot and set `observed_at._assessment` to the review time. Give changed rationale fields their own observation times. At equal review times, explicit exclusion takes precedence. Closed/expired availability masks inclusion without erasing the underlying assessment. Legacy merged records without field timestamps cannot recover their original observation dates; recheck their sources before combining older snapshots.

Use `null` for missing numeric/date fields. Dates use ISO 8601. Keep unknowns distinct from zero. `deadline_text` retains the original date/time/offset when provided. `evidence` is an array of `{field, url, text, fetched_at}`; keep excerpts concise and supported. `merge` retains evidence and provenance across duplicate records, preferring newer verified facts without letting default unknowns erase known facts. Excel limits each cell to 32,767 characters; long narrative cells are marked when shortened, while full text stays in the research JSON. Oversized identity/evidence metadata stops the export so it cannot silently break refresh history.

# Research and collection

## Choose an approach

The model handles discovery, language variations, resume interpretation, role adjacency and evidence-based fit. Scripts handle repeated HTTP reads, structured parsing, timestamping, caching and deduplication. Agents alone can complete a small search; scripted feeds make broad searches faster and more repeatable. Feeds cover known employers, not the whole job market.

1. Build a role matrix: the exact role and synonyms; 2–4 adjacent families justified by overlapping responsibilities; resume-derived roles only when supported. Respect `exact_only` and exclusions.
2. Cross roles with confirmed geography, work arrangement, seniority and languages. For remote roles, search the applicant's eligible region explicitly.
3. Search general web, employer career sites, major job boards, relevant professional/specialist boards, and public-sector/university portals where appropriate. Use local-language queries when useful. Major-board snippets are discovery leads until a posting is checked.
4. Record promising employer boards and direct vacancy URLs in `sources.json`. Batch feeds in one collector process to share rate limits/cache. Agents should avoid independently crawling the same hosts.
5. Assess extracted records, enrich prose-only fields, and verify final candidates. Search missing lanes again; do not let a large employer feed dominate the result.

Search batches typically contain 6–12 meaningfully different queries. Track query, source, exact/adjacent lane, geography, pages examined, useful candidates and any restriction. Stop after two varied batches add no suitable jobs, or at the requested target/budget. A small result set may accurately represent a narrow market. Explain constraints before proposing a broader geography or seniority.

## Optional delegation

Use the actual host's subagent tools when available and authorized. Normally 2–3 workers are enough. Split by non-overlapping role/source/geographic lanes and retain roughly 60% of discovery effort for the explicit target, unless resume-only or user-directed. Avoid recursive agent spawning for ordinary searches.

Task brief:

```text
Find current jobs in this assigned lane: [titles/sources/geography].
Confirmed hard constraints: [...]. Unknowns: [...].
Professional evidence: [skills, experience, education only as needed].
Search budget: [queries/pages/time]. Do not crawl duplicate employer boards.
Use references/data-contract.md. Return a JSON envelope with jobs and coverage.
Each job needs original source URL, fetched_at, concrete fit reasons/gaps,
and explicit unknowns. Return leads as Needs review when not verified.
Do not submit applications or transmit the resume. Do not create a workbook.
```

The coordinator checks links and merges the worker outputs, resolves contradictory evidence using the employer source, and creates one workbook. Agent claims alone are not source evidence. Feed collection and workbook writing stay centralized.

## Supported collector inputs

`sources.json` is an object with a `sources` array. Board names must be discovered from a real employer career URL, not guessed from the company name.

```json
{
  "sources": [
    {"provider": "greenhouse", "board": "verified-token", "company": "Employer name"},
    {"provider": "lever", "board": "verified-site", "region": "global", "company": "Employer name"},
    {"provider": "ashby", "board": "verified-board", "company": "Employer name"},
    {"provider": "jsonld", "url": "https://employer.example/careers/vacancy"}
  ]
}
```

Lever supports `region: "eu"` for EU-hosted boards. Greenhouse requests `content=true`; Lever pages with `skip`/`limit`; Ashby requests compensation when published and omits unlisted jobs. JSON-LD parsing supports arrays and `@graph`. It does not recursively crawl every link or execute website JavaScript. For plain HTML/dynamic forms use available search/browser tools and produce the same JSON contract manually.

Optional `--title` and `--location` filters are literal, case-insensitive substrings used for preselection. They are not semantic matching or eligibility checks. Avoid a location filter on globally remote feeds when region constraints occur only in descriptions. Defaults and options are in `python scripts/jobfinder.py collect --help`.

## Verification rules

- Prefer a live employer vacancy or published ATS record. Capture source URL and `fetched_at` for each material fact in `evidence`.
- A live listing supports `Open`, not the claim that the user is eligible. A blocked request is `Unavailable`, not `Closed`. A missing result from search is `Not rechecked`.
- Missing published deadlines remain `Not listed`. `validThrough` is recorded as source metadata with its original wording. Preserve date-time offsets; do not silently convert a midnight timestamp into a later local deadline. `updated_at` is not `datePosted`.
- Keep employer compensation wording and geographic tiers. Fill min/max only when one clear base-pay range applies. Never combine different currencies, annualize hourly pay, or substitute a board estimate for employer-listed pay.
- Distinguish required qualifications, preferred qualifications, and application materials. Do not infer that a cover letter is required because a form offers an optional field.
- Remote does not imply worldwide or visa sponsorship. Keep explicit country/time-zone/travel restrictions and uncertainties visible.
- Exclude confirmed hard mismatches from the active shortlist, even if the title is close. Label stretch roles and missing evidence clearly. Do not infer protected characteristics.
- Log contradictory facts; prefer the latest original posting. Retain alternative evidence rather than overwriting conflicting values without explanation.

## Network behavior

The collector uses the Python standard library, bounded threads, a shared per-origin delay, finite request/time/record budgets and a six-hour disk cache. The original fetch timestamp survives a cache hit. `--refresh` bypasses the content cache. DNS checks reject non-public targets and redirects are checked again. Only HTTPS public URLs on standard ports are accepted; no ambient proxies, cookies or credentials are used.

Robots 404/410 means no robots file. If robots.txt returns 401, only the exact documented public posting endpoints for the four supported ATS API hosts may continue. RFC 9309 treats 4xx robots responses as unavailable; this exception avoids confusing an API host's authenticated root route with a crawl rule. Ordinary pages still stop on robots 401. Explicit disallow rules, robots 403, network failures and server errors stop collection. The posting endpoint's own 401/403 always stops the request. No credentials or authentication bypass are attempted.

Respect published site restrictions beyond robots too. A 429/503 may retry once after a short bounded `Retry-After`; longer waits are logged for later. Do not add proxy rotation or CAPTCHA bypass. Collection failures remain in the coverage log and other sources continue.

## Primary implementation references

Checked 2026-11-01. Recheck these when a provider changes its response:

- [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html)
- [Lever public Postings API](https://github.com/lever/postings-api)
- [Ashby public job postings](https://developers.ashbyhq.com/docs/public-job-posting-api)
- [Schema.org JobPosting](https://schema.org/JobPosting)
- [Robots response handling, RFC 9309 §2.3.1](https://www.rfc-editor.org/rfc/rfc9309.html#section-2.3.1)

Use public posting APIs only; the skill does not call application submission endpoints.

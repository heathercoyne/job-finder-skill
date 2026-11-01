# Job Finder Skill

Give it a job title, a resume, or both. It looks for suitable jobs, checks the original listings, and puts the useful information in an Excel file you can filter and keep using. Once you pick a job, it can help clean up and tailor your resume too.

I wanted the job search and the application tracker in one place. The point is to find things worth applying to and keep track of what happens next.

## Install

This is a local skill for Codex. The repo is private for now, so you need GitHub access to download it.

### Download the folder

1. Click **Code → Download ZIP** on this repo.
2. Extract the ZIP. Keep the whole folder, including `scripts`, `references`, and `assets`.
3. Open Codex with access to that extracted folder and say:

   > Install this folder as my personal Codex skill named job-finder-skill. Keep the scripts, references, and templates with SKILL.md.

Codex can copy it to its local skills folder. If it asks which folder you mean, give it the full path. Uploading only `SKILL.md` leaves out the code and templates.

### Or use Git

Current Codex documentation lists `~/.agents/skills` as the personal local skill directory. These commands use that location. If your installation has a different configured skill directory, use that instead. Don't clone over an existing installation.

**Windows PowerShell**

```powershell
New-Item -ItemType Directory -Force "$HOME/.agents/skills" | Out-Null
git clone https://github.com/heathercoyne/job-finder-skill.git "$HOME/.agents/skills/job-finder-skill"
```

**macOS / Linux**

```bash
mkdir -p "$HOME/.agents/skills"
git clone https://github.com/heathercoyne/job-finder-skill.git "$HOME/.agents/skills/job-finder-skill"
```

Git will need access to the private repo through your normal GitHub sign-in. Don't put tokens in the clone URL. Codex should pick up the skill; restart it if the skill doesn't appear. You can also ask `$skill-installer` to install it from this repository. [Official local skill setup](https://learn.chatgpt.com/docs/build-skills).

To update a Git installation, run `git pull --ff-only` inside the installed folder. Keep your resumes, searches and trackers somewhere else so updates don't touch them.

## Use it

```text
Use $job-finder-skill to find junior data analyst jobs in London.
Hybrid or remote from the UK is fine. Make me an Excel tracker.
```

```text
Use $job-finder-skill with this resume. Find jobs that fit my experience,
including a few adjacent roles. Ask me about location before searching.
```

```text
Use $job-finder-skill to tailor my resume to this job description.
Keep it straightforward and don't add experience or numbers I haven't given you.
```

```text
Refresh my job search using this existing tracker. Keep the statuses,
application dates and notes I've already entered.
```

## What's included

- Job searches based on the role you want, your resume, or both. It can also look for related roles that make sense for your experience.
- A short clarification step for missing location, remote/hybrid preferences and other details that actually affect the search.
- Optional subagents for larger searches, with one coordinator merging the results.
- A Python collector for public Greenhouse, Lever and Ashby boards, plus pages that publish JobPosting JSON-LD. It uses caching, request limits and a delay between requests to the same site.
- Duplicate handling, original source links, verification times and a log of sources that worked or were blocked.
- An Excel tracker with filters, status and priority dropdowns, pay, requirements, materials, deadlines, location, links, application dates and notes. Refreshing it keeps your progress. Full research detail sits on a separate sheet.
- Resume editing for a selected job or role family, three starting layouts, a small text audit, and a reference library linking to MIT, Harvard and Yale examples. It opens relevant examples again when needed instead of pretending one format fits every job.
- A fictional demo workbook and sample JSON files so you can see the output without doing a live search.

## Resume edits

The resume part should make your actual experience clearer and more relevant. It can reorganize sections, cut filler, rewrite vague bullets and bring useful evidence forward. It keeps your titles, dates, qualifications and level of contribution honest. If a better bullet needs a fact it doesn't have, it asks.

The templates are starting points. It can keep your existing format or choose a simple layout for early-career, technical or experienced applicants. With document tools available, it can produce DOCX/PDF; otherwise it returns editable text. The writing should be specific and natural. No made-up metrics, generic “results-driven professional” paragraphs or keyword stuffing.

## Running the scripts yourself

Run the skill inside Codex with web access. The Python scripts are helpers; they don't search the web or rewrite a resume by themselves.

The helpers need Python 3.10+ with no extra Python packages. Excel export uses Node.js and the `@oai/artifact-tool` library bundled with supported Codex desktop environments. Ask Codex to load its workspace dependencies if `python` or `node` is missing, or if Windows opens the Microsoft Store instead. Codex can then use the full executable paths it receives. No npm install or OpenAI API key is needed. See [tracker setup](references/tracker.md) for other environments.

From this folder:

```text
python scripts/jobfinder.py plan --profile examples/profile.json --out output/plan.json
python scripts/jobfinder.py merge --inputs examples/demo-jobs.json --out output/jobs.json
python scripts/jobfinder.py validate --input output/jobs.json
node scripts/build_tracker.mjs --input output/jobs.json --output output/jobs.xlsx
python -m unittest discover -s tests -v
node tests/test_tracker.mjs
node tests/test_tracker_cases.mjs
```

For live collection, create a source manifest from real employer boards discovered during research. See [research](references/research.md) and [the JSON contract](references/data-contract.md). The included demo jobs and manifest are fictional.

The Python tests run offline. The tracker integration test uses the bundled spreadsheet runtime and writes temporary workbooks to your system temp folder. In a restricted sandbox, point `TEMP`/`TMP` and `JOB_FINDER_TEST_TMP` at a writable scratch directory first.

The separate tracker case suite checks empty searches, invalid input, repeated refreshes, file aliases and a 500-job export. It writes test files under `.cache/` and a result report under `output/`; neither is part of the release. The alias case creates a temporary hardlink, which some restricted sandboxes block.

## Personal files and credentials

This repo contains code, templates, public reference links and fictional examples. Keep your resumes, profiles, search results and application trackers outside the installed folder. If you work inside a checkout, use `private/` or `runs/`; both are ignored.

The ignore file also covers environment files, credential/key files, spreadsheets, documents and common search-data exports. Only the reviewed examples are included. Before publishing changes, run:

```text
python scripts/check_release.py --history
```

This checks working files, staged contents and Git history for common secret formats, private file types and personal machine paths. It reports file locations without printing matching secrets. It parses workbook XML, including encoded text, and checks archived workbooks even if their filenames changed. The collector uses public sources and rejects URLs with embedded credentials.

## A few practical limits

No tool can find every vacancy on the internet. Some sites block automated reads, some listings are outdated, and many leave pay or deadlines out. The skill records those gaps. Agents handle discovery and judgment; the scripts handle repetitive collection and spreadsheet work. A feed dump still needs a relevance review.

It doesn't submit applications, contact employers or send your resume to review services. Personal run files belong outside this repository. The workbook rebuild preserves Jobs data and custom literal columns; custom sheets/formulas/macros need an in-place spreadsheet edit instead.

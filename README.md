# Job Finder Skill

Tell Codex what kind of work you're looking for and where you can work. This skill helps it find relevant openings, check the employer's listing, and build an Excel tracker you can keep using as you apply. When you find a role you like, it can help tailor your resume too.

You can start with a job title, a resume, or both. It asks about missing details that affect the search, such as location and remote work, then looks for direct matches and related roles that fit your experience.

Want to see the tracker first? Open the [demo workbook](examples/demo-tracker.xlsx). Every employer and vacancy in it is fictional. It has two shortlisted jobs and a third example in the Details sheet to show how excluded roles are kept for reference.

## Set it up

Download this repository with **Code → Download ZIP**, then extract the whole folder. Keep `scripts`, `references`, `assets`, and `SKILL.md` together. Open Codex with access to the folder and ask:

> Install this folder as my personal Codex skill named job-finder-skill. Keep the scripts, references, and templates with SKILL.md.

If you'd rather use Git, clone it into your personal skills directory. These examples use `~/.agents/skills`; use your configured directory if it differs.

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

Use a new folder for the clone. If Codex doesn't pick up the skill, restart it. You can also ask `$skill-installer` to install it from this repository. See the [local skill setup guide](https://learn.chatgpt.com/docs/build-skills) for more about installation.

To update a Git installation, run `git pull --ff-only` inside that folder. Keep personal searches and resumes elsewhere so updates don't touch them.

## Try it

For a job search:

```text
Use $job-finder-skill to find junior data analyst jobs in London.
Hybrid or remote from the UK is fine. Make me an Excel tracker.
```

If you're starting from your experience:

```text
Use $job-finder-skill with this resume. Find jobs that fit my experience,
including a few adjacent roles. Ask me about location before searching.
```

To update a tracker you've been using:

```text
Refresh my job search using this existing tracker. Keep the statuses,
application dates and notes I've already entered.
```

For resume work on its own:

```text
Use $job-finder-skill to tailor my resume to this job description.
Keep it straightforward and don't add experience or numbers I haven't given you.
```

## What you get

The workbook has three sheets:

- **Jobs** is the application tracker. Filter by role, location, fit or status, follow the posting and application links, and record your progress in the editable cells. Pay, deadlines, requirements and requested materials sit alongside each job.
- **Details** keeps the full research, source evidence and reasons for including or excluding a role.
- **Search log** records what was checked, which sources failed, and where information is missing.

Refreshing with the previous workbook keeps your statuses, priorities, dates, outcomes, notes, extra Jobs rows and custom text columns. Older jobs stay in the tracker as `Not rechecked` when they don't appear in the new results. Refresh writes a new file by default. Extra sheets, custom formulas, charts or macros need an in-place spreadsheet edit; the rebuild command cannot preserve all those features.

For resume work, the skill uses your actual experience to make the writing clearer and more relevant. It can reorganize sections, shorten bullets and bring useful evidence forward. If a stronger bullet needs a fact you haven't supplied, it asks. The repository includes three starting layouts and a reference library linking to MIT, Harvard and Yale examples. DOCX and PDF delivery depend on the document tools available in your environment; editable text is the fallback.

## Run the helpers yourself

Live job discovery happens through Codex's research tools. The Python helpers plan searches, collect supplied sources, merge results and validate the data. The collector supports public Greenhouse, Lever and Ashby boards, plus pages with JobPosting JSON-LD. It uses request limits, caching and a delay between requests to the same site.

The Python scripts need Python 3.10+ and its standard library. Excel export also needs Node.js and the `@oai/artifact-tool` and `jszip` libraries bundled with supported Codex desktop environments. Ask Codex to load its workspace dependencies if the executables are missing or Windows opens the Microsoft Store. Use the returned paths; you don't need to install packages or supply an OpenAI API key. See [tracker setup](references/tracker.md) for details.

These commands use only the fictional examples and write to `runs/demo/`:

```text
python scripts/jobfinder.py plan --profile examples/profile.json --out runs/demo/plan.json
python scripts/jobfinder.py merge --inputs examples/demo-jobs.json --out runs/demo/jobs.json
python scripts/jobfinder.py validate --input runs/demo/jobs.json
node scripts/build_tracker.mjs --input runs/demo/jobs.json --output runs/demo/jobs.xlsx
```

Choose a fresh output path if a workbook already exists. For a live collection, supply a manifest of real employer boards found during research. The included source manifest is fictional too. See [research](references/research.md) and [the JSON contract](references/data-contract.md).

## Check your changes

Run the offline tests from the repository folder:

```text
python -m unittest discover -s tests -v
node tests/test_xlsx_compat.mjs
node tests/test_tracker.mjs
node tests/test_tracker_cases.mjs
```

The Python tests cover planning, collection with mocked responses, merging, validation, resume text checks and file protections. The tracker tests cover saved cell values, editable progress, repeated refreshes, custom columns, empty searches, invalid input and a 500-job export. They inspect the saved ZIP/XML independently of the spreadsheet importer to catch invalid formula caches that a round trip can miss. These checks do not replace opening a workbook in Microsoft Excel.

Both tracker suites write to temporary folders and print their locations. Set `JOB_FINDER_TEST_TMP` to an existing writable folder if you want to choose where those files go. The case report stays there too. In a restricted sandbox, set `TEMP` and `TMP` to that folder as well. Set `JOB_FINDER_TEST_PYTHON` to the Python executable if `python` isn't on your path. The file-alias test creates a hardlink, which some sandboxes block.

## Keep personal files separate

Keep resumes, profiles, searches and application trackers outside the installed skill. If you're working in a checkout, `private/` and `runs/` are ignored. The ignore rules also cover common documents, data exports and credential files; the fictional examples are explicitly included.

Before publishing your own changes, the local release checker can review working files, staged contents and Git history for common secret formats, private file types and personal machine paths:

```text
python scripts/check_release.py --history
```

It reports locations without printing matching secrets and checks text inside workbook XML. Review its scope before running it in a checkout that contains personal material.

## Limits

Search coverage depends on the sources available. Some sites block access, listings go stale, and employers often omit pay, deadlines or eligibility details. The skill records those gaps and checks shortlisted roles against the original source. It cannot guarantee every vacancy or an interview.

Applications remain yours to submit. The skill doesn't create accounts, contact employers, send resumes or apply on your behalf.

# Excel tracker

## Runtime

The builder uses `@oai/artifact-tool` and `jszip` from the host's bundled spreadsheet runtime. In Codex, use `load_workspace_dependencies` to locate the Node executable and Node package directory. Set `CODEX_DEPENDENCY_NODE_MODULES` to that package directory if it is not automatically found. The script also checks the usual `~/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules` path. Do not install a similarly named third-party package or modify the bundled runtime.

Use the host spreadsheet skill's creation marker/verification workflow when available. No npm install is required in Codex. Outside a host that supplies this runtime, discovery/collection/merge still work with standard Python; provide the JSON to an available spreadsheet tool using this layout. The builder fails clearly when the runtime is unavailable.

```text
node scripts/build_tracker.mjs --input /path/jobs.json --output /path/jobs.xlsx --preview /path/preview.png
node scripts/build_tracker.mjs --input /path/new-jobs.json --previous /path/jobs.xlsx --output /path/jobs-refreshed.xlsx
```

## Layout

Jobs is the primary application table. Summary counts sit above it. Status, priority, employer, title, location and match appear first; research detail and stable identity sit farther right. Freeze the headings and initial identifying columns. Enable Excel filters and banded rows. Use amber fills for user-editable fields, real dates and numeric pay fields, and preserve pay wording/currency/period separately.

Status and priority have dropdowns. Application dates, outcome and notes are ordinary editable cells. Summary formulas update as the user changes statuses. Apply links are clickable. Deadline colors react to a nearby due date, excluding terminal applications. Deadline date is a planning aid: original wording/offset remains next to it and takes precedence.

Summary formulas include at least 1,000 rows beyond the exported table, with no extra blank rows added to the table. Refresh after larger manual additions to extend that range.

Details preserves full requirements, application materials, descriptions, fit rationale, source evidence, identity aliases, excluded/unassessed candidates and exclusion reasons. This supports compact Jobs rows without losing source detail. Search log records source/query coverage, errors, truncation and gaps. It also explains the editable fields and the distinction between listing availability and application status.

## Refresh contract

Read the existing Jobs sheet before rebuilding. Match by stable ID and canonical posting/apply links. Preserve user-owned cells, including deliberately cleared dates/notes and custom status/priority text. Preserve user-added Jobs columns and rows. Unmatched previous rows stay with listing availability `Not rechecked`; a search absence never means rejected or closed. Source refresh updates research fields, not application progress.

Write to a new path by default. Output and preview paths must differ from all inputs and from each other. Existing outputs require `--overwrite`. Identity collisions, duplicate/unnamed data headings and formulas in progress fields stop the rebuild so the original can be edited in place. If imported workbook content cannot be read, fail; never silently drop history.

File-alias checks also protect hard-linked inputs and the exporter's inspection sidecar. New research dates and evidence are validated before export. Ordinary text such as a note beginning with a dash stays unchanged across refreshes.

The builder reconstructs the three managed sheets. Arbitrary custom sheets, charts, macros and formatting are not round-tripped. If the user customized those, use the host's in-place spreadsheet editing workflow after inspecting the workbook; do not use the rebuild command. User-added literal columns survive; formulas in custom columns require in-place editing because moved references need their original workbook context.

## Delivery checks

- The bundled evaluator cannot calculate `HYPERLINK`; its diagnostic text is not a valid Excel error cache. The builder normalizes only its generated hyperlink caches to string labels before saving, preserving the formulas, styles and other package parts. `tests/check_xlsx.py` independently checks saved cell values and hyperlink caches; a round trip through the same spreadsheet importer is insufficient to establish Excel compatibility.
- New Jobs rows are shortlisted and verified, or explicitly marked synthetic examples; excluded/unassessed records appear only in Details.
- Company/title/links are present, IDs unique, currencies/periods explicit, unknown values distinct from zero.
- Formula-like listing text remains literal. Only controlled summary and hyperlink formulas execute.
- Dates/pay remain sortable native values. Compare deadline wording against the date column where an offset matters.
- Filters, frozen headings, dropdowns and editable cells survive export. Re-read at least one applied row, one missing date/pay row, and one adjacent role.
- When supported, render a small representative area and inspect it. With real data, summarize coverage and limitations instead of implying universal internet coverage.

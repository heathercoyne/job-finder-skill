import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { createRequire } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import { hyperlinkCaches } from './xlsx_compat.mjs';

export const FIELDS = [
  ['status', 'Status', 17], ['priority', 'Priority', 12], ['company', 'Company', 24],
  ['title', 'Role', 34], ['location', 'Location', 27], ['work_mode', 'Work mode', 14],
  ['match_type', 'Match', 15], ['fit', 'Fit', 16], ['fit_reasons', 'Why it fits', 42],
  ['gaps', 'Gaps / questions', 38], ['salary_text', 'Pay as posted', 32],
  ['salary_min', 'Pay min', 14], ['salary_max', 'Pay max', 14], ['salary_currency', 'Currency', 11],
  ['salary_period', 'Pay period', 14], ['deadline', 'Deadline', 15], ['deadline_text', 'Deadline wording', 35],
  ['requirements', 'Requirements', 46], ['application_materials', 'Application materials', 38],
  ['apply_url', 'Apply link', 16], ['posting_url', 'Posting link', 16],
  ['remote_eligibility', 'Eligibility / remote region', 38], ['employment_type', 'Employment type', 18],
  ['date_posted', 'Posted', 15], ['verified_at', 'Evidence fetched', 23], ['listing_status', 'Listing status', 17],
  ['applied_on', 'Applied on', 15], ['interview_on', 'Interview on', 15], ['follow_up_on', 'Follow up on', 15],
  ['outcome', 'Outcome', 26], ['notes', 'Notes', 45], ['first_found', 'First found', 23], ['id', 'Job ID', 29],
];
const EDITABLE = new Set(['status', 'priority', 'applied_on', 'interview_on', 'follow_up_on', 'outcome', 'notes']);
const DATES = new Set(['deadline', 'date_posted', 'applied_on', 'interview_on', 'follow_up_on']);
const STATUSES = ['Not started', 'Saved', 'Preparing', 'Applied', 'Screening', 'Interview', 'Assessment', 'Offer', 'Accepted', 'Rejected', 'Withdrawn', 'On hold'];
const TERMINAL = ['Accepted', 'Rejected', 'Withdrawn'];
const HEADER = 8;

function argsFrom(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i++) {
    const key = argv[i];
    if (key === '--overwrite') args.overwrite = true;
    else if (['--input', '--output', '--previous', '--preview'].includes(key) && argv[i + 1]) args[key.slice(2)] = argv[++i];
    else throw new Error(`Unknown or incomplete argument: ${key}`);
  }
  if (!args.input || !args.output) throw new Error('Usage: node build_tracker.mjs --input jobs.json --output jobs.xlsx [--previous old.xlsx] [--preview preview.png]');
  return args;
}

export async function loadRuntime() {
  const roots = [process.env.CODEX_DEPENDENCY_NODE_MODULES,
    path.join(os.homedir(), '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules')].filter(Boolean);
  for (const root of roots) {
    try {
      const require = createRequire(path.join(path.resolve(root), '__runtime__.cjs'));
      const modulePath = require.resolve('@oai/artifact-tool');
      const JSZip = require('jszip');
      return { ...await import(pathToFileURL(modulePath).href), JSZip };
    } catch (error) {
      if (!['MODULE_NOT_FOUND', 'ERR_MODULE_NOT_FOUND'].includes(error.code)) throw error;
    }
  }
  throw new Error('Spreadsheet runtime unavailable. Use the host dependency loader and set CODEX_DEPENDENCY_NODE_MODULES to its bundled Node package directory. See references/tracker.md.');
}

function col(index) {
  let result = '';
  for (index++; index; index = Math.floor((index - 1) / 26)) result = String.fromCharCode(65 + (index - 1) % 26) + result;
  return result;
}

function literal(value) {
  if (value === null || value === undefined) return null;
  if (typeof value !== 'string') return value;
  let clean = value.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, '');
  if (clean.length > 32767) clean = clean.slice(0, 32715) + '… [Excel cell limit; consult the source URL]';
  return /^=/.test(clean) ? "'" + clean : clean;
}

function jsonCell(value) {
  const encoded = JSON.stringify(value);
  if (encoded.length > 32767) throw new Error('Identity/evidence metadata exceeds the Excel cell limit; reduce evidence excerpts and retain the full research JSON');
  return literal(encoded);
}

function urlKey(value) {
  if (!value) return null;
  const u = new URL(value);
  if (u.protocol !== 'https:' || u.username || u.password || (u.port && u.port !== '443')) throw new Error('Only HTTPS links without credentials are allowed');
  u.hash = '';
  for (const key of [...u.searchParams.keys()]) {
    if (['api_key', 'apikey', 'access_token', 'auth_token', 'authorization', 'client_secret', 'password', 'token'].includes(key.toLowerCase())) throw new Error('Use a public posting URL without credentials in its query');
    if (key.toLowerCase().startsWith('utm_') || ['gh_src', 'lever-source', 'lever-origin', 'gclid', 'fbclid'].includes(key.toLowerCase())) u.searchParams.delete(key);
  }
  u.searchParams.sort();
  u.pathname = u.pathname.replace(/\/$/, '') || '/';
  return 'url:' + u.href;
}

function aliases(job) {
  const keys = job.identity_keys || [];
  if (!Array.isArray(keys) || keys.some(key => typeof key !== 'string')) throw new Error('identity_keys must be an array of strings');
  const posting = urlKey(job.posting_url), apply = urlKey(job.apply_url);
  let specific = !apply || posting === apply;
  if (posting && apply && !specific) {
    const p = new URL(posting.slice(4)), a = new URL(apply.slice(4));
    specific = p.origin === a.origin && p.pathname !== '/' && a.pathname.startsWith(p.pathname + '/') && [...p.searchParams].every(([key, value]) => a.searchParams.getAll(key).includes(value));
    const ids = [String(job.source_id || ''), ...keys.filter(key => key.startsWith('ats:')).map(key => key.split(':').at(-1))];
    const values = [...a.pathname.split('/'), ...a.searchParams.values()];
    specific ||= ids.some(id => id.length >= 4 && values.includes(id));
  }
  return [...new Set([...keys.filter(key => specific || key !== apply), job.id && `id:${job.id}`, posting, specific && apply].filter(Boolean))];
}

function validateDate(value, label) {
  if (value === null || value === undefined || value === '') return;
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?$/.test(value)) throw new Error(`${label} must be an ISO date or timestamp`);
  const date = new Date(value.slice(0, 10) + 'T00:00:00Z');
  if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== value.slice(0, 10) || !Number.isFinite(Date.parse(value))) throw new Error(`Invalid calendar date in ${label}`);
  const time = value.match(/T(\d{2}):(\d{2})(?::(\d{2}))?/);
  if (time && (Number(time[1]) > 23 || Number(time[2]) > 59 || Number(time[3] || 0) > 59)) throw new Error(`Invalid time in ${label}`);
}

function display(value, key, compact = true) {
  if (value === undefined || value === null || value === '') return EDITABLE.has(key) || DATES.has(key) || key.startsWith('salary_') && key !== 'salary_text' ? null : 'Not listed';
  if (DATES.has(key)) {
    if (typeof value === 'number' || value instanceof Date) return value;
    const match = String(value).match(/^(\d{4})-(\d\d)-(\d\d)/);
    if (!match) return literal(value);
    return new Date(`${match[1]}-${match[2]}-${match[3]}T00:00:00Z`);
  }
  if (typeof value === 'number') return value;
  const text = Array.isArray(value) ? value.join('; ') : String(value);
  const short = compact && ['requirements', 'application_materials', 'fit_reasons', 'gaps'].includes(key) && text.length > 260 ? text.slice(0, 230) + '… See Details' : text;
  return literal(short);
}

function hyperlink(url, label) {
  if (!url) return null;
  urlKey(url);
  return `=HYPERLINK("${url.replaceAll('"', '%22')}","${label}")`;
}

function decodeLink(value, formula) {
  const match = typeof formula === 'string' && formula.match(/^=HYPERLINK\("([^"]+)"\s*,/i);
  return match ? match[1].replaceAll('%22', '"') : value;
}

async function previousRows(previous, FileBlob, SpreadsheetFile) {
  if (!previous) return { rows: [], custom: [] };
  const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(previous));
  const sheetNames = workbook.worksheets.items.map(sheet => sheet.name);
  if (sheetNames.some(name => !['Jobs', 'Details', 'Search log'].includes(name))) throw new Error('Extra sheets found. Use an in-place spreadsheet editing workflow to preserve custom sheets.');
  const sheet = workbook.worksheets.getItem('Jobs');
  const range = sheet.getUsedRange();
  const values = range.values;
  const formulas = range.formulas;
  const headerIndex = values.findIndex(row => row.includes('Job ID') && row.includes('Posting link') && row.includes('Status'));
  if (headerIndex < 0) throw new Error('Previous Jobs headings not found; history was not imported');
  const headers = values[headerIndex];
  const named = headers.filter(Boolean);
  if (new Set(named).size !== named.length) throw new Error('Duplicate column headings found; rename them before refreshing');
  if (headers.some((name, index) => !name && values.slice(headerIndex + 1).some(row => row[index] !== null && row[index] !== ''))) throw new Error('A column with data has no heading; name it before refreshing');
  const known = new Map(FIELDS.map(([key, label]) => [label, key]));
  const custom = headers.map((label, index) => ({ label, index })).filter(x => x.label && !known.has(x.label));
  const metadata = new Map();
  const details = workbook.worksheets.getItem('Details').getUsedRange().values;
  const dh = details.findIndex(row => row.includes('Job ID') && row.includes('Identity keys'));
  if (dh < 0) throw new Error('Previous identity metadata not found; refresh stopped to protect history');
  const detailHeaders = details[dh];
  const idIndex = detailHeaders.indexOf('Job ID'), keyIndex = detailHeaders.indexOf('Identity keys');
  for (const row of details.slice(dh + 1)) {
    if (row[idIndex]) metadata.set(row[idIndex], {
      identity_keys: JSON.parse(row[keyIndex] || '[]'),
      evidence: JSON.parse(row[detailHeaders.indexOf('Evidence')] || '[]'),
      requirements: row[detailHeaders.indexOf('Full requirements')],
      application_materials: row[detailHeaders.indexOf('Full application materials')],
      description: row[detailHeaders.indexOf('Source description')],
      fit_reasons: row[detailHeaders.indexOf('Full fit rationale')],
      gaps: row[detailHeaders.indexOf('Full gaps / questions')],
    });
  }
  const rows = [];
  for (let i = headerIndex + 1; i < values.length; i++) {
    const cells = values[i];
    if (!cells.some(x => x !== null && x !== '')) continue;
    const record = { _custom: {} };
    for (let j = 0; j < headers.length; j++) {
      const key = known.get(headers[j]);
      if (EDITABLE.has(key) && formulas[i]?.[j]) throw new Error('Formulas in progress fields require an in-place spreadsheet edit to preserve them');
      if (key) record[key] = ['posting_url', 'apply_url'].includes(key) ? decodeLink(cells[j], formulas[i]?.[j]) : cells[j];
      else if (headers[j]) {
        if (formulas[i]?.[j]) throw new Error('Custom formula columns require an in-place editing workflow.');
        record._custom[headers[j]] = cells[j];
      }
    }
    for (const key of ['posting_url', 'apply_url']) if (record[key] === 'Not listed') record[key] = null;
    record.id ||= 'manual-' + crypto.createHash('sha256').update(JSON.stringify([record.company, record.title, record.posting_url, i])).digest('hex').slice(0, 20);
    Object.assign(record, metadata.get(record.id) || { identity_keys: [] });
    rows.push(record);
  }
  return { rows, custom: custom.map(x => x.label) };
}

function combine(current, previous) {
  const priorLookup = new Map(), oldIds = new Set();
  for (let i = 0; i < previous.length; i++) {
    if (oldIds.has(previous[i].id)) throw new Error('Duplicate IDs in previous tracker');
    oldIds.add(previous[i].id);
    for (const key of aliases(previous[i])) {
      if (priorLookup.has(key) && priorLookup.get(key) !== i) throw new Error('Ambiguous previous job identities');
      priorLookup.set(key, i);
    }
  }
  const used = new Set(), rows = [], details = [], ids = new Set(), currentKeys = new Set();
  for (const raw of current) {
    if (!raw.id || ids.has(raw.id)) throw new Error('Missing or duplicate current job IDs; run merge first');
    for (const key of ['company', 'title', 'posting_url']) {
      if (typeof raw[key] !== 'string' || !raw[key].trim()) throw new Error(`Missing ${key}; validate the research JSON first`);
    }
    for (const key of ['salary_min', 'salary_max']) {
      if (raw[key] !== undefined && raw[key] !== null && (typeof raw[key] !== 'number' || !Number.isFinite(raw[key]))) throw new Error(`${key} must be a finite number or null`);
    }
    if (raw.salary_min != null && raw.salary_max != null && raw.salary_min > raw.salary_max) throw new Error('Pay min exceeds pay max');
    for (const key of ['deadline', 'date_posted', 'verified_at', 'first_found']) validateDate(raw[key], key);
    if (raw.evidence !== undefined && !Array.isArray(raw.evidence)) throw new Error('evidence must be an array');
    for (const item of raw.evidence || []) {
      if (!item || !['field', 'text', 'url', 'fetched_at'].every(key => typeof item[key] === 'string' && item[key].trim())) throw new Error('Evidence needs field, text, url and fetched_at');
      urlKey(item.url);
      validateDate(item.fetched_at, 'evidence timestamp');
    }
    ids.add(raw.id);
    for (const key of aliases(raw)) {
      if (currentKeys.has(key)) throw new Error('Duplicate current job links; run merge first');
      currentKeys.add(key);
    }
    const matches = new Set(aliases(raw).filter(k => priorLookup.has(k)).map(k => priorLookup.get(k)));
    if (matches.size > 1) throw new Error('Ambiguous refresh match; application history needs review');
    const index = [...matches][0];
    const old = index === undefined ? null : previous[index];
    if (old && used.has(index)) throw new Error('Two current jobs match one historical row');
    const job = { ...raw, status: 'Not started', priority: 'Medium' };
    if (old) {
      used.add(index);
      for (const key of EDITABLE) job[key] = old[key] ?? null;
      job.id = old.id;
      job.first_found = old.first_found;
      job.identity_keys = [...new Set([...(raw.identity_keys || []), ...(old.identity_keys || [])])];
      job._custom = old._custom;
    }
    if (old || raw.shortlist === true) {
      if (!old && raw.listing_status !== 'Example' && (!raw.verified_at || !raw.evidence?.length || raw.listing_status !== 'Open' || !['Exact', 'Adjacent', 'Resume-based'].includes(raw.match_type))) throw new Error('New shortlist rows require open, assessed, source-verified jobs');
      rows.push(job);
    }
    details.push(job);
  }
  previous.forEach((old, index) => {
    if (!used.has(index)) {
      const job = { ...old, listing_status: 'Not rechecked', shortlist: true };
      rows.push(job);
      details.push(job);
    }
  });
  if (new Set(rows.map(j => j.id)).size !== rows.length) throw new Error('Refresh produced duplicate IDs');
  return { rows, details };
}

function styleTable(sheet, row, headers, data, widths, name, editableColumns = []) {
  const last = row + Math.max(1, data.length), end = col(headers.length - 1);
  sheet.showGridLines = false;
  sheet.getRange(`A${row}:${end}${last}`).values = [headers, ...(data.length ? data : [headers.map(() => null)])];
  const area = sheet.getRange(`A${row}:${end}${last}`);
  area.format.font = { name: 'Arial', size: 10, color: '#243247' };
  area.format.verticalAlignment = 'center';
  area.format.rowHeight = 48;
  const table = sheet.tables.add(`A${row}:${end}${last}`, true, name);
  table.style = 'TableStyleMedium2';
  table.showFilterButton = true;
  const heading = sheet.getRange(`A${row}:${end}${row}`);
  heading.format = { fill: '#263F61', font: { name: 'Arial', size: 10, bold: true, color: '#FFFFFF' }, horizontalAlignment: 'center', verticalAlignment: 'center', rowHeight: 32, wrapText: true };
  widths.forEach((width, i) => { sheet.getRange(`${col(i)}${row}:${col(i)}${last}`).format.columnWidth = width; });
  for (const index of editableColumns) sheet.getRange(`${col(index)}${row + 1}:${col(index)}${last}`).format.fill = '#FFF3CD';
  sheet.freezePanes.freezeRows(row);
  return last;
}

async function main() {
  const args = argsFrom(process.argv.slice(2));
  async function fileKey(filename) {
    let resolved;
    try { resolved = await fs.realpath(filename); }
    catch (error) { if (error.code !== 'ENOENT') throw error; resolved = path.resolve(filename); }
    return process.platform === 'win32' ? resolved.toLowerCase() : resolved;
  }
  const inputs = await Promise.all([args.input, args.previous].filter(Boolean).map(fileKey));
  const outputNames = [args.output, args.preview, args.output + '.inspect.ndjson'].filter(Boolean);
  const outputs = await Promise.all(outputNames.map(fileKey));
  if (outputs.some(key => inputs.includes(key)) || new Set(outputs).size !== outputs.length) throw new Error('Output paths must differ from inputs and from each other');
  const inputStats = await Promise.all([args.input, args.previous].filter(Boolean).map(filename => fs.stat(filename)));
  for (const filename of outputNames) {
    let stat;
    try { stat = await fs.stat(filename); } catch (error) { if (error.code !== 'ENOENT') throw error; }
    if (stat && stat.ino !== 0 && inputStats.some(input => input.ino === stat.ino && input.dev === stat.dev)) throw new Error('An output aliases an input file');
  }
  for (const filename of outputNames) {
    if (!args.overwrite) {
      try { await fs.access(filename); throw new Error('Output exists; choose a new name or pass --overwrite'); }
      catch (error) { if (error.code !== 'ENOENT') throw error; }
    }
  }
  const input = JSON.parse((await fs.readFile(args.input, 'utf8')).replace(/^\uFEFF/, ''));
  if (!Array.isArray(input.jobs)) throw new Error('Input must be a job envelope');
  const { Workbook, FileBlob, SpreadsheetFile, JSZip } = await loadRuntime();
  const previous = await previousRows(args.previous, FileBlob, SpreadsheetFile);
  const { rows, details } = combine(input.jobs, previous.rows);
  const workbook = Workbook.create();
  const jobs = workbook.worksheets.add('Jobs');
  const detailSheet = workbook.worksheets.add('Details');
  const log = workbook.worksheets.add('Search log');
  jobs.tabColor = '#263F61';
  const allFields = [...FIELDS, ...previous.custom.map(label => [label, label, 28])];
  const headers = allFields.map(x => x[1]);
  const grid = rows.map(job => allFields.map(([key], i) => i >= FIELDS.length ? literal(job._custom?.[key]) : ['posting_url', 'apply_url'].includes(key) ? null : display(job[key], key)));
  const last = styleTable(jobs, HEADER, headers, grid, allFields.map(x => x[2]), 'JobsTable', allFields.map(([key], i) => EDITABLE.has(key) || i >= FIELDS.length ? i : -1).filter(i => i >= 0));
  jobs.freezePanes.freezeColumns(4);
  jobs.getRange(`A${HEADER + 1}:${col(headers.length - 1)}${last}`).format.wrapText = true;
  const links = [];
  for (let i = 0; i < FIELDS.length; i++) {
    const key = FIELDS[i][0], range = jobs.getRange(`${col(i)}${HEADER + 1}:${col(i)}${last}`);
    if (DATES.has(key)) range.setNumberFormat('yyyy-mm-dd');
    if (['salary_min', 'salary_max'].includes(key)) range.setNumberFormat('#,##0.##');
    if (['posting_url', 'apply_url'].includes(key)) {
      rows.forEach((job, r) => {
        if (!job[key]) return;
        const ref = `${col(i)}${HEADER + r + 1}`;
        const label = key === 'apply_url' ? 'Apply' : 'View posting';
        const formula = hyperlink(job[key], label);
        jobs.getRange(ref).formulas = [[formula]];
        links.push({ ref, label, formula });
      });
      range.format.font = { name: 'Arial', size: 10, color: '#165DAA', underline: 'single' };
    }
  }
  jobs.getRange(`A${HEADER + 1}:A${last}`).dataValidation = { rule: { type: 'list', values: STATUSES } };
  jobs.getRange(`B${HEADER + 1}:B${last}`).dataValidation = { rule: { type: 'list', values: ['High', 'Medium', 'Low'] } };
  for (const [status, color] of [['Offer', '#D9EEDB'], ['Accepted', '#D9EEDB'], ['Rejected', '#F8DDDD'], ['Interview', '#DDEBFC']]) {
    jobs.getRange(`A${HEADER + 1}:A${last}`).conditionalFormats.add('containsText', { text: status, format: { fill: color } });
  }
  const deadlineCol = col(FIELDS.findIndex(x => x[0] === 'deadline'));
  const terminal = TERMINAL.map(s => `$A${HEADER + 1}<>"${s}"`).join(',');
  jobs.getRange(`${deadlineCol}${HEADER + 1}:${deadlineCol}${last}`).conditionalFormats.addCustom(`AND(ISNUMBER($${deadlineCol}${HEADER + 1}),$${deadlineCol}${HEADER + 1}>=TODAY(),$${deadlineCol}${HEADER + 1}<=TODAY()+7,${terminal})`, { fill: '#FFE5B4' });
  jobs.getRange('A2').values = [[rows.length && rows.every(j => j.listing_status === 'Example') ? 'Job applications (fictional demo)' : 'Job applications']];
  jobs.getRange('A2').format.font = { name: 'Arial', size: 16, bold: true, color: '#263F61' };
  const summaryEnd = Math.max(last + 1000, 5008);
  jobs.getRange('A4').formulas = [[`=COUNTA(D9:D${summaryEnd})&" jobs"`]];
  jobs.getRange('C4').formulas = [[`=COUNTIFS(A9:A${summaryEnd},"Applied")&" applied"`]];
  jobs.getRange('E4').formulas = [[`=COUNTIFS(A9:A${summaryEnd},"Interview")&" interviews"`]];
  jobs.getRange('A6').values = [['Amber cells are yours to edit. Filter the headings to narrow the list. Full source detail is on Details.']];
  jobs.getRange('A6').format.font = { name: 'Arial', size: 10, italic: true, color: '#5B6777' };
  const detailFields = [['id', 'Job ID', 29], ['company', 'Company', 24], ['title', 'Role', 34], ['shortlist', 'Shortlisted', 13],
    ['exclusion_reason', 'Exclusion / review reason', 38], ['requirements', 'Full requirements', 65],
    ['application_materials', 'Full application materials', 48], ['description', 'Source description', 85],
    ['fit_reasons', 'Full fit rationale', 48], ['gaps', 'Full gaps / questions', 48], ['posting_url', 'Source URL', 45],
    ['evidence', 'Evidence', 85], ['identity_keys', 'Identity keys', 65]];
  styleTable(detailSheet, 1, detailFields.map(x => x[1]), details.map(job => detailFields.map(([key]) =>
    ['evidence', 'identity_keys'].includes(key) ? jsonCell(job[key] || []) : display(job[key], key, false))), detailFields.map(x => x[2]), 'DetailsTable');
  detailSheet.getRange(`A2:M${Math.max(2, details.length + 1)}`).format.wrapText = false;
  const coverage = [...(input.coverage || [])];
  if (args.previous) coverage.push({ source: 'Workbook refresh', status: 'ok', count: previous.rows.length, checked_at: new Date().toISOString(), detail: 'User-owned fields and unmatched historical Jobs rows retained.' });
  coverage.push({ source: 'Tracker', status: 'usage', count: rows.length, checked_at: new Date().toISOString(), detail: 'Amber: editable progress fields. Listing status is source availability. Deadline wording takes precedence over the planning date. New rows can be added inside the Jobs table.' });
  styleTable(log, 1, ['Source / query', 'Result', 'Jobs', 'Checked at', 'Notes'], coverage.map(x => [literal(x.source), literal(x.status), x.count ?? null, literal(x.checked_at), literal(x.detail)]), [55, 18, 12, 25, 105], 'SearchLogTable');
  log.getRange(`E2:E${Math.max(2, coverage.length + 1)}`).format.wrapText = true;
  workbook.recalculate();
  const review = await workbook.inspect({ kind: 'region', sheetId: 'Jobs', range: 'A4:H12', maxChars: 2500, tableMaxRows: 9, tableMaxCols: 8 });
  console.log(review.ndjson ?? JSON.stringify(review));
  await fs.mkdir(path.dirname(path.resolve(args.output)), { recursive: true });
  const xlsx = await SpreadsheetFile.exportXlsx(workbook);
  xlsx.data = await hyperlinkCaches(xlsx.data, JSZip, links);
  await xlsx.save(args.output);
  if (args.preview) {
    const preview = await workbook.render({ sheetName: 'Jobs', range: 'A1:H13', scale: 1.5, format: 'png' });
    await fs.writeFile(args.preview, new Uint8Array(await preview.arrayBuffer()));
  }
  const reopened = await SpreadsheetFile.importXlsx(await FileBlob.load(args.output));
  const saved = reopened.worksheets.getItem('Jobs').getUsedRange().values;
  const savedHeader = saved.findIndex(row => row[0] === 'Status' && row[FIELDS.length - 1] === 'Job ID');
  if (savedHeader < 0 || saved.filter((row, i) => i > savedHeader && row[FIELDS.length - 1]).length !== rows.length) throw new Error('Exported workbook row verification failed');
  console.log(`Saved ${args.output}: ${rows.length} tracked jobs; ${details.length} detailed records`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(error => { console.error(`Error: ${error.message}`); process.exitCode = 1; });
}

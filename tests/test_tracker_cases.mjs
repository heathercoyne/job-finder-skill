import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { FIELDS, loadRuntime } from '../scripts/build_tracker.mjs';
import { assertXlsx } from './xlsx_assertions.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const dir = await fs.mkdtemp(path.join(process.env.JOB_FINDER_TEST_TMP || os.tmpdir(), 'job-finder-workbook-cases-'));
const { FileBlob, SpreadsheetFile } = await loadRuntime();
const fixture = JSON.parse(await fs.readFile(path.join(root, 'examples/demo-jobs.json'), 'utf8'));
const seed = fixture.jobs[0];
const index = key => FIELDS.findIndex(item => item[0] === key);
const results = [];
async function input(name, jobs) {
  const filename = path.join(dir, name + '.json');
  await fs.writeFile(filename, JSON.stringify({ jobs, coverage: [] }));
  return filename;
}
function build(filename, output, extra = []) {
  const result = spawnSync(process.execPath, [path.join(root, 'scripts/build_tracker.mjs'), '--input', filename, '--output', output, ...extra], { cwd: root, encoding: 'utf8', timeout: 120000 });
  if (result.status === 0) assertXlsx(output);
  return result;
}
async function check(name, action) {
  const start = Date.now();
  try { await action(); results.push({ name, status: 'pass', seconds: (Date.now() - start) / 1000 }); }
  catch (error) { results.push({ name, status: 'fail', error: error.message, seconds: (Date.now() - start) / 1000 }); }
  console.log(JSON.stringify(results.at(-1)));
}
await check('empty search and empty refresh', async () => {
  const filename = await input('empty', []), output = path.join(dir, 'empty.xlsx');
  assert.equal(build(filename, output).status, 0);
  const refreshed = path.join(dir, 'empty-refreshed.xlsx');
  assert.equal(build(filename, refreshed, ['--previous', output]).status, 0);
  const wb = await SpreadsheetFile.importXlsx(await FileBlob.load(refreshed));
  assert.equal(wb.worksheets.getItem('Jobs').getRange('A4').values[0][0], '0 jobs');
});
await check('invalid calendar date rejected', async () => {
  const filename = await input('invalid-date', [{ ...seed, id: 'bad-date', deadline: '2026-02-30' }]);
  assert.notEqual(build(filename, path.join(dir, 'invalid-date.xlsx')).status, 0);
});
await check('malformed evidence rejected', async () => {
  const filename = await input('invalid-evidence', [{ ...seed, id: 'bad-evidence', listing_status: 'Open', evidence: 'not evidence' }]);
  assert.notEqual(build(filename, path.join(dir, 'invalid-evidence.xlsx')).status, 0);
});
await check('shared generic application page keeps distinct jobs', async () => {
  const records = [1, 2].map(i => ({ ...seed, id: `generic-${i}`, posting_url: `https://example.com/jobs/generic-${i}`, apply_url: 'https://example.com/apply' }));
  const filename = await input('generic-apply', records), output = path.join(dir, 'generic-apply.xlsx');
  assert.equal(build(filename, output).status, 0);
  const wb = await SpreadsheetFile.importXlsx(await FileBlob.load(output));
  assert.equal(wb.worksheets.getItem('Jobs').getRange('A4').values[0][0], '2 jobs');
});
await check('custom progress survives two empty-result refreshes', async () => {
  const filename = await input('history', [{ ...seed, id: 'history' }]), output = path.join(dir, 'history.xlsx');
  assert.equal(build(filename, output).status, 0);
  const wb = await SpreadsheetFile.importXlsx(await FileBlob.load(output));
  const sheet = wb.worksheets.getItem('Jobs');
  sheet.getCell(8, index('status')).values = [['Called recruiter']];
  sheet.getCell(8, index('notes')).values = [['- Follow up with Pat']];
  const edited = path.join(dir, 'history-edited.xlsx');
  await (await SpreadsheetFile.exportXlsx(wb)).save(edited);
  const empty = await input('history-empty', []);
  let previous = edited;
  for (let i = 0; i < 2; i++) {
    const next = path.join(dir, `history-refreshed-${i}.xlsx`);
    assert.equal(build(empty, next, ['--previous', previous]).status, 0);
    previous = next;
  }
  const final = (await SpreadsheetFile.importXlsx(await FileBlob.load(previous))).worksheets.getItem('Jobs');
  assert.equal(final.getCell(8, index('status')).values[0][0], 'Called recruiter');
  assert.equal(final.getCell(8, index('notes')).values[0][0], '- Follow up with Pat');
});
await check('hard-linked input cannot be overwritten', async () => {
  const filename = await input('hard-link', [{ ...seed, id: 'hard-link' }]);
  const alias = path.join(dir, 'hard-link.xlsx');
  const before = await fs.readFile(filename);
  await fs.link(filename, alias);
  assert.notEqual(build(filename, alias, ['--overwrite']).status, 0);
  assert.deepEqual(await fs.readFile(filename), before);
});
await check('500 multilingual records export with typed pay', async () => {
  const jobs = Array.from({ length: 500 }, (_, i) => ({ ...seed, id: `scale-${i}`, company: `示例 Société ${i}`, title: `数据分析师 Analyst ${i}`, posting_url: `https://example.com/jobs/scale-${i}`, apply_url: `https://example.com/jobs/scale-${i}/apply` }));
  const filename = await input('scale', jobs), output = path.join(dir, 'scale.xlsx');
  assert.equal(build(filename, output).status, 0);
  const wb = await SpreadsheetFile.importXlsx(await FileBlob.load(output));
  const sheet = wb.worksheets.getItem('Jobs');
  assert.equal(sheet.getRange('A4').values[0][0], '500 jobs');
  assert.equal(sheet.getCell(508 - 1, index('company')).values[0][0], '示例 Société 499');
  assert.equal(sheet.getCell(8, index('salary_min')).values[0][0], 35000);
});
await fs.writeFile(path.join(dir, 'workbook-results.json'), JSON.stringify({ results, dir }, null, 2));
console.log(`Test artifacts: ${dir}`);
process.exitCode = results.some(result => result.status === 'fail') ? 1 : 0;

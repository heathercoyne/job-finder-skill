import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

export function assertXlsx(filename) {
  execFileSync(process.env.JOB_FINDER_TEST_PYTHON || 'python',
    [fileURLToPath(new URL('./check_xlsx.py', import.meta.url)), filename], { encoding: 'utf8' });
}
